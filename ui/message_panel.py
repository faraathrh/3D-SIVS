# ================================================================================================
# FILE: ui/message_panel.py
# PURPOSE: bottom tab 'Secret message'. Left card (sender): message length, encryption, hiding
# mode and copies, capacity used, visual similarity, self-check.
# Right card (receiver): extraction result, recovered text, accuracy against the original, exact
# match.
# ================================================================================================
"""Bottom-panel tab that shows the secret-message results.

Left card  : sender side - embedding result and MODEL SIMILARITY (did the model change?)
Right card : receiver side - recovered text and RETRIEVAL ACCURACY (did the text survive?)
The two cards are kept apart on purpose: they answer different questions.
"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget)

from core.evaluation import MessageComparison, SimilarityReport
from core.stego_codec import MessageResult
from ui import theme
from ui.widgets import card


# A small label that shows one value.
def _value_label(wrap=False):
    v = QLabel("—")
    v.setObjectName("fieldVal")
    v.setWordWrap(wrap)
    v.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return v


# A read-only text box with placeholder text.
def _readonly_box(placeholder):
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setPlaceholderText(placeholder)
    box.setFixedHeight(56)
    return box


# The Secret message tab.
class MessagePanel(QWidget):
    # Build the sender and receiver cards.
    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(self._sender_card(), 5)
        lay.addWidget(self._receiver_card(), 5)

    # ---------------------------------------------------------------- sender
    # Sender card layout (what was embedded and how).
    def _sender_card(self):
        c, cl = card("Sender: embedding and model similarity")
        self._s_status = QLabel("No message embedded yet")
        self._s_status.setObjectName("fieldVal")
        cl.addWidget(self._s_status)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(3)
        self._s = {}
        rows = [("len", "Message length"), ("enc", "Encryption"), ("mode", "Hiding mode"), ("use", "Capacity used"),
                ("file", "Stego file"), ("check", "Self-check (re-read file)"), ("verdict", "Visual similarity"),
                ("max", "Max vertex shift"), ("pct", "Shift vs. model size"),
                ("mean", "Mean vertex shift"), ("mod", "Modified vertices"),
                ("topo", "Topology")]
        for i, (key, text) in enumerate(rows):
            r, col = i % 6, (i // 6) * 2
            k = QLabel(text)
            k.setObjectName("fieldKey")
            self._s[key] = _value_label()
            grid.addWidget(k, r, col)
            grid.addWidget(self._s[key], r, col + 1)
        cl.addLayout(grid)
        cl.addStretch()
        return c

    # Fill the sender card from the embedding result (chars, bytes, capacity, encryption,
    # mode, self-check) and the similarity report (visually unchanged?).
    def show_embedding(self, info: dict, sim: SimilarityReport):
        """info: chars, bytes, capacity, path, encrypted, self_check_ok, self_check_note"""
        self._set(self._s_status, "MESSAGE EMBEDDED", "ok")
        s = self._s
        s["len"].setText(f"{info['chars']:,} characters ({info['bytes']:,} bytes)")
        s["enc"].setText("AES-256-GCM" if info.get("encrypted") else "None (plain text)")
        self._color(s["enc"], "ok" if info.get("encrypted") else "warn")
        s["mode"].setText(info.get("mode_text", "Fragile"))
        self._color(s["mode"], "ok" if info.get("robust") else "warn")
        s["use"].setText(f"{info['bytes'] / max(info['capacity'], 1) * 100:.2f} % of {info['capacity']:,} bytes")
        s["file"].setText(info["path"].replace("\\", "/").split("/")[-1])
        s["file"].setToolTip(info["path"])
        s["check"].setText(info["self_check_note"])
        self._color(s["check"], "ok" if info["self_check_ok"] else "bad")
        s["max"].setText(f"{sim.max_disp:.3e}")
        s["pct"].setText(f"{sim.max_pct:.2e} %")
        s["mean"].setText(f"{sim.mean_disp:.3e}")
        s["mod"].setText(f"{sim.modified:,}")
        s["topo"].setText("Changed" if sim.topology_changed else "Unchanged")
        s["verdict"].setText(sim.verdict)
        self._color(s["verdict"], "ok" if sim.imperceptible else "warn")

    # -------------------------------------------------------------- receiver
    # Receiver card layout (what was extracted).
    def _receiver_card(self):
        c, cl = card("Receiver: extraction and retrieval accuracy")
        self._r_status = QLabel("No extraction yet")
        self._r_status.setObjectName("fieldVal")
        cl.addWidget(self._r_status)
        boxes = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        for lay, title, attr, hint in ((left, "Original message", "_orig", "Not provided"),
                                       (right, "Extracted message", "_extr", "Nothing extracted")):
            t = QLabel(title)
            t.setObjectName("fieldKey")
            box = _readonly_box(hint)
            setattr(self, attr, box)
            lay.addWidget(t)
            lay.addWidget(box)
        boxes.addLayout(left)
        boxes.addLayout(right)
        cl.addLayout(boxes)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(3)
        self._r = {}
        for i, (key, text) in enumerate([("exact", "Exact match"), ("acc", "Character accuracy"),
                                         ("chars", "Correct characters")]):
            k = QLabel(text)
            k.setObjectName("fieldKey")
            self._r[key] = _value_label()
            grid.addWidget(k, 0, i * 2)
            grid.addWidget(self._r[key], 0, i * 2 + 1)
        cl.addLayout(grid)
        self._r_detail = QLabel("")
        self._r_detail.setObjectName("fieldKey")
        self._r_detail.setWordWrap(True)
        cl.addWidget(self._r_detail)
        cl.addStretch()
        return c

    # Fill the receiver card: MESSAGE RECOVERED / NO MESSAGE FOUND / damaged, the text, and
    # accuracy / differences if the original was supplied.
    def show_extraction(self, result: MessageResult, cmp: MessageComparison | None, original: str):
        self._orig.setPlainText(original if cmp is not None else "")
        self._extr.setPlainText(result.message or "")
        for v in self._r.values():
            v.setText("—")
            v.setStyleSheet("")
        if result.status == "ok":
            self._set(self._r_status, "MESSAGE RECOVERED", "ok")
        elif result.status in ("crc_failed", "decrypt_failed"):
            self._set(self._r_status, "MESSAGE DAMAGED", "warn")
        elif result.status == "decrypt_unavailable":
            self._set(self._r_status, "CANNOT DECRYPT", "bad")
        else:
            self._set(self._r_status, "NO MESSAGE FOUND", "bad")
        detail = result.detail
        if cmp is not None:
            self._r["exact"].setText("YES" if cmp.exact_match else "NO")
            self._color(self._r["exact"], "ok" if cmp.exact_match else "bad")
            self._r["acc"].setText(f"{cmp.accuracy_pct:.1f} %")
            self._color(self._r["acc"], "ok" if cmp.exact_match else "warn")
            self._r["chars"].setText(f"{cmp.correct} of {cmp.total}")
            detail += "  Differences: " + cmp.describe_errors()
        elif original and not result.found:
            self._r["exact"].setText("NO")
            self._color(self._r["exact"], "bad")
            self._r["acc"].setText("0.0 %")
            self._color(self._r["acc"], "bad")
            self._r["chars"].setText(f"0 of {len(original)}")
        self._r_detail.setText(detail)

    # ---------------------------------------------------------------- helpers
    # Reset both cards to 'nothing yet'.
    def clear(self):
        self._set(self._s_status, "No message embedded yet", "neutral")
        self._set(self._r_status, "No extraction yet", "neutral")
        for v in list(self._s.values()) + list(self._r.values()):
            v.setText("—")
            v.setStyleSheet("")
        self._orig.clear()
        self._extr.clear()
        self._r_detail.setText("")

    # Colour a label green / red / amber / muted.
    @staticmethod
    def _color(label: QLabel, kind: str):
        label.setStyleSheet(f"color: {theme.STATE_COLORS[kind]};")

    # Set a label's text and colour together.
    def _set(self, label: QLabel, text: str, kind: str):
        label.setText(text)
        self._color(label, kind)
