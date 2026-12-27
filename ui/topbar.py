# ================================================================================================
# FILE: ui/topbar.py
# PURPOSE: the strip at the top: product name on the left, current model name and state chip on
# the right.
# ================================================================================================
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel


# Top strip widget. Only displays text; it makes no decisions.
class TopBar(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("topbar")
        self.setFixedHeight(54)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 16, 0)
        brand = QLabel("3D-SIVS")
        brand.setObjectName("brand")
        sub = QLabel("3D Steganography Integrity Verification System")
        sub.setObjectName("brandSub")
        lay.addWidget(brand)
        lay.addSpacing(10)
        lay.addWidget(sub)
        lay.addStretch()
        self._model = QLabel("No model")
        self._model.setObjectName("chip")
        self._state = QLabel("READY")
        self._state.setObjectName("chip")
        lay.addWidget(self._model)
        lay.addSpacing(6)
        lay.addWidget(self._state)

    # Show the loaded file name.
    def set_model(self, text: str):
        self._model.setText(text)

    # Show the state chip (READY, WORKING..., LOADED, EMBEDDED, AUTHENTIC...).
    def set_state(self, text: str):
        self._state.setText(text)
