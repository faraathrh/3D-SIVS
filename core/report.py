# ================================================================================================
# FILE: core/report.py
# PURPOSE: turn one verification result into the plain-text report saved by 'Export report'.
# ================================================================================================
"""Plain-text verification report."""
from datetime import datetime


# Assemble the report lines: timestamp, file, AUTHENTIC/TAMPERED, both signatures, the method
# used and
# (if a comparison with the original exists) how many vertices moved and by how much.
def build_report(result: dict, diff=None) -> str:
    lines = [
        "3D-SIVS INTEGRITY VERIFICATION REPORT", "=" * 40,
        f"Generated : {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"File      : {result['file']}",
        f"Result    : {'AUTHENTIC' if result['authentic'] else 'TAMPERED'}",
        f"Detail    : {result['message']}",
        f"Expected signature  (recomputed from the model + key) : {result['expected']}",
        f"Embedded signature  (read from the model)             : {result['extracted']!r}",
        "Method    : SHA-256 over all vertices and faces; the last digit of each coordinate (hidden data) is excluded",
    ]
    if diff is not None:
        lines += ["", "Geometry vs. original (this session)",
                  f"  Modified vertices : {diff.modified:,}",
                  f"  Max displacement  : {diff.max_disp:.4e}",
                  f"  Mean displacement : {diff.mean_disp:.4e}",
                  f"  Faces changed     : {'yes' if diff.topology_changed else 'no'}"]
    return "\n".join(lines) + "\n"
