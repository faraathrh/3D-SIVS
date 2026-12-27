# ================================================================================================
# FILE: ui/history_panel.py
# PURPOSE: bottom tabs 'Integrity history' and 'Activity log'. The history table (file, date,
# AUTHENTIC/TAMPERED, signature) is SAVED TO DISK in logs/history.json
# so it survives closing the program. The Activity log shows timestamped, coloured messages of
# everything the system did.
# ================================================================================================
import json
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QFrame, QHeaderView, QMessageBox, QPushButton, QTableWidget,
                             QTableWidgetItem, QTabWidget, QTextEdit, QVBoxLayout, QWidget)

from ui import theme

ROOT = Path(__file__).resolve().parent.parent
# Where the verification history is stored (logs/history.json next to the program).
HISTORY_FILE = ROOT / "logs" / "history.json"


# Container with the history table and the activity console (other tabs are added by the window
# through add_tab).
class HistoryPanel(QFrame):
    """Bottom panel: verification history table (saved to disk) + activity log."""

    # Build the tab widget with two tabs: Integrity history and Activity log (the window
    # calls load() afterwards to read the saved history).
    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 10)
        self._tabs = tabs = QTabWidget()
        tabs.addTab(self._history_tab(), "Integrity history")
        self._console = QTextEdit()
        self._console.setReadOnly(True)
        tabs.addTab(self._console, "Activity log")
        lay.addWidget(tabs)

    # Add another tab (Materials, Secret message, attack tabs...) to this panel.
    def add_tab(self, widget, title: str):
        self._tabs.insertTab(0, widget, title)

    # Bring a tab to the front.
    def show_tab(self, widget):
        self._tabs.setCurrentWidget(widget)

    # Create the history table and the 'Clear history' button.
    def _history_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["File", "Date", "Result", "Signature"])
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self._table)
        clear = QPushButton("Clear history")
        clear.clicked.connect(self.clear)
        lay.addWidget(clear, 0, Qt.AlignRight)
        return page

    # ------------------------------------------------------------------- log
    # Append a time-stamped, coloured line to the Activity log.
    def log(self, msg: str, level: str = "neutral"):
        color = theme.STATE_COLORS.get(level, theme.MUTED)
        ts = datetime.now().strftime("%H:%M:%S")
        self._console.append(f'<span style="color:{theme.MUTED}">[{ts}]</span> '
                             f'<span style="color:{color}">{msg}</span>')

    # --------------------------------------------------------------- history
    # Add one row to the history (green AUTHENTIC / red TAMPERED, shortened signature with
    # the full one in the tooltip) and save the table if asked.
    def add_entry(self, file, status, signature, date, persist=True):
        r = self._table.rowCount()
        self._table.insertRow(r)
        self._table.setItem(r, 0, QTableWidgetItem(file))
        self._table.setItem(r, 1, QTableWidgetItem(date))
        st = QTableWidgetItem(status)
        st.setForeground(QColor(theme.OK if status == "AUTHENTIC" else theme.BAD))
        self._table.setItem(r, 2, st)
        sig = QTableWidgetItem((signature or "")[:28] + "…")
        sig.setToolTip(signature or "")
        self._table.setItem(r, 3, sig)
        self._table.scrollToBottom()
        if persist:
            self._save()

    # Write every row to logs/history.json (CREATE / persistence).
    def _save(self):
        rows = [dict(file=self._table.item(r, 0).text(), date=self._table.item(r, 1).text(),
                     status=self._table.item(r, 2).text(),
                     signature=self._table.item(r, 3).toolTip())
                for r in range(self._table.rowCount())]
        try:
            HISTORY_FILE.parent.mkdir(exist_ok=True)
            HISTORY_FILE.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        except OSError:
            pass

    # Read logs/history.json at start (READ). Missing or damaged files are ignored.
    def load(self):
        try:
            for e in json.loads(HISTORY_FILE.read_text(encoding="utf-8")):
                self.add_entry(e["file"], e["status"], e["signature"], e["date"], persist=False)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    # After confirmation ('Delete all verification history?') remove every row and save the
    # empty list. This is the Clear-history part of DELETE.
    def clear(self):
        if self._table.rowCount() and QMessageBox.question(
                self, "Clear history", "Delete all verification history?") == QMessageBox.Yes:
            self._table.setRowCount(0)
            self._save()
