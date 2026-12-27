# ================================================================================================
# FILE: ui/attack_panel.py
# PURPOSE: bottom tab 'Scaling attack': a table of results per scale factor (receiver can
# extract, hidden bits intact, characters correct, exact match, text received)
# with 'Save attacked model...', 'Export CSV' and 'Clear'.
# ================================================================================================
"""Bottom-panel tab that lists the results of the scaling attack and lets the user save an attacked model."""
# NOTE: Qt is imported here but not used in this file (harmless leftover).
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core import attack
from ui import theme

HEADERS = ["Scale", "Change", "Receiver can extract", "Hidden bits intact", "Characters correct",
           "Exact match", "Text received"]
EMPTY_NOTE = "No scaling test run yet. Click Simulate scaling attack in the left menu."


# The Scaling attack tab; emits saveClicked when the user wants the attacked file.
class AttackPanel(QWidget):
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
        self._hint = QLabel("Select a row, then 'Save attacked model…' saves the model scaled by that factor.")
        self._hint.setObjectName("fieldKey")
        row.addWidget(self._hint, 1)
        save = QPushButton("Save attacked model…")
        save.setToolTip("Save the model scaled by the selected factor (or any factor you type) as a new .obj file.")
        save.clicked.connect(lambda _=False: self.saveClicked.emit())
        export = QPushButton("Export CSV")
        export.setToolTip("Save this table as a CSV file for the report.")
        export.clicked.connect(self._export)
        clear = QPushButton("Clear")
        clear.clicked.connect(self.clear)
        for b in (save, export, clear):
            row.addWidget(b)
        lay.addLayout(row)

    # ------------------------------------------------------------------ API
    # Add one row per test, colour the cells (green good / red bad), select a visible-change
    # row (x1.1) so 'Save attacked model' is ready, and explain how to read the numbers.
    def add_results(self, results: list, model_name: str, encrypted: bool, reference: str | None = None, mode: str = ""):
        self._model = model_name
        first_new = self._table.rowCount()
        for r in results:
            self._rows.append(r)
            i = self._table.rowCount()
            self._table.insertRow(i)
            ok = r.extractable
            cells = [
                (("x " + f"{r.factor:.6f}".rstrip("0").rstrip(".")), None),
                (f"{r.change_pct:+.4g} %", None),
                ("YES" if ok else "NO", theme.OK if ok else theme.BAD),
                (f"{r.bits_intact_pct:.1f} %", theme.OK if r.bits_intact_pct >= 99.95 else theme.WARN),
                (f"{r.chars_correct_pct:.1f} %", theme.OK if r.chars_correct_pct >= 99.95 else theme.BAD),
                ("YES" if r.exact_match else "NO", theme.OK if r.exact_match else theme.BAD),
                (self._preview(r.received) if r.received else ("(nothing recovered)" if ok is False else ""), None),
            ]
            for c, (text, colour) in enumerate(cells):
                item = QTableWidgetItem(text)
                if colour:
                    item.setForeground(QColor(colour))
                self._table.setItem(i, c, item)
        if self._table.rowCount() > first_new:
            self._table.scrollToItem(self._table.item(first_new, 0), QTableWidget.PositionAtTop)
            new_rows = range(first_new, self._table.rowCount())
            scaled = (next((k for k in new_rows if abs(self._rows[k].factor - 1.1) < 1e-9), None)      # a visible change
                      or next((k for k in new_rows if self._rows[k].factor != 1.0), None))
            if scaled is not None:
                self._table.selectRow(scaled)                       # so 'Save attacked model…' is ready to use
        self._note.setText(
            f"Model: {model_name}. Reference message (factor 1, no change): "
            + (f"'{self._preview(reference, 60)}'. " if reference else "")
            + (f"Hiding mode: {mode}. " if mode else "")
            + "Hidden bits intact near 50 % means the bits were scrambled (chance level). "
            + ("The message is encrypted, so characters are all-or-nothing." if encrypted else
               "The message is plain text, so the characters that survive can be counted."))

    # Scale factor of the selected row, or None.
    def selected_factor(self):
        rows = self._table.selectionModel().selectedRows() if self._table.selectionModel() else []
        return self._rows[rows[0].row()].factor if rows and rows[0].row() < len(self._rows) else None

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

    # Ask for a file name and save the table with core/attack.export_csv.
    def _export(self):
        if not self._rows:
            QMessageBox.information(self, "Export CSV", "There are no results to export yet. Run a scaling test first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save scaling results", "scaling_results.csv", "CSV (*.csv)")
        if path:
            attack.export_csv(path, self._rows, self._model)
