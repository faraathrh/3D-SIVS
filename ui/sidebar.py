# ================================================================================================
# FILE: ui/sidebar.py
# PURPOSE: the left-hand button column (Workflow, Secret message, Attack testing, Output, Reset,
# Exit).
# Design rule: the sidebar only EMITS SIGNALS. gui.py decides what each click does (separation
# of interface and logic).
# ================================================================================================
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

from ui.widgets import repolish


# Left navigation panel. Each button has a matching signal (uploadClicked, embedClicked ...).
class Sidebar(QFrame):
    """Workflow buttons. It only emits signals; the window decides what they do."""
    uploadClicked = pyqtSignal()
    embedClicked = pyqtSignal()
    verifyClicked = pyqtSignal()
    messageEmbedClicked = pyqtSignal()
    messageExtractClicked = pyqtSignal()
    scalingClicked = pyqtSignal()
    rotationClicked = pyqtSignal()
    translationClicked = pyqtSignal()
    exportClicked = pyqtSignal()
    resetClicked = pyqtSignal()
    exitClicked = pyqtSignal()

    # Build the buttons. The nested helpers section() and nav() add a heading or a button
    # with a tooltip and connect its click to its signal.
    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(210)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 12, 10, 12)
        lay.setSpacing(4)
        self._nav: dict[str, QPushButton] = {}

        def section(text):
            s = QLabel(text)
            s.setObjectName("sectionLabel")
            lay.addWidget(s)

        def nav(key, text, signal, tip):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setObjectName("nav")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False: signal.emit())
            lay.addWidget(b)
            self._nav[key] = b

        section("WORKFLOW")
        nav("upload", "1   Upload model", self.uploadClicked,
            "Open the .obj model you want to sign, hide a message in, or verify.")
        nav("embed", "2   Embed signature", self.embedClicked,
            "Sign the model: hides an integrity signature (made with your key) inside it and saves a new file.")
        nav("verify", "3   Verify integrity", self.verifyClicked,
            "Check whether a signed model is unchanged. Works on a model you just signed, or on a signed file you uploaded.")
        section("SECRET MESSAGE")
        nav("msg_embed", "Embed message", self.messageEmbedClicked,
            "Hide a short text in the model using a key, and save it as a new file.")
        nav("msg_extract", "Extract message", self.messageExtractClicked,
            "Open a model that contains a hidden text and read it with the key. No upload needed.")
        section("ATTACK TESTING")
        nav("scaling", "Simulate scaling", self.scalingClicked,
            "Enlarge or shrink the model with the hidden message, then see how much of the message survives.")
        nav("rotation", "Simulate rotation", self.rotationClicked,
            "Rotate the model with the hidden message about X, Y or Z, then see how much of the message survives.")
        nav("translation", "Simulate translation", self.translationClicked,
            "Move the model with the hidden message along X, Y or Z, then see how much of the message survives.")
        section("OUTPUT")
        nav("export", "Export report", self.exportClicked,
            "Save the last verification result as a text report.")

        lay.addStretch()
        self._reset = QPushButton("Reset session")
        self._reset.setObjectName("danger")
        self._reset.clicked.connect(self.resetClicked)
        lay.addWidget(self._reset)
        quit_btn = QPushButton("Exit")
        quit_btn.clicked.connect(self.exitClicked)
        lay.addWidget(quit_btn)

    # While a background task runs, disable the buttons. When nothing is running they stay
    # enabled: missing steps are explained by a message instead of a greyed-out button.
    def set_busy(self, busy: bool):
        """Buttons are only switched off while a task is running. Missing prerequisites are
        explained by the window when the user clicks, not hidden behind a greyed-out button."""
        for b in self._nav.values():
            b.setEnabled(not busy)
        self._reset.setEnabled(not busy)

    # Highlight the button of the step in progress (sets the 'active' property, then
    # repolish() applies the style).
    def set_active(self, key: str | None):
        for k, b in self._nav.items():
            b.setProperty("active", k == key)
            repolish(b)
