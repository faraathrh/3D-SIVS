# ================================================================================================
# FILE: ui/guide_bar.py
# PURPOSE: the blue 'NEXT STEP' bar. It always tells the user what to click next (good UI
# guidance).
# ================================================================================================
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel


# One-line banner under the top bar.
class GuideBar(QFrame):
    """One line under the title bar that always says what the user can do next."""

    def __init__(self):
        super().__init__()
        self.setObjectName("guide")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(12)
        tag = QLabel("NEXT STEP")
        tag.setObjectName("guideTag")
        self._text = QLabel("")
        self._text.setObjectName("guideText")
        self._text.setWordWrap(True)
        lay.addWidget(tag)
        lay.addWidget(self._text, 1)

    # Replace the guidance sentence (text comes from MainWindow._guide_text).
    def set_text(self, text: str):
        self._text.setText(text)
