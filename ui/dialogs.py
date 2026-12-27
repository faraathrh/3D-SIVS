# ================================================================================================
# FILE: ui/dialogs.py
# PURPOSE: the four input dialogs.
#  - MessageEmbedDialog: message + key, robust or fragile, optional encryption
#  - MessageExtractDialog: stego file + key (+ optional original text)
#  - ScalingDialog: stego file + key + one factor or the standard sweep
#  - TransformDialog: stego file + key + rotation/translation set or one test
# Each dialog validates live (the OK button stays disabled until the input is valid) and returns
# its choices through values().
# ================================================================================================
import os

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             # NOTE: QSpinBox is imported but not
                             # used in this file (harmless
                             # leftover).
                             QPlainTextEdit, QPushButton, QSpinBox, QWidget)


# --------------------------------------------------------------- secret message dialogs

# A key field that hides what is typed, with a 'Show' tick box next to it.
def _key_row(placeholder: str):
    """A key field that is hidden by default, with a 'Show' tick box next to it."""
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setEchoMode(QLineEdit.Password)
    show = QCheckBox("Show")
    show.toggled.connect(lambda on: edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(edit, 1)
    lay.addWidget(show)
    return edit, row


# Sender dialog: type the secret message and key, choose Robust (survives resize/rotate/move) or
# Fragile (any change destroys it) and optionally encrypt.
class MessageEmbedDialog(QDialog):
    """Sender: type the secret message and the key, and choose how it is hidden."""

    # Build the form: message box, key, encryption tick box, a counter showing bytes used /
    # capacity, and an explanation of the chosen mode.
    def __init__(self, parent, model_name: str, cap_plain: int, cap_encrypted: int, can_encrypt: bool, robust: dict):
        super().__init__(parent)
        self.setWindowTitle("Embed secret message")
        self.setMinimumWidth(520)
        self._fragile_caps = (cap_plain, cap_encrypted)
        self._robust = robust                                   # from core.robust_codec.assess()
        form = QFormLayout(self)
        info = QLabel(f"Model: {model_name}\n1 byte = 1 English letter; other scripts use 2-4 bytes per character.")
        info.setObjectName("fieldKey")
        form.addRow(info)

        from PyQt5.QtWidgets import QRadioButton
        self.mode_robust = QRadioButton("Robust: survives resizing, rotating and moving the model")
        self.mode_fragile = QRadioButton("Fragile: any change to the model destroys the message")
        self.mode_robust.setToolTip("The message is hidden in each vertex's distance from the model's centre, measured against "
                                    "the model's own size. Changes the model by well under a millimetre on a car.")
        self.mode_fragile.setToolTip("The message is hidden in the last digit of coordinates: the least visible, and it also "
                                     "shows when someone changed the model. Not killed only by saving or copying the file.")
        form.addRow("How to hide it", self.mode_robust)
        form.addRow("", self.mode_fragile)
        if robust["ok"]:
            self.mode_robust.setChecked(True)
        else:
            self.mode_fragile.setChecked(True)
            self.mode_robust.setEnabled(False)
            self.mode_robust.setToolTip("Not available for this model: " + robust["reason"] + ".")
        self.mode_note = QLabel()
        self.mode_note.setObjectName("fieldKey")
        self.mode_note.setWordWrap(True)
        form.addRow("", self.mode_note)

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Type the secret message…")
        self.text.setFixedHeight(90)
        self.text.textChanged.connect(self._check)
        form.addRow("Secret message", self.text)
        self.counter = QLabel()
        form.addRow("", self.counter)
        self.key, key_row = _key_row("Shared with the receiver")
        self.key.textChanged.connect(self._check)
        form.addRow("Key", key_row)
        self.encrypt = QCheckBox("Also encrypt the message (AES-256-GCM)")
        self.encrypt.setChecked(can_encrypt)
        self.encrypt.setEnabled(can_encrypt)
        self.encrypt.setToolTip("Double security: even someone who finds the hidden bits sees only scrambled data without the key."
                                if can_encrypt else "Needs the 'cryptography' package:  pip install cryptography")
        self.encrypt.toggled.connect(self._check)
        form.addRow("", self.encrypt)
        note = QLabel("The key decides WHERE the bits are hidden, and (if ticked) it also encrypts the text.\n"
                      "The receiver needs the same key. The original model file is not changed."
                      + ("" if can_encrypt else "\nEncryption is switched off: install the 'cryptography' package."))
        note.setObjectName("fieldKey")
        form.addRow(note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Embed and save…")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.mode_robust.toggled.connect(self._check)
        self._check()

    # True if Robust mode is selected.
    @property
    def robust(self) -> bool:
        return self.mode_robust.isChecked()

    # Capacity in bytes for the current choices (encrypted or not, robust or fragile).
    @property
    def _cap(self) -> int:
        enc = self.encrypt.isChecked()
        if self.robust:
            return self._robust["capacity_encrypted" if enc else "capacity_plain"]
        return self._fragile_caps[1 if enc else 0]

    # Live validation: update the mode explanation and the counter; enable OK only when the
    # message fits and a key is typed.
    def _check(self, *_):
        if self.robust:
            self.mode_note.setText(f"The model changes by at most about {self._robust['max_shift'] * 1000:.2g} thousandths of a unit "
                                   "(invisible). Fewer characters fit, because every bit is stored several times.")
        else:
            reason = "" if self._robust["ok"] else f"  Robust mode is not available: {self._robust['reason']}."
            self.mode_note.setText("The message is lost if the model is resized, rotated or edited. Saving and copying the file "
                                   "is fine." + reason)
        msg = self.text.toPlainText()
        size = len(msg.encode("utf-8"))
        cap = self._cap
        too_long = size > cap
        if not msg:
            hint = f"Type the secret message to continue. (This model holds up to {cap:,} bytes in this mode.)"
        elif too_long:
            hint = f"{len(msg):,} characters, {size:,} of {cap:,} bytes: TOO LONG, shorten the message."
        elif not self.key.text():
            hint = f"{len(msg):,} characters, {size:,} of {cap:,} bytes. Now enter a key."
        else:
            hint = f"{len(msg):,} characters, {size:,} of {cap:,} bytes. Ready."
        self.counter.setText(hint)
        self.counter.setStyleSheet("color: #ef4b5f;" if too_long else "color: #8b97b1;")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(msg) and not too_long and bool(self.key.text()))

    # Return (message, key, encrypt?, robust?).
    def values(self):
        """(message, key, encrypt?, robust?)"""
        return self.text.toPlainText(), self.key.text(), self.encrypt.isChecked(), self.robust


# Receiver dialog: choose the stego file, type the key, optionally paste the original message to
# score accuracy.
class MessageExtractDialog(QDialog):
    """Receiver: pick the stego file, type the key, optionally paste the original message to score it."""

    # Build the form.
    def __init__(self, parent, last_path: str | None = None, last_message: str | None = None):
        super().__init__(parent)
        self.setWindowTitle("Extract secret message")
        self.setMinimumWidth(500)
        form = QFormLayout(self)
        self.path = QLineEdit(last_path or "")
        self.path.setPlaceholderText("Stego model (.obj)")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.path, 1)
        rl.addWidget(browse)
        form.addRow("Stego model", row)
        self.key, key_row = _key_row("Key given by the sender")
        form.addRow("Key", key_row)
        self.original = QPlainTextEdit(last_message or "")
        self.original.setPlaceholderText("Optional: the original message, to measure retrieval accuracy")
        self.original.setFixedHeight(70)
        form.addRow("Original message", self.original)
        note = QLabel("Leave 'Original message' empty if you only want to read the hidden text.")
        note.setObjectName("fieldKey")
        form.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Extract")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    # File picker for the stego .obj.
    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Open stego model", self.path.text(), "Wavefront OBJ (*.obj)")
        if p:
            self.path.setText(p)

    # OK button: warn if the file does not exist or no key is typed, otherwise close the
    # dialog with OK.
    def _accept(self):
        if not os.path.isfile(self.path.text()):
            QMessageBox.warning(self, "Extract secret message", "Choose an existing .obj file.")
        elif not self.key.text():
            QMessageBox.warning(self, "Extract secret message", "Enter the key.")
        else:
            self.accept()

    # Return (path, key, original message text; empty if not given).
    def values(self):
        return self.path.text(), self.key.text(), self.original.toPlainText()



# Scaling-attack dialog: pick ANY stego model and its key, choose one factor or the standard
# sweep, and whether to save the attacked file.
class ScalingDialog(QDialog):
    """Scaling attack: pick ANY stego model, give its message key, choose one factor or the standard sweep."""

    # Build the form.
    def __init__(self, parent, default_path: str = "", last_key: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Simulate scaling attack")
        self.setMinimumWidth(540)
        form = QFormLayout(self)
        info = QLabel("The model is enlarged or shrunk, then its hidden message is extracted again, to see how much survives. "
                      "The file you choose is never changed.")
        info.setObjectName("fieldKey")
        info.setWordWrap(True)
        form.addRow(info)

        self.path = QLineEdit(default_path)
        self.path.setPlaceholderText("The stego model (.obj) that contains the hidden message")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.path, 1)
        rl.addWidget(browse)
        form.addRow("Stego model", row)

        self.key, key_row = _key_row("The message key")
        self.key.setText(last_key)
        form.addRow("Message key", key_row)

        from PyQt5.QtWidgets import QRadioButton
        self.sweep = QRadioButton("Standard sweep: 15 factors from x0.5 to x2")
        self.single = QRadioButton("One scale factor:")
        self.sweep.setChecked(True)
        form.addRow(self.sweep)
        self.factor = QDoubleSpinBox()
        self.factor.setDecimals(6)
        self.factor.setRange(0.1, 10.0)
        self.factor.setSingleStep(0.01)
        self.factor.setValue(1.10)
        self.factor.setPrefix("x ")
        srow = QWidget()
        sl = QHBoxLayout(srow)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.single)
        sl.addWidget(self.factor, 1)
        form.addRow(srow)
        self.save = QCheckBox("Save the attacked model as a file after the test")
        self.save.setToolTip("Only for 'One scale factor'. After a sweep, use 'Save attacked model…' in the results tab "
                             "and pick any factor.")
        form.addRow(self.save)

        self.hint = QLabel()
        self.hint.setObjectName("fieldKey")
        self.hint.setWordWrap(True)
        form.addRow(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Run test")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)

        for w in (self.path, self.key):
            w.textChanged.connect(self._check)
        self.single.toggled.connect(self._check)
        self._check()

    # File picker for the stego .obj.
    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the stego model", self.path.text(), "Wavefront OBJ (*.obj)")
        if p:
            self.path.setText(p)

    # Live validation and guidance text; OK is enabled only when a valid .obj and a key are
    # given.
    def _check(self, *_):
        ok_path = os.path.isfile(self.path.text()) and self.path.text().lower().endswith(".obj")
        single = self.single.isChecked()
        self.factor.setEnabled(single)
        self.save.setEnabled(single)
        if not single:
            self.save.setChecked(False)
        if not ok_path:
            hint = "Choose the stego model (.obj) that contains the hidden message, or click Browse…"
        elif not self.key.text():
            hint = "Enter the message key that was used when the message was hidden."
        else:
            hint = "Ready. Click Run test."
        self.hint.setText(hint)
        ok = self.buttons.button(QDialogButtonBox.Ok)
        ok.setEnabled(ok_path and bool(self.key.text()))
        ok.setToolTip("" if ok.isEnabled() else hint)
        if not single:
            self.save.setToolTip("Pick 'One scale factor' to save a file now, or use 'Save attacked model…' in the "
                                 "results tab after any test.")

    # Return (path, key, factor or None for the sweep, save attacked file?).
    def values(self):
        """(stego path, key, factor or None for the sweep, save the attacked file afterwards?)"""
        return (self.path.text(), self.key.text(), self.factor.value() if self.single.isChecked() else None,
                self.save.isChecked())


# Rotation or translation dialog: pick a stego model and key, then the standard set or one
# axis/value.
class TransformDialog(QDialog):
    """Rotation or translation attack: pick ANY stego model, give its message key, choose the standard set or one test."""

    # Build the form (rotation uses degrees, translation uses % of model size).
    def __init__(self, parent, kind: str, default_path: str = "", last_key: str = ""):
        super().__init__(parent)
        from PyQt5.QtWidgets import QRadioButton
        self.kind = kind                                          # "rotation" or "translation"
        rot = kind == "rotation"
        self.setWindowTitle("Simulate rotation attack" if rot else "Simulate translation attack")
        self.setMinimumWidth(560)
        form = QFormLayout(self)
        info = QLabel(("The whole model is turned about an axis" if rot else
                       "The whole model is moved along an axis by a share of its own size (its bounding-box diagonal)")
                      + ", then its hidden message is extracted again to see how much survives. "
                        "The file you choose is never changed.")
        info.setObjectName("fieldKey")
        info.setWordWrap(True)
        form.addRow(info)

        self.path = QLineEdit(default_path)
        self.path.setPlaceholderText("The stego model (.obj) that contains the hidden message")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.path, 1)
        rl.addWidget(browse)
        form.addRow("Stego model", row)

        self.key, key_row = _key_row("The message key")
        self.key.setText(last_key)
        form.addRow("Message key", key_row)

        n_std = 5 if rot else 3
        self.standard = QRadioButton(f"Standard set: X, Y and Z, {n_std} {'angles' if rot else 'shifts'} each "
                                     f"({'1, 15, 45, 90, 180 degrees' if rot else '1%, 10%, 100% of the model size'})"
                                     f" = {3 * n_std} tests")
        self.single = QRadioButton("One test:")
        self.standard.setChecked(True)
        form.addRow(self.standard)
        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        self.value = QDoubleSpinBox()
        self.value.setDecimals(3)
        if rot:
            self.value.setRange(-360.0, 360.0)
            self.value.setValue(45.0)
            self.value.setSuffix(" degrees")
        else:
            self.value.setRange(-1000.0, 1000.0)
            self.value.setValue(10.0)
            self.value.setSuffix(" % of model size")
        srow = QWidget()
        sl = QHBoxLayout(srow)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.single)
        sl.addWidget(QLabel("axis"))
        sl.addWidget(self.axis)
        sl.addWidget(self.value, 1)
        form.addRow(srow)
        self.save = QCheckBox("Save the attacked model as a file after the test")
        self.save.setToolTip("Only for 'One test'. After the standard set, use 'Save attacked model…' in the results tab "
                             "and pick any row.")
        form.addRow(self.save)

        self.hint = QLabel()
        self.hint.setObjectName("fieldKey")
        self.hint.setWordWrap(True)
        form.addRow(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Run test")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)

        for w in (self.path, self.key):
            w.textChanged.connect(self._check)
        self.single.toggled.connect(self._check)
        self._check()

    # File picker for the stego .obj.
    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the stego model", self.path.text(), "Wavefront OBJ (*.obj)")
        if p:
            self.path.setText(p)

    # Live validation and guidance text.
    def _check(self, *_):
        ok_path = os.path.isfile(self.path.text()) and self.path.text().lower().endswith(".obj")
        single = self.single.isChecked()
        self.axis.setEnabled(single)
        self.value.setEnabled(single)
        self.save.setEnabled(single)
        if not single:
            self.save.setChecked(False)
        if not ok_path:
            hint = "Choose the stego model (.obj) that contains the hidden message, or click Browse…"
        elif not self.key.text():
            hint = "Enter the message key that was used when the message was hidden."
        else:
            hint = "Ready. Click Run test."
        self.hint.setText(hint)
        ok = self.buttons.button(QDialogButtonBox.Ok)
        ok.setEnabled(ok_path and bool(self.key.text()))
        ok.setToolTip("" if ok.isEnabled() else hint)

    # Return (path, key, (axis, value) or None for the standard set, save attacked file?).
    def values(self):
        """(stego path, key, (axis, value) or None for the standard set, save the attacked file afterwards?)"""
        one = (self.axis.currentText(), self.value.value()) if self.single.isChecked() else None
        return self.path.text(), self.key.text(), one, self.save.isChecked()
