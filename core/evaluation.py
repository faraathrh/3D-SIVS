# ================================================================================================
# FILE: core/evaluation.py
# PURPOSE: the two evaluation measures, kept separate on purpose.
#  1) compare_messages(): did the receiver get the SAME TEXT back? (retrieval accuracy)
#  2) similarity_report(): did embedding change how the MODEL looks? (model similarity)
# ================================================================================================
"""The two evaluations, kept separate on purpose:

  compare_messages()    Did the receiver recover the SAME TEXT?        (retrieval accuracy)
  similarity_report()   Did embedding change how the MODEL looks?      (model similarity)

Neither result implies the other.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from core.config import IMPERCEPTIBLE_MAX_PCT
from core.mesh_loader import MeshData, MeshDiff


# ------------------------------------------------------------------ message retrieval
# Result of comparing the original message with the extracted one: exact match, accuracy %, and
# lists of wrong / missing / extra characters.
@dataclass
class MessageComparison:
    original: str
    extracted: str
    exact_match: bool
    accuracy_pct: float
    correct: int
    total: int                                  # characters in the original message
    wrong: list = field(default_factory=list)   # (position, expected, got)
    missing: list = field(default_factory=list) # (position, expected) - extracted text too short
    extra: str = ""                             # characters beyond the original's length

    # Short human-readable list of the differences (first 8) for the Secret message panel.
    def describe_errors(self, limit: int = 8) -> str:
        if self.exact_match:
            return "No differences."
        parts = [f"pos {p + 1}: expected {e!r}, got {g!r}" for p, e, g in self.wrong[:limit]]
        parts += [f"pos {p + 1}: expected {e!r}, missing" for p, e in self.missing[:limit]]
        if self.extra:
            parts.append(f"{len(self.extra)} extra character(s) at the end: {self.extra[:20]!r}")
        more = len(self.wrong) + len(self.missing) - limit
        return "; ".join(parts) + (f"; ... and {more} more" if more > 0 else "")


# Compare character by character, aligned by position. Accuracy = correct characters / length of
# the ORIGINAL.
# Missing characters count as errors; extra characters keep exact_match False but do not change
# the percentage.
def compare_messages(original: str, extracted: str | None) -> MessageComparison:
    """Character-by-character comparison, aligned by position.

    accuracy = correct characters / characters in the ORIGINAL x 100
      * a missing character (extracted text too short) counts as an error
      * extra characters (extracted text too long) do not change the percentage, but they
        make exact_match False, so they are never hidden
      * an empty original gives 100 % only if the extracted text is empty too
    """
    extracted = extracted or ""
    total = len(original)
    wrong, missing = [], []
    correct = 0
    for i, ch in enumerate(original):
        if i >= len(extracted):
            missing.append((i, ch))
        elif extracted[i] == ch:
            correct += 1
        else:
            wrong.append((i, ch, extracted[i]))
    extra = extracted[total:]
    if total == 0:
        accuracy = 100.0 if extracted == "" else 0.0
    else:
        accuracy = correct / total * 100.0
    return MessageComparison(original, extracted, original == extracted, accuracy, correct,
                             total, wrong, missing, extra)


# ---------------------------------------------------------------------- similarity
# How much the model changed: largest and average vertex shift, how many vertices moved, whether
# the structure changed,
# and whether the change is small enough to be invisible.
@dataclass
class SimilarityReport:
    max_disp: float
    mean_disp: float
    modified: int
    topology_changed: bool
    max_pct: float              # max displacement as % of the bounding-box diagonal
    mean_pct: float
    imperceptible: bool

    # Words shown to the user: 'Model structure changed', 'Visually unchanged' or 'Visible
    # change possible'.
    @property
    def verdict(self) -> str:
        if self.topology_changed:
            return "Model structure changed"
        return "Visually unchanged" if self.imperceptible else "Visible change possible"


# Reuse the numbers already calculated by compute_diff() and express them as % of the model's
# diagonal.
def similarity_report(base: MeshData, diff: MeshDiff) -> SimilarityReport:
    """Re-uses the metrics already computed by core.mesh_loader.compute_diff()."""
    diag = base.diagonal or 1.0
    max_pct = diff.max_disp / diag * 100.0
    return SimilarityReport(
        max_disp=diff.max_disp, mean_disp=diff.mean_disp, modified=diff.modified,
        topology_changed=diff.topology_changed, max_pct=max_pct,
        mean_pct=diff.mean_disp / diag * 100.0,
        imperceptible=(max_pct <= IMPERCEPTIBLE_MAX_PCT and not diff.topology_changed))
