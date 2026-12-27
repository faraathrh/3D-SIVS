# ================================================================================================
# FILE: ui/transform_panel.py
# PURPOSE: bottom tab 'Rotation and translation': same layout as the scaling tab for the
# rotation (15 tests) and translation (9 tests) attacks.
# ================================================================================================
"""Bottom-panel tab that lists the results of the rotation and translation attacks."""
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import attack
from ui import theme

HEADERS = ["Attack", "Receiver can extract", "Hidden bits intact", "Characters correct", "Exact match", "Text received"]
EMPTY_NOTE = "No rotation or translation test run yet. Click Simulate rotation attack or Simulate translation attack in the left menu."


# The Rotation and translation tab; emits saveClicked.
class TransformPanel(QWidget):
    saveClicked = pyqtSignal()

    # Build the note line, the table and the buttons.
    def __init__(self):
        super().__init__()
        self._rows: list = []
        self._model = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        self._note = QLabel(EMPTY_NOTE)
        self._note.setObjectName("fieldKey")
        self._note.setWordWrap(True)
        lay.addWidget(self._note)
        self._table = QTableWidget(0, len(HEADERS))
        self._table.setHorizontalHeaderLabels(HEADERS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setSelectionMode(QTableWidget.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        h = self._table.horizontalHeader()
        for c in range(len(HEADERS) - 1):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(len(HEADERS) - 1, QHeaderView.Stretch)
        lay.addWidget(self._table, 1)

        row = QHBoxLayout()
        hint = QLabel("Select a row, then 'Save attacked model…' saves the model with that rotation or shift.")
        hint.setObjectName("fieldKey")
        row.addWidget(hint, 1)
        save = QPushButton("Save attacked model…")
        save.setToolTip("Save the model with the selected rotation or shift as a new .obj file.")
        save.clicked.connect(lambda _=False: self.saveClicked.emit())
        export = QPushButton("Export CSV")
        export.setToolTip("Save this table as a CSV file for the report.")
        export.clicked.connect(self._export)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.clear)
        for b in (save, export, clear):
            row.addWidget(b)
        lay.addLayout(row)

    # Add one row per attack with the same measures and colours as the scaling tab.
    def add_results(self, results: list, model_name: str, encrypted: bool, reference: str | None = None, mode: str = ""):
        self._model = model_name
        first_new = self._table.rowCount()
        for r in results:
            self._rows.append(r)
            i = self._table.rowCount()
            self._table.insertRow(i)
            ok = r.extractable
            cells = [
                (r.label, None),
                ("YES" if ok else "NO", theme.OK if ok else theme.BAD),
                (f"{r.bits_intact_pct:.1f} %", theme.OK if r.bits_intact_pct >= 99.95 else theme.WARN),
                (f"{r.chars_correct_pct:.1f} %", theme.OK if r.chars_correct_pct >= 99.95 else theme.BAD),
                ("YES" if r.exact_match else "NO", theme.OK if r.exact_match else theme.BAD),
                (self._preview(r.received) if r.received else ("(nothing recovered)" if not ok else ""), None),
            ]
            for c, (text, colour) in enumerate(cells):
                item = QTableWidgetItem(text)
                if colour:
                    item.setForeground(QColor(colour))
                self._table.setItem(i, c, item)
        if self._table.rowCount() > first_new:
            self._table.scrollToItem(self._table.item(first_new, 0), QTableWidget.PositionAtTop)
            pick = next((k for k in range(first_new, self._table.rowCount()) if self._rows[k].kind != "none"), None)
            if pick is not None:
                self._table.selectRow(pick)
        self._note.setText(
            f"Model: {model_name}. Reference message (no change): "
            + (f"'{self._preview(reference, 60)}'. " if reference else "")
            + (f"Hiding mode: {mode}. " if mode else "")
            + "Hidden bits intact near 50 % means the bits were scrambled (chance level). "
            + ("The message is encrypted, so characters are all-or-nothing." if encrypted else
               "The message is plain text, so the characters that survive can be counted."))

    # (kind, axis, value) of the selected attack row, or None (the 'no change' baseline row
    # is not an attack).
    def selected(self):
        """(kind, axis, value) of the selected attack row, or None (the baseline row is not an attack)."""
        rows = self._table.selectionModel().selectedRows() if self._table.selectionModel() else []
        if not rows or rows[0].row() >= len(self._rows):
            return None
        r = self._rows[rows[0].row()]
        return None if r.kind == "none" else (r.kind, r.axis, r.value)

    # Shorten long text for display.
    @staticmethod
    def _preview(text: str, n: int = 40) -> str:
        safe = "".join(ch if ch.isprintable() else "·" for ch in text)
        return safe if len(safe) <= n else safe[:n] + "…"

    # Remove all rows.
    def clear(self):
        self._rows.clear()
        self._table.setRowCount(0)
        self._note.setText(EMPTY_NOTE)

    # Ask for a file name and save the table with core/attack.export_transform_csv.
    def _export(self):
        if not self._rows:
            QMessageBox.information(self, "Export CSV", "There are no results to export yet. Run a rotation or translation test first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save results", "rotation_translation_results.csv", "CSV (*.csv)")
        if path:
            attack.export_transform_csv(path, self._rows, self._model)
