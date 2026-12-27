"""Click audit: hit-tests every interactive control after a scaling test.   Usage:  python tests/gui_audit.py 1200 720

A control is flagged if it is disabled, covered by another widget, outside the window, tiny, or has clipped text.
Controls that are disabled ON PURPOSE (for example 'Run test' before a key is typed) are listed too: check the reason.
"""
import os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); os.chdir(ROOT)
from PyQt5.QtCore import Qt, QPoint
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import (QApplication, QPushButton, QRadioButton, QCheckBox, QComboBox, QDialog, QFileDialog, QMessageBox,
                             QSpinBox, QDoubleSpinBox, QLineEdit, QAbstractButton)
app = QApplication([])
from ui import theme; app.setStyleSheet(theme.STYLESHEET)
import gui, ui.dialogs as D
from tests.synthetic import make_sphere_obj
W, H = int(sys.argv[1]), int(sys.argv[2])
tmp = tempfile.mkdtemp(); src = tmp + "/m.obj"; make_sphere_obj(src, 60, 80, colour="material")
w = gui.MainWindow(); w.resize(W, H); w.show(); app.processEvents()
def wait():
    while w._busy: app.processEvents()
    for _ in range(4): app.processEvents()
w._explain = lambda *a, **k: None
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (src, "")); w.upload(); wait()
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (tmp + "/s.obj", ""))
D.MessageEmbedDialog.exec_ = lambda self: (self.text.setPlainText("hello"), self.key.setText("k"), QDialog.Accepted)[2]; gui.MessageEmbedDialog = D.MessageEmbedDialog
w.embed_message(); wait()
D.ScalingDialog.exec_ = lambda self: (self.key.setText("k"), QDialog.Accepted)[1]; gui.ScalingDialog = D.ScalingDialog
w.scaling_attack(); wait(); w.history.show_tab(w.attack_panel); app.processEvents(); app.processEvents()
problems = []
def audit(root, label):
    for kind in (QAbstractButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit):
        for c in root.findChildren(kind):
            if not c.isVisibleTo(root.window()) and not c.isVisible(): continue
            name = (getattr(c, "text", lambda: "")() or c.toolTip() or c.objectName() or c.__class__.__name__)[:34]
            win = c.window(); centre = c.mapTo(win, QPoint(c.width() // 2, c.height() // 2))
            hit = win.childAt(centre)
            covered = hit is not None and hit is not c and not c.isAncestorOf(hit)
            outside = not win.rect().contains(c.mapTo(win, QPoint(0, 0))) or not win.rect().contains(c.mapTo(win, QPoint(c.width() - 1, c.height() - 1)))
            tiny = c.width() < 24 or c.height() < 14
            flag = []
            if not c.isEnabled(): flag.append("DISABLED")
            if covered: flag.append(f"COVERED by {hit.__class__.__name__}:{(getattr(hit,'text',lambda:'')() or '')[:14]}")
            if outside: flag.append("OUTSIDE WINDOW")
            if tiny: flag.append(f"TINY {c.width()}x{c.height()}")
            if isinstance(c, QAbstractButton) and c.fontMetrics().horizontalAdvance(c.text()) + 8 > c.width() and c.text() and not isinstance(c, (QCheckBox, QRadioButton)): flag.append("TEXT CLIPPED")
            if flag: problems.append((label, kind.__name__, name, "; ".join(flag)))
audit(w, f"main {W}x{H}")
for cls, args, label in ((D.ScalingDialog, (w, "stego.obj", ""), "ScalingDialog"), (D.MessageEmbedDialog, (w, "m.obj", 850, 806, True, dict(ok=True, reason="", capacity_plain=98, capacity_encrypted=54, max_shift=0.0004, mean_radius=2.5, candidates=4709)), "EmbedDialog")):
    d = cls(*args); d.show(); app.processEvents(); audit(d, label); d.close()
seen = set()
for p in problems:
    if p not in seen: seen.add(p); print(" | ".join(p))
print("TOTAL flagged:", len(seen))
pass
