# ================================================================================================
# FILE: ui/widgets.py
# PURPOSE: two tiny helpers shared by all panels, so every panel looks the same.
# ================================================================================================
"""Small helpers shared by the UI panels."""
from PyQt5.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


# Build a rounded panel (QFrame named 'card') with an optional small title. Returns the frame
# and its layout so the caller can add widgets.
def card(title: str | None = None):
    """A rounded panel with an optional small-caps title. Returns (frame, layout)."""
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 12, 14, 14)
    lay.setSpacing(8)
    if title:
        t = QLabel(title.upper())
        t.setObjectName("cardTitle")
        lay.addWidget(t)
    return frame, lay


# Qt only re-reads the stylesheet when asked; call this after changing a dynamic property (for
# example active=true on a button).
def repolish(w: QWidget):
    """Re-apply the stylesheet after a dynamic property changed."""
    w.style().unpolish(w)
    w.style().polish(w)
