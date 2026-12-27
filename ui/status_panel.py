# ================================================================================================
# FILE: ui/status_panel.py
# PURPOSE: the right-hand column: integrity status (the big verdict), the embedded signature
# (with Copy), the geometry comparison with the original
# (modified vertices, max and mean displacement, topology) and the model card. It contains the
# 'Model under test' list.
# ================================================================================================
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.mesh_loader import MeshData, MeshDiff
from ui import theme
from ui.widgets import card


# Right-hand results column. Emits subjectChanged and signatureCopied signals.
class StatusPanel(QWidget):
    """Right-hand column: verdict, signature, geometry difference, model info."""
    subjectChanged = pyqtSignal(str)       # "embedded" | "stego" | "attacked"
    signatureCopied = pyqtSignal()

    # Stack the four cards.
    def __init__(self):
        super().__init__()
        self.setMinimumWidth(320)
        self._signature: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(self._integrity_card())
        lay.addWidget(self._signature_card())
        lay.addWidget(self._geometry_card())
        lay.addWidget(self._model_card())
        lay.addStretch()

    # ----------------------------------------------------------------- cards
    # Card with the large verdict text, a sentence under it and the 'Model under test' list.
    def _integrity_card(self):
        c, cl = card("Integrity status")
        self._verdict = QLabel("PENDING")
        self._verdict.setObjectName("verdict")
        self._verdict_sub = QLabel("Upload a model to begin")
        self._verdict_sub.setObjectName("verdictSub")
        self._verdict_sub.setWordWrap(True)
        self._verdict_sub.setMinimumHeight(36)         # room for two lines so the sentence is never cut off
        cl.addWidget(self._verdict)
        cl.addWidget(self._verdict_sub)
        sep = QFrame()
        sep.setObjectName("sep")
        cl.addWidget(sep)
        row = QHBoxLayout()
        k = QLabel("Model under test")
        k.setObjectName("fieldKey")
        self._subject = QComboBox()
        self._subject.currentIndexChanged.connect(lambda _: self._emit_subject())
        row.addWidget(k)
        row.addStretch()
        row.addWidget(self._subject)
        cl.addLayout(row)
        return c

    # Card showing the signature in monospace with a 'Copy full signature' button.
    def _signature_card(self):
        c, cl = card("Embedded signature (SHA-256)")
        self._hash = QLabel("—")
        self._hash.setObjectName("mono")
        self._hash.setWordWrap(True)
        self._hash.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self._hash)
        copy = QPushButton("Copy full signature")
        copy.clicked.connect(self._copy)
        cl.addWidget(copy)
        return c

    # Card with four values: modified vertices, max displacement, mean displacement,
    # topology.
    def _geometry_card(self):
        c, cl = card("Geometry vs. original")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        self._diff = {}
        rows = [("mod", "Modified vertices"), ("max", "Max displacement"),
                ("mean", "Mean displacement"), ("topo", "Topology")]
        for r, (key, text) in enumerate(rows):
            k = QLabel(text)
            k.setObjectName("fieldKey")
            v = QLabel("—")
            v.setObjectName("fieldVal")
            v.setAlignment(Qt.AlignRight)
            grid.addWidget(k, r, 0)
            grid.addWidget(v, r, 1)
            self._diff[key] = v
        cl.addLayout(grid)
        return c

    # Card with the model name, counts and colour summary.
    def _model_card(self):
        c, cl = card("Model")
        self._name = QLabel("No model loaded")
        self._name.setObjectName("fieldVal")
        self._name.setWordWrap(True)
        self._stats = QLabel("")
        self._stats.setObjectName("fieldKey")
        self._stats.setWordWrap(True)
        cl.addWidget(self._name)
        cl.addWidget(self._stats)
        return c

    # ------------------------------------------------------------------- API
    # Set the verdict text, its colour (by kind) and the sentence under it.
    def set_verdict(self, text: str, kind: str, sub: str = ""):
        self._verdict.setText(text)
        self._verdict.setStyleSheet(f"color: {theme.STATE_COLORS[kind]};")
        self._verdict_sub.setText(sub)

    # Current verdict text.
    def verdict_text(self) -> str:
        return self._verdict.text()

    # Show the signature (or a dash).
    def set_signature(self, signature: str | None):
        self._signature = signature
        self._hash.setText(signature or "—")

    # Show model name, vertex/face counts, bounding diagonal and colour summary.
    def set_model(self, mesh: MeshData | None):
        if mesh is None:
            self._name.setText("No model loaded")
            self._stats.setText("")
            return
        self._name.setText(mesh.name)
        self._stats.setText(f"{mesh.n_vertices:,} vertices  |  {mesh.raw_face_count:,} faces\n"
                            f"Bounding diagonal: {mesh.diagonal:.4g} units\n{mesh.colour_summary}")

    # Show the geometry difference numbers (or dashes when there is none).
    def set_diff(self, d: MeshDiff | None):
        if d is None:
            for v in self._diff.values():
                v.setText("—")
            return
        self._diff["mod"].setText(f"{d.modified:,}")
        self._diff["max"].setText(f"{d.max_disp:.3e}")
        self._diff["mean"].setText(f"{d.mean_disp:.3e}")
        self._diff["topo"].setText("Changed" if d.topology_changed else "Unchanged")

    # Refill the 'Model under test' list from [(label, key), ...] without firing signals.
    def set_subjects(self, options: list[tuple[str, str]], current: str | None):
        """options = [(label, key), ...]"""
        self._subject.blockSignals(True)
        self._subject.clear()
        for label, key in options:
            self._subject.addItem(label, key)
        i = self._subject.findData(current)
        if i >= 0:
            self._subject.setCurrentIndex(i)
        self._subject.setEnabled(self._subject.count() > 1)
        self._subject.setToolTip("Which model Verify integrity checks and the viewer compares with the original."
                                 if self._subject.isEnabled() else
                                 "Becomes available when there is more than one model to choose from (embedded, stego, attacked).")
        self._subject.blockSignals(False)

    # ----------------------------------------------------------------- slots
    # Tell the window the user picked another model under test.
    def _emit_subject(self):
        key = self._subject.currentData()
        if key:
            self.subjectChanged.emit(key)

    # Copy the full signature to the clipboard and announce it.
    def _copy(self):
        if self._signature:
            QGuiApplication.clipboard().setText(self._signature)
            self.signatureCopied.emit()
