# ================================================================================================
# FILE: ui/materials_panel.py
# PURPOSE: bottom tab 'Materials': every material of the loaded model with its colour, triangle
# count, the texture image it needs and whether that image
# was found. Buttons: Add texture folder / files, Open model folder, Reload model. This is where
# a missing texture is fixed (the UPDATE in CRUD).
# ================================================================================================
"""Bottom-panel tab: every material of the loaded model, its colour, the texture image it needs,
and whether that image was found. This is where a missing texture folder is noticed and fixed."""
import os

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from core.mesh_loader import MeshData
from ui import theme

HEADERS = ["Material", "Colour", "Triangles", "Texture image it needs", "Status"]
STATUS = {"found": ("Found", theme.OK), "missing": ("MISSING", theme.BAD),
          "unreadable": ("Cannot read", theme.WARN), "": ("Colour only", theme.MUTED)}


# The Materials tab. Emits addFolderClicked, addFilesClicked, openFolderClicked and
# reloadClicked; the window decides what they do.
class MaterialsPanel(QWidget):
    addFolderClicked = pyqtSignal()
    addFilesClicked = pyqtSignal()
    openFolderClicked = pyqtSignal()
    reloadClicked = pyqtSignal()

    # Build the summary line, help text, table and the four buttons.
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        self._summary = QLabel("Upload a model to see its materials.")
        self._summary.setObjectName("fieldVal")
        self._summary.setWordWrap(True)
        lay.addWidget(self._summary)
        self._help = QLabel("")
        self._help.setObjectName("fieldKey")
        self._help.setWordWrap(True)
        lay.addWidget(self._help)

        self._table = QTableWidget(0, len(HEADERS))
        self._table.setHorizontalHeaderLabels(HEADERS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        h = self._table.horizontalHeader()
        for c in (0, 1, 2, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self._table, 1)

        row = QHBoxLayout()
        self._supported = QLabel("Supported: .obj + .mtl + texture images (png, jpg, bmp, tga, tif, webp, dds), "
                                 "or a .zip containing them.")
        self._supported.setObjectName("fieldKey")
        row.addWidget(self._supported, 1)
        self._buttons = []
        for text, signal, tip in (
                ("Add texture folder…", self.addFolderClicked, "Choose the folder that holds the images (for example the 'Texture' folder)."),
                ("Add texture files…", self.addFilesClicked, "Choose individual image files."),
                ("Open model folder", self.openFolderClicked, "Show where the model's files are."),
                ("Reload model", self.reloadClicked, "Read the model again after adding images.")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, s=signal: s.emit())
            row.addWidget(b)
            self._buttons.append(b)
        lay.addLayout(row)
        self.clear()

    # ------------------------------------------------------------------ API
    # Empty the table and disable the buttons (no model loaded).
    def clear(self):
        self._table.setRowCount(0)
        self._summary.setText("Upload a model to see its materials.")
        self._help.setText("")
        for b in self._buttons:
            b.setEnabled(False)

    # Fill the table. First a summary sentence in OK / WARN / muted colour (all textures
    # found / some missing / missing but minor), a 'how to fix' hint,
    # then one row per material sorted with missing textures first (MISSING in red, Found in
    # green, colour only).
    def show_mesh(self, mesh: MeshData):
        for b in self._buttons:
            b.setEnabled(True)
        self._table.setRowCount(0)
        if not mesh.materials:
            self._summary.setText(mesh.colour_summary)
            self._help.setText("")
            return
        c = mesh.texture_counts()
        folder = os.path.dirname(mesh.path)
        bad = c["missing"] + c["unreadable"]
        if bad and c["minor"]:
            self._summary.setText(f"{len(mesh.materials)} materials loaded. {bad} texture image(s) missing, but they affect only "
                                  f"{c['affected_triangles']:,} of {mesh.n_triangles:,} triangles, so the model looks complete.")
            self._summary.setStyleSheet(f"color: {theme.MUTED};")
            self._help.setText("")
        elif bad:
            self._summary.setText(f"{c['found']} of {c['wanted']} texture images found; {bad} missing or unreadable, "
                                  "so those surfaces are shown grey.")
            self._summary.setStyleSheet(f"color: {theme.WARN};")
            self._help.setText(f"To fix: click 'Add texture folder…' and choose the folder that holds the images "
                               f"(usually named 'Texture'), then 'Reload model'. They are copied into: {folder}")
        else:
            self._summary.setText(f"{len(mesh.materials)} materials loaded"
                                  + (f"; all {c['wanted']} texture images found." if c["wanted"] else " (colours only, no texture images)."))
            self._summary.setStyleSheet(f"color: {theme.OK};")
            self._help.setText("")

        rank = {"missing": 0, "unreadable": 0, "found": 1, "": 2}
        tris = mesh.triangles_per_material()
        order = sorted(range(len(mesh.materials)), key=lambda i: (rank[mesh.materials[i].texture_status], -tris[i]))
        for i in order:
            m = mesh.materials[i]
            r = self._table.rowCount()
            self._table.insertRow(r)
            name = QTableWidgetItem(m.name)
            self._table.setItem(r, 0, name)
            kd = m.kd or (0.8, 0.8, 0.8)
            swatch = QTableWidgetItem("   " + "  ".join(f"{v:.2f}" for v in kd))
            swatch.setBackground(QColor(*(int(round(min(max(v, 0), 1) * 255)) for v in kd)))
            lum = 0.299 * kd[0] + 0.587 * kd[1] + 0.114 * kd[2]
            swatch.setForeground(QColor("#000000" if lum > 0.5 else "#ffffff"))
            self._table.setItem(r, 1, swatch)
            self._table.setItem(r, 2, QTableWidgetItem(f"{tris[i]:,}"))
            tex = QTableWidgetItem(os.path.basename((m.texture_name or "").replace("\\", "/")) or "-")
            tex.setToolTip(m.texture_name or "")
            self._table.setItem(r, 3, tex)
            text, colour = STATUS[m.texture_status]
            st = QTableWidgetItem(text + (f"  ({m.opacity:.0%} opaque)" if m.opacity < 1 else ""))
            st.setForeground(QColor(colour))
            self._table.setItem(r, 4, st)
