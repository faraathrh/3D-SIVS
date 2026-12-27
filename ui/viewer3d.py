# ================================================================================================
# FILE: ui/viewer3d.py
# PURPOSE: the embedded 3D viewer (PyVista inside the Qt window). Modes: Model, Side by side
# (original vs modified, cameras linked) and
# Difference map (vertices coloured by how far they moved). Controls: render style, camera view,
# up axis, axes, grid, reset view, save image.
# ================================================================================================
"""Embedded 3D viewer (PyVista inside the Qt window).

Modes
-----
model       one model, with a switch between original / subject
compare     original and subject side by side, cameras linked
difference  subject coloured by per-vertex displacement from the original,
            modified vertices marked
"""
from __future__ import annotations

import numpy as np
# NOTE: pyvista is imported here but not used directly (pyvistaqt and ui/mesh_render.py use it),
# so this import is a harmless leftover.
import pyvista as pv
from pyvistaqt import QtInteractor
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
                             QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from core.mesh_loader import MeshData, MeshDiff, compute_diff
from ui import theme
from ui.mesh_render import colour_items, geometry as _polydata

# "Original colours" shows the colours / materials / textures stored in the model file
# (or the default solid colour if the file has none).
STYLES = ["Original colours", "Solid", "Solid + edges", "Wireframe", "Points"]
VIEWS = ["Isometric", "Front", "Right", "Top", "Inside"]
UP_AXES = ["Y up", "Z up"]          # which axis of the model points up (most .obj files are Y up)


# Put the camera in a standard view (Isometric, Front, Right, Top or Inside) that keeps the
# model upright for Y-up or Z-up files.
def _place_camera(plotter, view: str, z_up: bool):
    """Standard camera views that keep the model upright for either up axis.

    "Inside" puts the camera at eye height near one end of the model, looking along it: the view
    you want for a room or any interior scene, instead of looking at it from outside.
    """
    up = np.array([0.0, 0.0, 1.0] if z_up else [0.0, 1.0, 0.0])
    cam = plotter.camera
    cam.view_angle = 30.0
    if view == "Inside":
        b = plotter.renderer.bounds
        lo, hi = np.array([b[0], b[2], b[4]]), np.array([b[1], b[3], b[5]])
        v = 2 if z_up else 1                                  # index of the vertical axis
        horizontal = [i for i in range(3) if i != v]
        walk = max(horizontal, key=lambda i: hi[i] - lo[i])   # the long direction of the room
        centre = (lo + hi) / 2
        eye = centre.copy()
        eye[v] = lo[v] + 0.55 * (hi[v] - lo[v])               # about eye height in a room
        eye[walk] = hi[walk] - 0.06 * (hi[walk] - lo[walk])   # stand near one end
        target = centre.copy()
        target[v] = eye[v] - 0.05 * (hi[v] - lo[v])
        target[walk] = lo[walk] + 0.3 * (hi[walk] - lo[walk])
        cam.position, cam.focal_point, cam.up = tuple(eye), tuple(target), tuple(up)
        cam.view_angle = 75.0                                 # wide lens, like a person looking around
        plotter.reset_camera_clipping_range()
        return
    front = np.array([0.0, -1.0, 0.0] if z_up else [0.0, 0.0, 1.0])       # direction towards the camera for "Front"
    right = np.array([1.0, 0.0, 0.0])
    direction, view_up = {
        "Isometric": (right + front + 0.7 * up, up),
        "Front": (front, up),
        "Right": (right, up),
        "Top": (up, -front),
    }[view]
    cam.position = tuple(np.array(cam.focal_point) + direction / np.linalg.norm(direction) * max(cam.distance, 1e-6))
    cam.up = tuple(view_up)
    plotter.reset_camera()                                                  # fit the whole model in view
MODES = [("model", "Model"), ("compare", "Side by side"), ("difference", "Difference map")]


# The viewer widget: one or two PyVista panes plus a control bar.
class Viewer3D(QWidget):
    # NOTE: this signal is emitted when the mode changes but nothing in the application
    # listens to it (harmless leftover).
    modeChanged = pyqtSignal(str)
    diffComputed = pyqtSignal(object)      # MeshDiff or None

    # Start with no model; remember the current mode, style and which model is in focus.
    def __init__(self, parent=None):
        super().__init__(parent)
        self._base: MeshData | None = None
        self._subject: MeshData | None = None
        self._subject_label = "Subject"
        self._mode = "model"
        self._style = STYLES[0]
        self._focus = "base"               # which model 'model' mode shows
        self._diff: MeshDiff | None = None
        self._syncing = False
        self._build()

    # ------------------------------------------------------------------ UI
    # Create the mode buttons, the style/view/up-axis lists, the axes and grid tick boxes
    # and the PyVista panes (second pane for side by side).
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(0)
        self._mode_group = QButtonGroup(self)
        self._mode_buttons = {}
        for i, (key, text) in enumerate(MODES):
            b = QPushButton(text)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setProperty("pos", "left" if i == 0 else "right" if i == len(MODES) - 1 else "mid")
            b.setChecked(key == self._mode)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            self._mode_group.addButton(b)
            self._mode_buttons[key] = b
            bar.addWidget(b)
        self._mode_buttons["compare"].setToolTip(
            "Original and modified model side by side. Available after you embed a signature or message.")
        self._mode_buttons["difference"].setToolTip(
            "Colours the model by how far each vertex moved. Available after you embed a signature or message.")
        bar.addSpacing(12)

        self._focus_combo = QComboBox()
        self._focus_combo.setToolTip("Which model to show in Model mode")
        self._focus_combo.currentIndexChanged.connect(self._on_focus)
        bar.addWidget(self._focus_combo)
        bar.addStretch()
        root.addLayout(bar)                                  # row 1: what to show
        bar = QHBoxLayout()                                  # row 2: how to show it
        bar.setSpacing(0)

        self._style_combo = QComboBox()
        self._style_combo.addItems(STYLES)
        self._style_combo.setToolTip("Render style. 'Original colours' shows the model's own colours and textures.")
        self._style_combo.currentTextChanged.connect(self._on_style)
        bar.addWidget(self._style_combo)
        bar.addSpacing(6)

        self._view_combo = QComboBox()
        self._view_combo.addItems(["View…"] + VIEWS)
        self._view_combo.setToolTip("Standard camera views")
        self._view_combo.currentTextChanged.connect(self._on_view)
        bar.addWidget(self._view_combo)
        bar.addSpacing(6)
        self._up_combo = QComboBox()
        self._up_combo.addItems(UP_AXES)
        self._up_combo.setToolTip("Which axis points up in this model. If the model looks lying on its side, switch this.")
        self._up_combo.currentIndexChanged.connect(lambda _=None: self.reset_camera())
        bar.addWidget(self._up_combo)
        bar.addSpacing(6)

        self._axes_cb = QCheckBox("Axes")
        self._axes_cb.setChecked(True)
        self._axes_cb.toggled.connect(self._on_axes)
        self._grid_cb = QCheckBox("Grid")
        self._grid_cb.toggled.connect(lambda _=None: self._render())
        for cb in (self._axes_cb, self._grid_cb):                 # wide enough for the label on any font, with a gap
            cb.setMinimumWidth(cb.fontMetrics().horizontalAdvance(cb.text()) + 34)
        bar.addWidget(self._axes_cb)
        bar.addSpacing(10)
        bar.addWidget(self._grid_cb)
        bar.addSpacing(10)

        reset = QPushButton("Reset view")
        reset.clicked.connect(self.reset_camera)
        shot = QPushButton("Save image")
        shot.setToolTip("Save what you see as a PNG. In Side by side mode both models are saved in one picture.")
        shot.clicked.connect(self.save_image)
        bar.addStretch()
        bar.addWidget(reset)
        bar.addSpacing(6)
        bar.addWidget(shot)
        root.addLayout(bar)

        self._stack = QStackedWidget()
        empty = QLabel("No model loaded\nUse Upload to open an .obj file")
        empty.setObjectName("empty")
        empty.setAlignment(Qt.AlignCenter)
        self._stack.addWidget(empty)

        panes = QWidget()
        pl = QHBoxLayout(panes)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self._a = QtInteractor(panes)
        self._b = QtInteractor(panes)
        for p in (self._a, self._b):
            p.set_background(theme.VIEW_BOTTOM, top=theme.VIEW_TOP)
            p.add_axes(color=theme.MUTED)
            p.enable_anti_aliasing("fxaa")
            pl.addWidget(p, 1)
        self._b.setVisible(False)
        self._stack.addWidget(panes)
        root.addWidget(self._stack, 1)

        # keep the two cameras locked together in side-by-side mode
        self._a.camera.AddObserver("ModifiedEvent", lambda *_: self._sync(self._a, self._b))
        self._b.camera.AddObserver("ModifiedEvent", lambda *_: self._sync(self._b, self._a))
        self._refresh_controls()

    # Keep the two cameras identical so rotating one pane rotates the other (guarded by a
    # flag to avoid an endless loop).
    def _sync(self, src: QtInteractor, dst: QtInteractor):
        if self._syncing or not dst.isVisible():
            return
        self._syncing = True
        try:
            dst.camera.DeepCopy(src.camera)
            dst.render()
        finally:
            self._syncing = False

    # ------------------------------------------------------------- public API
    # Set the original model and redraw.
    def set_base(self, mesh: MeshData | None):
        self._base = mesh
        if mesh is not None and mesh.has_colour and self._style != "Original colours":
            self._style_combo.setCurrentText("Original colours")     # show the model's own colours straight away
        self._subject = None
        self._diff = None
        self._focus = "base"
        self._mode = "model"
        self.diffComputed.emit(None)
        self._refresh_controls()
        self._render(reset=True)

    # Set the modified model (signed, stego or attacked), compute the difference from the
    # original and redraw.
    def set_subject(self, mesh: MeshData | None, label: str = "Subject"):
        self._subject, self._subject_label = mesh, label
        self._diff = None
        if mesh is not None and self._base is not None:
            try:
                self._diff = compute_diff(self._base, mesh)
            except ValueError:
                self._diff = None
        self.diffComputed.emit(self._diff)
        if mesh is None and self._mode != "model":
            self._mode = "model"
        self._refresh_controls()
        self._render()

    # Switch between Model, Side by side and Difference map.
    def set_mode(self, mode: str):
        if mode != "model" and (self._subject is None or (mode == "difference" and self._diff is None)):
            mode = "model"
        self._mode = mode
        self._refresh_controls()
        self._render(reset=(mode == "compare"))
        self.modeChanged.emit(mode)

    # Current mode.
    def mode(self) -> str:
        return self._mode

    # True if the 'Z up' option is chosen.
    def _z_up(self) -> bool:
        return self._up_combo.currentIndex() == 1

    # Back to the standard upright 3/4 view.
    def reset_camera(self):
        """Back to the standard upright 3/4 view."""
        for p in self._visible_panes():
            _place_camera(p, "Isometric", self._z_up())
            p.render()

    # Save a picture of the view (both models side by side in one image when in compare
    # mode).
    def save_image(self):
        if self._base is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save image", "view.png", "PNG image (*.png)")
        if not path:
            return
        panes = self._visible_panes()
        if len(panes) == 2:                                 # Side by side: save both models in one picture
            from PIL import Image
            imgs = [p.screenshot(return_img=True) for p in panes]
            h = min(i.shape[0] for i in imgs)
            Image.fromarray(np.hstack([i[:h] for i in imgs])).save(path)
        else:
            self._a.screenshot(path)

    # Close the PyVista panes cleanly when the window closes.
    def shutdown(self):
        for p in (self._a, self._b):
            try:
                p.close()
            except Exception:
                pass

    # ---------------------------------------------------------------- slots
    # Choose which model 'Model' mode shows (original or modified).
    def _on_focus(self, idx):
        self._focus = "base" if idx <= 0 else "subject"
        if self._mode == "model":
            self._render()

    # Change the render style and redraw.
    def _on_style(self, text):
        self._style = text
        self._render()

    # Show or hide the axes marker.
    def _on_axes(self, on):
        for p in (self._a, self._b):
            (p.show_axes if on else p.hide_axes)()
            p.render()

    # Change the camera view.
    def _on_view(self, text):
        if text not in VIEWS:
            return
        for p in self._visible_panes():
            _place_camera(p, text, self._z_up())
            p.render()
        self._view_combo.blockSignals(True)
        self._view_combo.setCurrentIndex(0)
        self._view_combo.blockSignals(False)

    # ------------------------------------------------------------ rendering
    # The panes currently shown (one, or two in side-by-side).
    def _visible_panes(self):
        return [p for p in (self._a, self._b) if p.isVisible()]

    # Enable or disable controls depending on what is loaded and the mode.
    def _refresh_controls(self):
        has_subject = self._subject is not None
        self._mode_buttons["compare"].setEnabled(has_subject)
        self._mode_buttons["difference"].setEnabled(has_subject and self._diff is not None)
        for k, b in self._mode_buttons.items():
            b.setChecked(k == self._mode)
        self._focus_combo.blockSignals(True)
        self._focus_combo.clear()
        self._focus_combo.addItem("Original")
        if has_subject:
            self._focus_combo.addItem(self._subject_label)
        self._focus_combo.setCurrentIndex(1 if (has_subject and self._focus == "subject") else 0)
        self._focus_combo.setEnabled(has_subject and self._mode == "model")
        self._focus_combo.setToolTip("Which model to show." if self._focus_combo.isEnabled() else
                                     "Available in Model mode once a second model exists (after you embed or save an attacked copy).")
        self._focus_combo.blockSignals(False)

    # Translate the chosen render style into PyVista drawing options (solid, edges,
    # wireframe, points).
    def _style_kwargs(self) -> dict:
        s = self._style
        if s in ("Original colours", "Solid"):
            return dict(smooth_shading=True)
        if s == "Solid + edges":
            return dict(smooth_shading=True, show_edges=True, edge_color="#1d2a4a", line_width=0.5)
        if s == "Wireframe":
            return dict(style="wireframe", line_width=1)
        return dict(style="points", point_size=2, render_points_as_spheres=False)

    # Draw one model in one pane: clear, enable three-point lighting (key, fill, back) so
    # shapes look 3D, add the mesh with its own colours / textures,
    # or a 'Displacement' colour map plus red points for moved vertices in difference mode,
    # then add the title and optional grid.
    def _draw(self, plotter: QtInteractor, mesh: MeshData, title: str, diff: MeshDiff | None = None):
        plotter.clear()
        # clear() also removes every light, which left the scene unlit and every model flat.
        # Three-point lighting (key + fill + back) gives surfaces visible 3D shading.
        plotter.enable_3_lights()
        try:
            plotter.remove_scalar_bar("Displacement", render=False)
        except Exception:
            pass
        pd = _polydata(mesh)
        items = colour_items(mesh) if (diff is None and self._style == "Original colours") else None
        if items:                                           # the model's own colours / materials / textures
            for i, (part, kw) in enumerate(items):
                actor = plotter.add_mesh(part, name=f"mesh{i}", specular=0.3, show_scalar_bar=False,
                                         **{**self._style_kwargs(), **kw})
                if "texture" in kw:
                    actor.prop.interpolation = "Gouraud"    # smooth shading using the supplied normals
        elif diff is None:
            plotter.add_mesh(pd, color=theme.MESH_COLOR, name="mesh", specular=0.3, **self._style_kwargs())
        else:
            pd = pd.copy(deep=False)
            pd["Displacement"] = diff.disp
            hi = max(diff.max_disp, 1e-12)
            plotter.add_mesh(
                pd, scalars="Displacement", cmap="turbo", clim=[0.0, hi], name="mesh",
                scalar_bar_args=dict(title="Displacement", fmt="%.1e", color=theme.TEXT,
                                     vertical=False, position_x=0.25, position_y=0.04,
                                     width=0.5, height=0.05),
                **self._style_kwargs())
            idx = np.flatnonzero(diff.disp > diff.tol)
            if idx.size:
                if idx.size > 20000:
                    idx = idx[:: int(np.ceil(idx.size / 20000))]
                plotter.add_points(mesh.vertices[idx], color=theme.BAD, point_size=7,
                                   render_points_as_spheres=True, name="modified")
        plotter.add_text(title, position="upper_left", font_size=9, color=theme.TEXT,
                         name="title", shadow=False)
        if self._grid_cb.isChecked():
            plotter.show_grid(color="#3a4666")

    # Decide what to draw for the current mode (model / compare / difference) and refresh
    # the panes.
    def _render(self, reset: bool = False):
        if self._base is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        base, subj, mode = self._base, self._subject, self._mode

        if mode == "compare" and subj is not None:
            self._b.setVisible(True)
            self._draw(self._a, base, f"ORIGINAL   {base.n_vertices:,} vertices")
            self._draw(self._b, subj, f"{self._subject_label.upper()}   {subj.n_vertices:,} vertices")
            self._b.camera.DeepCopy(self._a.camera)
        elif mode == "difference" and subj is not None and self._diff is not None:
            self._b.setVisible(False)
            self._draw(self._a, subj, f"DIFFERENCE  original → {self._subject_label.lower()}", self._diff)
        else:
            self._b.setVisible(False)
            show = subj if (self._focus == "subject" and subj is not None) else base
            label = self._subject_label if show is subj and subj is not None else "Original"
            self._draw(self._a, show,
                       f"{label.upper()}   {show.n_vertices:,} vertices | {show.n_triangles:,} triangles")

        if reset:
            for p in self._visible_panes():
                _place_camera(p, "Isometric", self._z_up())
        for p in self._visible_panes():
            p.render()
