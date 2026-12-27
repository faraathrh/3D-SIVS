# ================================================================================================
# FILE: gui.py  (CONTROLLER / MAIN WINDOW)
# PURPOSE: the main window. It only COORDINATES: it connects the sidebar buttons, the 3D viewer
# and the status panels to the real work done in
# embedding/, extraction/, verification/ and core/. Widgets live in ui/, processing lives in the
# modules.
# Pattern used throughout: ask the user for input (dialogs) -> run the slow part on a worker
# thread (run_task) -> when finished, update the screen
# (an '_on_...' method). That keeps the window responsive.
# Session state (what is loaded, which files were made) is kept in attributes of MainWindow.
# ================================================================================================
"""Main window: wires the sidebar, the embedded 3D viewer and the status panels to the
embedding / extraction / verification modules.

This file only coordinates. Widgets live in ui/, processing lives in embedding/,
extraction/ and verification/.
"""
from __future__ import annotations

import os
from datetime import datetime

import numpy as np
from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QMainWindow, QMessageBox,
                             QProgressBar, QScrollArea, QSplitter, QVBoxLayout, QWidget)

from core import attack, crypto, fbx_import, package, robust_codec, stego_codec
from core.evaluation import compare_messages, similarity_report
from core.mesh_loader import MeshData, MeshDiff, compute_diff, load_obj_mesh
from core.report import build_report
from embedding.embed import EmbeddingModule
from extraction.extract import ExtractionModule
from verification.verify import VerificationModule
from ui.guide_bar import GuideBar
from ui.attack_panel import AttackPanel
from ui.transform_panel import TransformPanel
from ui.dialogs import MessageEmbedDialog, MessageExtractDialog, ScalingDialog, TransformDialog
from ui.history_panel import HistoryPanel
from ui.materials_panel import MaterialsPanel
from ui.message_panel import MessagePanel
from ui.sidebar import Sidebar
from ui.status_panel import StatusPanel
from ui.topbar import TopBar
from ui.viewer3d import Viewer3D
from ui.widgets import card
from ui.workers import Task


# The application window and controller. One method per user action (upload, embed, verify,
# embed_message, extract_message, attacks, export, reset).
class MainWindow(QMainWindow):
    # Set the window size, create the empty session state (loaded model, signed copy, stego
    # copy, attacked copy, last result), the modules and the
    # verification history, build the interface and show the first guidance message.
    def __init__(self):
        super().__init__()
        self.setWindowTitle("3D-SIVS  |  3D Steganography Integrity Verification System")
        self.resize(1480, 900)
        self.setMinimumSize(1200, 720)

        # The 'session state': everything the window remembers between clicks.
        # session state
        self.base: MeshData | None = None
        self.embedded: MeshData | None = None
        self.input_path: str | None = None
        self.embedded_path: str | None = None
        self.signature: str | None = None
        self.subject_kind: str | None = None        # "embedded" | "stego" | "attacked"
        self.stego: MeshData | None = None          # model carrying a secret message
        self.stego_path: str | None = None
        self.last_message: str | None = None        # last message embedded (only used to pre-fill the receiver form)
        self._stage = "start"                       # drives the "Next step" bar
        self.attacked: MeshData | None = None       # a saved, scaled (attacked) copy of a stego model
        # NOTE: attacked_path is assigned in several places but never read afterwards
        # (it is only a record of the last attacked file).
        self.attacked_path: str | None = None
        self._attack_source: str | None = None      # the stego file the last scaling test was run on
        self._declined_fbx: set[str] = set()        # .obj files for which the user chose "Keep the .obj"
        # NOTE: stego_encrypted is stored but never read afterwards.
        self.stego_encrypted = False                # was the last hidden message encrypted?
        self._last_msg_key = ""                     # kept in memory only, pre-fills the scaling test
        self.last_result: dict | None = None
        self.diff: MeshDiff | None = None
        self._tasks: set[Task] = set()
        self._busy = False

        self._build_ui()
        self.history.load()
        self._refresh_state()
        self.log("System ready. Upload an .obj model to begin.", "info")

    # ---------------------------------------------------------------- layout
    # Create every widget and connect it: top bar, guide bar, sidebar, 3D viewer, status
    # panel and the bottom tabs
    # (Materials, Secret message, Rotation and translation, Scaling attack, Integrity
    # history, Activity log).
    # Each sidebar signal is connected to the method that handles it (signals and slots).
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 8)
        outer.setSpacing(10)

        self.topbar = TopBar()
        outer.addWidget(self.topbar)
        self.guide = GuideBar()
        outer.addWidget(self.guide)

        self.sidebar = Sidebar()
        self.sidebar.uploadClicked.connect(self.upload)
        self.sidebar.embedClicked.connect(self.embed)
        self.sidebar.verifyClicked.connect(self.verify)
        self.sidebar.messageEmbedClicked.connect(self.embed_message)
        self.sidebar.messageExtractClicked.connect(self.extract_message)
        self.sidebar.scalingClicked.connect(self.scaling_attack)
        self.sidebar.rotationClicked.connect(lambda: self.transform_attack("rotation"))
        self.sidebar.translationClicked.connect(lambda: self.transform_attack("translation"))
        self.sidebar.exportClicked.connect(self.export_report)
        self.sidebar.resetClicked.connect(self.reset_session)
        self.sidebar.exitClicked.connect(self.close)

        self.viewer = Viewer3D()
        self.viewer.diffComputed.connect(self._on_diff)
        self.status = StatusPanel()
        self.status.subjectChanged.connect(self._on_subject_changed)
        self.status.signatureCopied.connect(lambda: self.statusBar().showMessage("Signature copied", 2000))
        self.history = HistoryPanel()
        self.attack_panel = AttackPanel()
        self.attack_panel.saveClicked.connect(self.save_attacked_model)
        self.history.add_tab(self.attack_panel, "Scaling attack")
        self.transform_panel = TransformPanel()
        self.transform_panel.saveClicked.connect(self.save_transformed_model)
        self.history.add_tab(self.transform_panel, "Rotation and translation")
        self.msg_panel = MessagePanel()
        self.history.add_tab(self.msg_panel, "Secret message")
        self.materials = MaterialsPanel()
        self.history.add_tab(self.materials, "Materials")
        self.materials.addFolderClicked.connect(self.add_texture_folder)
        self.materials.addFilesClicked.connect(self.add_texture_files)
        self.materials.openFolderClicked.connect(self.open_model_folder)
        self.materials.reloadClicked.connect(self.reload_model)

        viewer_card, vl = card("3D Viewer")
        vl.addWidget(self.viewer, 1)
        upper = QWidget()
        ul = QHBoxLayout(upper)
        ul.setContentsMargins(0, 0, 0, 0)
        ul.setSpacing(10)
        ul.addWidget(viewer_card, 1)
        side = QScrollArea()                                # scrolls on small screens instead of squashing the cards
        side.setWidgetResizable(True)
        side.setFrameShape(QFrame.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.setFixedWidth(366)
        side.setWidget(self.status)
        side.viewport().setAutoFillBackground(False)
        self.status.setAutoFillBackground(False)
        ul.addWidget(side)

        split = self._split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(upper)
        split.addWidget(self.history)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 2)
        split.setSizes([540, 280])

        body = QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self.sidebar)
        body.addWidget(split, 1)
        outer.addLayout(body, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.progress.setFixedWidth(160)
        self.statusBar().addPermanentWidget(self.progress)

    # --------------------------------------------------------------- helpers
    # Add a line to the Activity log tab (with time and colour by level).
    def log(self, msg: str, level: str = "neutral"):
        self.history.log(msg, level)

    # Show a result (for example AUTHENTIC / TAMPERED) in the status panel and the state
    # chip in the top bar.
    def set_verdict(self, text: str, kind: str, sub: str = ""):
        self.status.set_verdict(text, kind, sub)
        self.topbar.set_state(text)

    # Refresh the busy state of the buttons and the guidance text after anything changes.
    def _refresh_state(self):
        self.sidebar.set_busy(self._busy)
        self.guide.set_text("Working, please wait…" if self._busy else self._guide_text())

    # Decide the NEXT STEP sentence from what has just happened (stage: loaded, signed,
    # verified, hidden, attacked, extracted).
    def _guide_text(self) -> str:
        """Plain-language 'what to click next', based on what has just happened."""
        stage = self._stage if self.base is not None or self._stage == "extracted" else "start"
        if stage == "start":
            return ("Click Upload model and choose a .obj file. Then you can sign it (Embed signature), hide a text in it "
                    "(Embed message), or verify a signed model you received (Verify integrity). To read a hidden text "
                    "from a file you received, click Extract message.")
        if stage == "loaded":
            c = self.base.texture_counts() if self.base is not None else None
            if c and (c["missing"] or c["unreadable"]) and not c["minor"]:
                return (f"Model loaded, but {c['missing'] + c['unreadable']} of {c['wanted']} texture images are missing, so some "
                        "surfaces are grey. Open the Materials tab and click 'Add texture folder…' to fix it.")
            return ("Model loaded. Sender: click Embed signature to protect it, or Embed message to hide a text in it. "
                    "Receiver: if this file was signed by someone else, click Verify integrity.")
        if stage == "signed":
            return ("Signed model saved. Send that file to the receiver; they click Upload model, then Verify integrity. "
                    "You can also click Verify integrity now to check the saved copy.")
        if stage == "verified":
            verdict = self.status.verdict_text()
            return f"Verification finished: {verdict}. Click Export report to save the result, or Upload model to check another file."
        if stage == "hidden":
            return ("Message hidden and saved. Send the file (with its .mtl and texture files, if it has any) and tell the "
                    "receiver the message key. They click Extract message.")
        if stage == "attacked":
            return ("Scaling test finished. See the Scaling attack tab for what survived. Click 'Save attacked model…' there to "
                    "keep a scaled file, Export CSV to keep the results, or Extract message to try a saved file as the receiver.")
        if stage == "extracted":
            return "Extraction finished. See the Secret message tab at the bottom. Click Extract message to try another file."
        return "Choose an action from the left."

    # Show a friendly message saying what is missing and, if possible, a button that does
    # the missing step for the user.
    def _explain(self, title: str, text: str, action_label: str | None = None, action=None):
        """Tell the user what is missing and offer to do the missing step for them."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(title)
        box.setText(text)
        go = box.addButton(action_label, QMessageBox.AcceptRole) if action_label else None
        box.addButton("Close" if go else "OK", QMessageBox.RejectRole)
        box.exec_()
        if go is not None and box.clickedButton() is go:
            action()

    # Guard used by actions that need a loaded model: if none is loaded, explain and offer
    # 'Upload model...'.
    def _need_model(self, title: str, what: str) -> bool:
        if self.base is not None:
            return True
        self._explain(title, f"{what}\n\nNo model is loaded yet. Click Upload model and choose a .obj file first.",
                      "Upload model…", self.upload)
        return False

    # Run a function on a worker thread (ui/workers.py) with a 'WORKING...' state and
    # progress bar; call on_done(result) on the window thread when it finishes,
    # or show an error message if it fails. Several tasks are tracked so the window can
    # close safely.
    def run_task(self, label: str, fn, on_done, button: str | None = None):
        """Run `fn` on a worker thread, then call `on_done(result)` on the GUI thread."""
        self._busy = True
        self.sidebar.set_active(button)
        self.progress.setVisible(True)
        self.statusBar().showMessage(label)
        self.topbar.set_state("WORKING…")
        self._refresh_state()
        task = Task(fn)
        self._tasks.add(task)

        def finish():
            self._tasks.discard(task)
            self._busy = False
            self.progress.setVisible(False)
            self.statusBar().clearMessage()
            self.topbar.set_state(self.status.verdict_text())   # undo "WORKING…"
            self._refresh_state()

        def ok(result):
            finish()
            on_done(result)

        def bad(msg):
            finish()
            self.topbar.set_state(self.status.verdict_text())
            self.log(f"{label} failed: {msg}", "bad")
            QMessageBox.warning(self, "Operation failed", msg)

        task.succeeded.connect(ok)
        task.failed.connect(bad)
        task.start()

    # Run (ok, message) steps one after another and raise an error on the first failure
    # (used by embed: load -> sign -> embed -> save).
    @staticmethod
    def _run_steps(*steps):
        """Run (ok, message) steps in order; raise on the first failure."""
        for step in steps:
            ok, msg = step()
            if not ok:
                raise RuntimeError(msg)

    # ---------------------------------------------------------------- upload
    # Open the file picker (.obj, .fbx or .zip) and pass the chosen path to open_path().
    def upload(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a 3D model or a model package", "",
            "3D model or package (*.obj *.fbx *.zip);;Wavefront OBJ (*.obj);;FBX model (*.fbx);;Model package (*.zip)")
        if path:
            self.open_path(path)

    # Route by file type: .obj -> load, .zip -> unpack first, .fbx -> convert first,
    # anything else -> explain what is supported.
    def open_path(self, path: str):
        """A .obj is opened directly; a .zip package is unpacked first."""
        low = path.lower()
        if low.endswith(package.PACKAGE_EXTS):
            self.run_task("Unpacking package…", lambda: package.extract_package(path),
                          lambda info: self._on_package(path, info), "upload")
        elif low.endswith(package.MODEL_EXTS):
            self._load_obj(path)
        elif low.endswith(package.FBX_EXTS):
            self._convert_fbx(path)
        else:
            QMessageBox.warning(self, "This file type cannot be opened",
                                f"'{os.path.basename(path)}' is not a supported model file.\n\n{package.SUPPORT_TEXT}")

    # After unpacking a zip: open the .obj (ask which one if there are several), or convert
    # the .fbx if there is no .obj.
    def _on_package(self, zip_path: str, info):
        if not info.objs:                                   # a package that only holds an .fbx model
            self.log(f"Opened package {os.path.basename(zip_path)}: it holds an .fbx model, converting it to .obj", "info")
            self._convert_fbx(info.fbxs[0])
            return
        choice = info.objs[0]
        if len(info.objs) > 1:                              # a package with several models: ask which
            names = [os.path.relpath(p, info.folder) for p in info.objs]
            name, ok = QInputDialog.getItem(self, "Choose a model", "This package contains several .obj files.\n"
                                            "Which one do you want to open?", names, 0, False)
            if not ok:
                return
            choice = info.objs[names.index(name)]
        self.log(f"Opened package {os.path.basename(zip_path)}: {info.extracted} file(s) unpacked into {info.folder}"
                 + (f" ({len(info.skipped)} junk/unsafe entries ignored)" if info.skipped else ""), "info")
        self._load_obj(choice)

    # Load an .obj on a worker thread (embedding module + mesh loader) and check whether a
    # more complete .fbx sits beside it.
    def _load_obj(self, path: str):
        def job():
            emb = EmbeddingModule()
            self._run_steps(lambda: emb.load_obj(path))      # checks the file is usable
            mesh = load_obj_mesh(path)
            return mesh, fbx_import.better_fbx(path, mesh.raw_face_count)   # a complete .fbx beside a cut-down .obj?

        def done(r):
            mesh, better = r
            self._on_uploaded(path, mesh)
            if better and os.path.abspath(path) not in self._declined_fbx:
                self._offer_fbx(path, mesh, *better)

        self.run_task("Loading model…", job, done, "upload")

    # If the .fbx next to the .obj has clearly more polygons, offer 'Use the complete .fbx
    # model' or keep the .obj.
    def _offer_fbx(self, obj_path: str, mesh: MeshData, fbx_path: str, info):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("A more complete model was found")
        box.setText(f"'{os.path.basename(obj_path)}' has only {mesh.raw_face_count:,} faces and {len(mesh.materials)} material(s), "
                    f"but '{os.path.basename(fbx_path)}' next to it holds {info.polygons:,} polygons and "
                    f"{info.materials_used} materials.")
        box.setInformativeText("Parts such as tyres, window glass and lights are missing from the .obj. "
                               "Open the complete model from the .fbx instead? It is converted to .obj + .mtl first, "
                               "and everything else in the system works on that .obj.")
        use = box.addButton("Use the complete .fbx model", QMessageBox.AcceptRole)
        box.addButton("Keep the .obj", QMessageBox.RejectRole)
        box.exec_()
        if box.clickedButton() is use:
            self._convert_fbx(fbx_path)
        else:
            self._declined_fbx.add(os.path.abspath(obj_path))       # do not ask again for this file in this session

    # Convert the .fbx to .obj + .mtl in workspace/ on a worker thread, then open the
    # result.
    def _convert_fbx(self, fbx_path: str):
        """Convert an .fbx model into a normal .obj + .mtl (in the workspace folder), then open that."""
        def done(res):
            self.log(f"Converted {os.path.basename(fbx_path)} -> {os.path.basename(res.obj_path)}: {res.polygons:,} polygons, "
                     f"{res.materials_used} materials" + (" (converted earlier, reused)" if res.reused else ""), "ok")
            self._load_obj(res.obj_path)

        self.run_task("Converting .fbx to .obj…", lambda: fbx_import.convert_fbx_to_obj(fbx_path, package.WORKSPACE),
                      done, "upload")

    # ---------------------------------------------------- materials / textures
    # Read the current model again from disk (used after adding textures).
    def reload_model(self):
        if self.input_path:
            self._load_obj(self.input_path)

    # Open the model's folder in the operating system's file browser.
    def open_model_folder(self):
        if self.input_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.input_path)))

    # Ask for a folder of texture images and copy it next to the model (UPDATE of the
    # model's materials; models are never rewritten in place).
    def add_texture_folder(self):
        if self.input_path is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose the folder that holds the texture images")
        if folder:
            self._add_textures([folder])

    # Same, for individual image files.
    def add_texture_files(self):
        if self.input_path is None:
            return
        images = "Images (" + " ".join("*" + e for e in package.IMAGE_EXTS) + ")"
        files, _ = QFileDialog.getOpenFileNames(self, "Choose texture images", "", images)
        if files:
            self._add_textures(files)

    # Copy the images next to the model (never overwriting), report how many were added,
    # then reload so the colours appear.
    def _add_textures(self, sources: list):
        dest = os.path.dirname(self.input_path)
        try:
            copied, already = package.copy_textures(sources, dest)
        except OSError as exc:
            QMessageBox.warning(self, "Add textures", f"The images could not be copied:\n{exc}")
            return
        self.log(f"Added {copied} texture image(s) next to the model ({already} were already there)",
                 "ok" if copied else "warn")
        if copied:
            self.reload_model()                              # read the model again with the new images
        else:
            self._explain("Add textures", "No new image files were copied. Either the images are already next to the "
                                          "model, or the place you chose has no supported image files "
                                          "(png, jpg, jpeg, bmp, tga, tif, webp, dds).")

    # A model finished loading: store it, reset results, show it in the viewer, fill the
    # Materials tab and status card and update the guidance.
    def _on_uploaded(self, path, mesh: MeshData):
        self.input_path, self.base, self.signature = path, mesh, None
        self.embedded = self.stego = self.attacked = None
        self.embedded_path = self.stego_path = self.attacked_path = None
        self.subject_kind = None
        self.last_result = None
        self.msg_panel.clear()
        self.attack_panel.clear()
        self.transform_panel.clear()
        self.materials.show_mesh(mesh)
        if mesh.materials:
            self.history.show_tab(self.materials)           # materials appear right after upload
            c = mesh.texture_counts()
            if (c["missing"] or c["unreadable"]) and not c["minor"]:   # give the list room, there is something to fix
                total = sum(self._split.sizes())
                self._split.setSizes([int(total * 0.50), int(total * 0.50)])
        self.viewer.set_base(mesh)
        self._update_subjects()
        self.status.set_signature(None)
        self.status.set_model(mesh)
        self.topbar.set_model(mesh.name)
        self._stage = "loaded"
        self.set_verdict("LOADED", "info", "Model loaded. Embed a signature or message, or verify it if it was signed by someone else.")
        self.log(f"Loaded {mesh.name}: {mesh.n_vertices:,} vertices, {mesh.raw_face_count:,} faces", "ok")
        self.log(mesh.colour_summary, "ok" if mesh.has_colour else "warn")
        self._refresh_state()

    # ----------------------------------------------------------------- embed
    # EMBED SIGNATURE. Ask where to save, then on a worker thread: load -> generate
    # signature -> embed it -> save as a NEW file. The original is never overwritten.
    def embed(self):
        if not self._need_model("Embed signature", "Embed signature protects a model by hiding a signature inside it."):
            return
        stem, _ = os.path.splitext(self.input_path)
        out, _ = QFileDialog.getSaveFileName(self, "Save embedded model", f"{stem}_embedded.obj",
                                             "Wavefront OBJ (*.obj)")
        if not out:
            return
        if not out.lower().endswith(".obj"):
            out += ".obj"
        src = self.input_path

        def job():
            emb = EmbeddingModule()
            self._run_steps(lambda: emb.load_obj(src), emb.generate_signature,
                            emb.embed_signature, lambda: emb.save_embedded(out))
            return load_obj_mesh(out), emb.signature

        self.run_task("Embedding signature…", job, lambda r: self._on_embedded(out, *r), "embed")

    # Signature embedded: show the signed model beside the original and set the state to
    # EMBEDDED.
    def _on_embedded(self, out, mesh: MeshData, signature: str):
        self.embedded_path, self.embedded, self.signature = out, mesh, signature
        self.status.set_signature(signature)
        self.subject_kind = "embedded"
        self._update_subjects()
        self.viewer.set_subject(mesh, "Embedded")
        self.viewer.set_mode("compare")
        self._stage = "signed"
        self.set_verdict("EMBEDDED", "ok", "Signature hidden in the vertex coordinates. Next: verify.")
        self.log(f"Embedded signature -> {os.path.basename(out)}", "ok")
        self._refresh_state()

    # ---------------------------------------------------------------- verify
    # VERIFY INTEGRITY. Pick the model under test (the signed copy or an uploaded file),
    # then on a worker thread: extract the hidden signature,
    # recompute the expected one and compare. Returns AUTHENTIC or TAMPERED.
    def verify(self):
        if not self._need_model("Verify integrity", "Verify integrity checks whether a signed model has been changed."):
            return
        path = self._subject_path()
        if not path:
            self._explain("Verify integrity",
                          f"The selected model ({(self.subject_kind or '').capitalize()}) has no integrity signature to check.\n\n"
                          "Choose 'Embedded' under 'Model under test', or upload the signed file you want to check.",
                          "Upload model…", self.upload)
            return

        def job():
            ext, ver = ExtractionModule(), VerificationModule()
            self._run_steps(lambda: ext.load_obj(path), ext.extract_signature)
            ver.set_extracted_signature(ext.extracted_signature)
            authentic, message = ver.verify(ext.geometry)
            return dict(file=os.path.basename(path), authentic=authentic, message=message,
                        extracted=ext.extracted_signature, expected=ver.expected_signature,
                        time=datetime.now())

        self.run_task("Verifying…", job, self._on_verified, "verify")

    # Show the verdict (green AUTHENTIC / red TAMPERED), add a row to the Integrity history
    # (saved to disk) and update the guidance.
    def _on_verified(self, r: dict):
        self.last_result = r
        self._stage = "verified"
        if r["authentic"]:
            self.set_verdict("AUTHENTIC", "ok", r["message"])
            self.log(f"{r['file']}: AUTHENTIC", "ok")
        else:
            self.set_verdict("TAMPERED", "bad", r["message"])
            self.log(f"{r['file']}: TAMPERED", "bad")
        self.history.add_entry(r["file"], "AUTHENTIC" if r["authentic"] else "TAMPERED",
                               r["expected"], r["time"].strftime("%Y-%m-%d %H:%M"))
        self._refresh_state()

    # ------------------------------------------------- secret message: sender
    # EMBED MESSAGE (sender). Open the dialog (message, key, robust or fragile, encrypt?),
    # check capacity, ask where to save, then on a worker thread:
    # load -> embed the message -> save -> measure similarity and (robust) run the self-
    # check. Result goes to the Secret message tab.
    def embed_message(self):
        """Sender: hide a short message (+ key) in the loaded model and save it as a NEW file."""
        if not self._need_model("Embed message", "Embed message hides a short text inside a model."):
            return
        cap_plain = stego_codec.capacity_bytes(self.base.n_vertices)
        cap_enc = stego_codec.capacity_bytes(self.base.n_vertices, encrypted=True)
        if cap_plain <= 0:
            QMessageBox.warning(self, "Embed message", "This model is too small to hold a message.")
            return
        robust_info = robust_codec.assess(self.base.vertices, np.unique(self.base.faces))   # can robust mode be used here?
        dlg = MessageEmbedDialog(self, self.base.name, cap_plain, cap_enc, crypto.AVAILABLE and cap_enc > 0, robust_info)
        if dlg.exec_() != QDialog.Accepted:
            return
        message, key, encrypt, robust = dlg.values()
        cap = (robust_info["capacity_encrypted" if encrypt else "capacity_plain"] if robust
               else (cap_enc if encrypt else cap_plain))
        self._last_msg_key = key
        stem, _ = os.path.splitext(self.input_path)
        out, _ = QFileDialog.getSaveFileName(self, "Save stego model", f"{stem}_stego.obj",
                                             "Wavefront OBJ (*.obj)")
        if not out:
            return
        if not out.lower().endswith(".obj"):
            out += ".obj"
        if os.path.abspath(out) == os.path.abspath(self.input_path):
            QMessageBox.warning(self, "Embed message", "Choose a different file name; the original model is never overwritten.")
            return
        src, base = self.input_path, self.base

        def job():
            emb = EmbeddingModule()
            self._run_steps(lambda: emb.load_obj(src), lambda: emb.embed_message(message, key, encrypt, robust),
                            lambda: emb.save_embedded(out))
            mesh = load_obj_mesh(out)                       # re-open the saved file
            sim = similarity_report(base, compute_diff(base, mesh))
            ext = ExtractionModule()                        # self-check: can the saved file be read back?
            ext.load_obj(out)
            ok, _ = ext.extract_message(key)
            res = ext.message_result
            check_ok = ok and res.message == message and res.mode == ("robust" if robust else "fragile")
            note = "Passed" if check_ok else "FAILED: " + res.detail
            if check_ok and robust:                         # also prove it survives a resize + rotation + move
                if robust_codec.self_test(ext.vertices, np.unique(ext.geometry.face_idx), key, message):
                    note = "Passed, incl. resize/rotate/move"
                else:
                    check_ok, note = False, "FAILED: the robust stress test did not pass"
            info = dict(chars=len(message), bytes=len(message.encode("utf-8")), capacity=cap, path=out, encrypted=encrypt,
                        robust=robust, mode_text=(f"Robust ({emb.robust_copies} copies per bit)" if robust else "Fragile (1 copy)"),
                        self_check_ok=check_ok, self_check_note=note)
            return mesh, sim, info, message

        self.run_task("Embedding message…", job, lambda r: self._on_message_embedded(out, *r), "msg_embed")

    # Message hidden: show original vs stego, fill the sender card (length, encryption,
    # mode, capacity used, visual change, self-check).
    def _on_message_embedded(self, out, mesh: MeshData, sim, info: dict, message: str):
        self.stego, self.stego_path, self.last_message = mesh, out, message
        self.stego_encrypted = bool(info.get("encrypted"))
        self._stage = "hidden"
        self.subject_kind = "stego"
        self._update_subjects()
        self.viewer.set_subject(mesh, "Stego")
        self.viewer.set_mode("compare")                     # original vs stego, side by side
        self.msg_panel.show_embedding(info, sim)
        self.history.show_tab(self.msg_panel)
        name = os.path.basename(out)
        if info["self_check_ok"]:
            self.set_verdict("MESSAGE HIDDEN", "ok", f"Saved {name}. Give the file and the key to the receiver.")
            self.log(f"Embedded {info['chars']:,}-character message -> {name} ({sim.verdict.lower()}, "
                     f"max shift {sim.max_pct:.1e} % of model size)", "ok")
        else:
            self.set_verdict("EMBED CHECK FAILED", "bad", info["self_check_note"])
            self.log(f"Embedding self-check failed for {name}: {info['self_check_note']}", "bad")
        self._refresh_state()

    # ----------------------------------------------- secret message: receiver
    # EXTRACT MESSAGE (receiver). Open the dialog (stego file, key, optional original text),
    # then on a worker thread read the message (fragile, then robust).
    def extract_message(self):
        """Receiver: open a saved stego model, enter the key, read the hidden message."""
        last_path = self.stego_path if self.last_message else None
        dlg = MessageExtractDialog(self, last_path, self.last_message)
        if dlg.exec_() != QDialog.Accepted:
            return
        path, key, original = dlg.values()

        def job():
            ext = ExtractionModule()
            self._run_steps(lambda: ext.load_obj(path))     # invalid / unreadable file -> error dialog
            ext.extract_message(key)                        # "no message" is a result, not a crash
            return ext.message_result

        self.run_task("Extracting message…", job, lambda r: self._on_message_extracted(path, original, r),
                      "msg_extract")

    # Show the recovered text, or 'No hidden message found' for a wrong key, plus accuracy
    # if the original text was supplied.
    def _on_message_extracted(self, path, original: str, result):
        self._stage = "extracted"
        cmp = compare_messages(original, result.message) if (original and result.found) else None
        self.msg_panel.show_extraction(result, cmp, original)
        self.history.show_tab(self.msg_panel)
        name = os.path.basename(path)
        if result.status == "ok":
            extra = f" | accuracy {cmp.accuracy_pct:.1f} %, exact match: {'yes' if cmp.exact_match else 'no'}" if cmp else ""
            self.log(f"{name}: message recovered ({len(result.message):,} characters){extra}", "ok")
        elif result.status in ("crc_failed", "decrypt_failed"):
            self.log(f"{name}: message found but damaged ({result.detail})", "warn")
        else:
            self.log(f"{name}: {result.detail}", "bad")
        self._refresh_state()

    # ------------------------------------------------------ scaling attack
    # SIMULATE SCALING. Pick a stego model and its key, choose one factor or the standard
    # sweep (15 factors), run core/attack.evaluate_scaling on a worker thread.
    def scaling_attack(self):
        """Enlarge / shrink ANY stego model and measure how much of its hidden message survives."""
        default = self.stego_path or (self.input_path if self.base is not None else "")
        dlg = ScalingDialog(self, default or "", self._last_msg_key)
        if dlg.exec_() != QDialog.Accepted:
            return
        path, key, factor, save = dlg.values()
        self._last_msg_key = key
        factors = None if factor is None else sorted({1.0, factor})      # always include the no-change baseline

        def job():
            ex = ExtractionModule()
            self._run_steps(lambda: ex.load_obj(path))                   # re-open the saved stego file
            used = np.unique(ex.geometry.face_idx)                       # robust mode reads vertices that faces use
            ref = attack.read_reference(ex.vertices, key, used)          # the message that is really in the file
            results = attack.evaluate_scaling(ex.vertices, key, None, factors, used)
            return results, ref

        self.run_task("Running scaling test…", job,
                      lambda r: self._on_scaling_done(path, factor if save else None, *r), "scaling")

    # Put the scaling results in the Scaling attack tab and (if requested) save the scaled
    # model.
    def _on_scaling_done(self, path: str, save_factor, results: list, ref):
        self._stage = "attacked"
        self._attack_source = path
        mode = "robust, %d copies per bit" % ref.copies if ref.mode == "robust" else "fragile"
        self.attack_panel.add_results(results, os.path.basename(path), ref.encrypted, ref.message, mode)
        self.history.show_tab(self.attack_panel)
        total = sum(self._split.sizes())                       # give the results table room
        self._split.setSizes([int(total * 0.52), int(total * 0.48)])
        base = next((r for r in results if r.factor == 1.0), None)
        scaled = [r for r in results if r.factor != 1.0]
        survived = sum(r.extractable for r in scaled)
        self.log(f"Scaling test on {os.path.basename(path)}: with no change {base.chars_correct_pct:.0f} % recovered; "
                 f"{survived} of {len(scaled)} scaled versions still gave the exact message",
                 "ok" if survived else "warn")
        self._refresh_state()
        if save_factor is not None:                                      # the user ticked "save the attacked model"
            self.save_attacked_model(save_factor)

    # Save a model scaled by the chosen factor as a NEW .obj so it can be tried with Extract
    # message as if received.
    def save_attacked_model(self, factor=None):
        """Save the model scaled by a factor as a NEW .obj file, so it can be sent / tried with Extract message."""
        src = self._attack_source or self.stego_path
        if not src or not os.path.isfile(src):
            self._explain("Save attacked model",
                          "There is no attacked model to save yet. Run a scaling test first: choose the stego model, "
                          "its key and a scale factor.", "Simulate scaling attack…", self.scaling_attack)
            return
        if factor is None or isinstance(factor, bool):
            factor = self.attack_panel.selected_factor()                 # the row the user selected, if any
        if factor is None:
            factor, ok = QInputDialog.getDouble(self, "Save attacked model", "Scale the model by this factor:",
                                                1.10, 0.01, 100.0, 6)
            if not ok:
                return
        stem, _ = os.path.splitext(src)
        default = f"{stem}_scaled_{factor:g}.obj"
        out, _ = QFileDialog.getSaveFileName(self, "Save attacked model", default, "Wavefront OBJ (*.obj)")
        if not out:
            return
        if not out.lower().endswith(".obj"):
            out += ".obj"
        if os.path.abspath(out) == os.path.abspath(src):
            QMessageBox.warning(self, "Save attacked model", "Choose a different file name; the original file is never overwritten.")
            return

        def job():
            copied = attack.save_scaled_model(src, out, factor)
            return load_obj_mesh(out), copied

        self.run_task("Saving attacked model…", job, lambda r: self._on_attacked_saved(src, out, factor, *r), "scaling")

    # Report the saved attacked file and show it in the viewer as the 'Attacked' model.
    def _on_attacked_saved(self, src: str, out: str, factor: float, mesh: MeshData, copied: list):
        self.attacked, self.attacked_path = mesh, out
        name = os.path.basename(out)
        self.log(f"Saved attacked model {name} (scaled by x{factor:g}"
                 + (f"; also copied {', '.join(copied)}" if copied else "") + "). Open it with Extract message to try it as the receiver.", "ok")
        self.statusBar().showMessage(f"Saved {name}", 4000)
        # show it next to the original when it is the same model the session works on
        if self.base is not None and mesh.n_vertices == self.base.n_vertices:
            self.subject_kind = "attacked"
            self._update_subjects()
            self.viewer.set_subject(mesh, "Attacked")
            self.viewer.set_mode("compare")
        self._refresh_state()

    # ------------------------------------------------------ rotation and translation attacks
    # SIMULATE ROTATION / TRANSLATION. Pick a stego model and key, then run the standard set
    # (rotation 15 tests, translation 9 tests) or one custom test.
    def transform_attack(self, kind: str):
        """Rotate or move ANY stego model and measure how much of its hidden message survives."""
        default = self.stego_path or (self.input_path if self.base is not None else "")
        dlg = TransformDialog(self, kind, default or "", self._last_msg_key)
        if dlg.exec_() != QDialog.Accepted:
            return
        path, key, one, save = dlg.values()
        self._last_msg_key = key
        tests = [(kind, one[0], one[1])] if one else attack.standard_transforms(kind)
        word = "rotation" if kind == "rotation" else "translation"

        def job():
            ex = ExtractionModule()
            self._run_steps(lambda: ex.load_obj(path))
            used = np.unique(ex.geometry.face_idx)
            ref = attack.read_reference(ex.vertices, key, used)
            results = attack.evaluate_transforms(ex.vertices, key, tests, used)
            return results, ref

        self.run_task(f"Running {word} test…", job,
                      lambda r: self._on_transform_done(path, word, tests[0] if (save and one) else None, *r), kind)

    # Put the rotation/translation results in their tab.
    def _on_transform_done(self, path: str, word: str, save_spec, results: list, ref):
        self._stage = "attacked"
        self._attack_source = path
        mode = "robust, %d copies per bit" % ref.copies if ref.mode == "robust" else "fragile"
        self.transform_panel.add_results(results, os.path.basename(path), ref.encrypted, ref.message, mode)
        self.history.show_tab(self.transform_panel)
        total = sum(self._split.sizes())
        self._split.setSizes([int(total * 0.52), int(total * 0.48)])
        base = results[0]
        attacked = results[1:]
        survived = sum(r.extractable for r in attacked)
        self.log(f"The {word} test on {os.path.basename(path)}: with no change {base.chars_correct_pct:.0f} % recovered; "
                 f"{survived} of {len(attacked)} attacked versions still gave the exact message",
                 "ok" if survived == len(attacked) else "warn")
        self._refresh_state()
        if save_spec is not None:
            self.save_transformed_model(save_spec)

    # Save the rotated or moved model chosen in the table as a NEW .obj.
    def save_transformed_model(self, spec=None):
        """Save the model with a rotation or shift as a NEW .obj file, so it can be tried with Extract message."""
        src = self._attack_source or self.stego_path
        if not src or not os.path.isfile(src):
            self._explain("Save attacked model",
                          "There is no attacked model to save yet. Run a rotation or translation test first.",
                          "Simulate rotation attack…", lambda: self.transform_attack("rotation"))
            return
        if spec is None or isinstance(spec, bool):
            spec = self.transform_panel.selected()
        if spec is None:
            QMessageBox.information(self, "Save attacked model",
                                    "Select an attack row in the Rotation and translation tab first.")
            return
        kind, axis, value = spec
        stem, _ = os.path.splitext(src)
        tag = f"rot{axis}_{value:g}" if kind == "rotation" else f"move{axis}_{value:g}pct"
        out, _ = QFileDialog.getSaveFileName(self, "Save attacked model", f"{stem}_{tag}.obj", "Wavefront OBJ (*.obj)")
        if not out:
            return
        if not out.lower().endswith(".obj"):
            out += ".obj"
        if os.path.abspath(out) == os.path.abspath(src):
            QMessageBox.warning(self, "Save attacked model", "Choose a different file name; the original file is never overwritten.")
            return

        def job():
            copied = attack.save_transformed_model(src, out, kind, axis, value)
            return load_obj_mesh(out), copied

        self.run_task("Saving attacked model…", job,
                      lambda r: self._on_transformed_saved(out, kind, axis, value, *r), kind)

    # Report the saved attacked file and show it in the viewer.
    def _on_transformed_saved(self, out: str, kind: str, axis: str, value: float, mesh: MeshData, copied: list):
        self.attacked, self.attacked_path = mesh, out
        what = f"rotated {value:g} degrees about {axis}" if kind == "rotation" else f"moved {value:g} % of its size along {axis}"
        self.log(f"Saved attacked model {os.path.basename(out)} ({what}"
                 + (f"; also copied {', '.join(copied)}" if copied else "") + "). Open it with Extract message to try it as the receiver.", "ok")
        self.statusBar().showMessage(f"Saved {os.path.basename(out)}", 4000)
        if self.base is not None and mesh.n_vertices == self.base.n_vertices:
            self.subject_kind = "attacked"
            self._update_subjects()
            self.viewer.set_subject(mesh, "Attacked")
            self.viewer.set_mode("compare")
        self._refresh_state()

    # ------------------------------------------------------ subject handling
    # Which file 'Verify' will check: the signed copy made in this session, or the file just
    # uploaded (a message-only stego model carries no signature).
    def _subject_path(self):
        """File that Verify will check.

        * the signed copy made in this session, or
        * the file that was just uploaded, e.g. a signed model received from someone else.
        A message-only stego model carries no signature, so it is not offered.
        """
        if self.subject_kind is None:
            return self.input_path if self.base is not None else None
        if self.subject_kind == "embedded":
            return self.embedded_path
        return None

    # Refill the 'Model under test' list with the files that can be verified.
    def _update_subjects(self):
        options = []
        if self.embedded is not None:
            options.append(("Embedded", "embedded"))
        if self.stego is not None:
            options.append(("Stego", "stego"))
        if self.attacked is not None:
            options.append(("Attacked", "attacked"))
        self.status.set_subjects(options, self.subject_kind)

    # The user picked another model under test: show it in the viewer and recompute the
    # difference from the original.
    def _on_subject_changed(self, kind: str):
        if kind == self.subject_kind:
            return
        self.subject_kind = kind
        mesh = {"embedded": self.embedded, "stego": self.stego, "attacked": self.attacked}[kind]
        mode = self.viewer.mode()
        self.viewer.set_subject(mesh, kind.capitalize())
        self.viewer.set_mode(mode)
        self._refresh_state()

    # Show the geometry difference (modified vertices, max/mean displacement, topology) in
    # the status panel.
    def _on_diff(self, d: MeshDiff | None):
        self.diff = d
        self.status.set_diff(d)

    # ---------------------------------------------------------------- output
    # Save the last verification result as a text report (core/report.py). Explains if there
    # is no result yet.
    def export_report(self):
        if not self.last_result:
            self._explain("Export report",
                          "The report describes a verification result, and none exists yet.\n\n"
                          "Click Verify integrity first, then export the report.",
                          "Verify integrity…" if self.base is not None else None, self.verify)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save report", f"report_{datetime.now():%Y%m%d_%H%M%S}.txt", "Text (*.txt)")
        if not path:
            return
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(build_report(self.last_result, self.diff))
        self.log(f"Report saved: {path}", "ok")

    # After confirmation, clear the loaded models and results (the saved history is KEPT)
    # and return the screen to its start state. This is the Reset-session part of Delete.
    def reset_session(self):
        if QMessageBox.question(self, "Reset session",
                                "Clear the loaded models and results? (History is kept.)") != QMessageBox.Yes:
            return
        self.base = self.embedded = self.stego = self.attacked = None
        self.input_path = self.embedded_path = self.stego_path = self.attacked_path = None
        self._attack_source = None
        self.signature = self.subject_kind = self.last_result = self.last_message = None
        self._stage = "start"
        self._declined_fbx.clear()
        self.msg_panel.clear()
        self.attack_panel.clear()
        self.transform_panel.clear()
        self.materials.clear()
        self.stego_encrypted, self._last_msg_key = False, ""
        self.viewer.set_base(None)
        self._update_subjects()
        self.status.set_signature(None)
        self.status.set_model(None)
        self.topbar.set_model("No model")
        self.set_verdict("PENDING", "neutral", "Upload a model to begin")
        self.sidebar.set_active(None)
        self.log("Session reset", "warn")
        self._refresh_state()

    # Qt calls this when the window closes: wait for running tasks and shut the 3D viewer
    # down cleanly.
    def closeEvent(self, e):
        for t in list(self._tasks):
            t.wait(3000)
        self.viewer.shutdown()
        super().closeEvent(e)
