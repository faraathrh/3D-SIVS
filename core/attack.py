# ================================================================================================
# FILE: core/attack.py
# PURPOSE: the ATTACK TESTS. Scale, rotate or move a stego model, then measure how much of the
# hidden message survives.
# For every test it reports three numbers: 'receiver can extract' (exact message recovered),
# 'hidden bits intact' (share of bits still correct)
# and 'characters correct' (character accuracy). An encrypted message is all-or-nothing, so it
# is 100 % or 0 %.
# Tests are run on the vertex arrays rounded to 6 decimals, exactly as a saved .obj file would
# be, so results match a real file round trip.
# ================================================================================================
"""Scaling attack: enlarge or shrink the stego model, then see how much of the message survives.

Why scaling is a real test for this method
  The message lives in the LAST DIGIT (1e-6) of the vertex coordinates. Scaling multiplies every
  coordinate, which changes those last digits, so the hidden bits are damaged. The test measures
  how much is damaged, for each scale factor.

For every factor the report gives three separate numbers:
  * receiver can extract : the normal extraction recovers the EXACT message
  * hidden bits intact   : share of the hidden bits that still have their original value
  * characters correct   : character-level accuracy, aligned by position
                           (an ENCRYPTED message is all-or-nothing: damaged data cannot be decrypted,
                           so it is 100 % when extractable and 0 % otherwise)
"""
from __future__ import annotations

import csv
from dataclasses import dataclass

import numpy as np

from core import robust_codec, stego_codec
# NOTE: PRECISION is imported here but not used in this file (harmless leftover).
from core.config import PRECISION
from core.evaluation import compare_messages

# The 15 standard scale factors: tiny (x1.000001) to large (x2) and shrinking (x0.99 to x0.5).
STANDARD_FACTORS = [1.0, 1.000001, 1.00001, 1.0001, 1.001, 1.01, 1.05, 1.1, 1.3, 1.5, 2.0,
                    0.99, 0.9, 0.7, 0.5]


# Result of one scaling test (factor, extractable, bits %, characters %, exact match, status,
# text received).
@dataclass
class ScaleResult:
    factor: float
    extractable: bool           # exact message recovered by the normal extraction
    bits_intact_pct: float
    chars_correct_pct: float
    exact_match: bool
    status: str                 # extraction status: ok / no_message / crc_failed / ...
    received: str               # the text the receiver ends up with (best effort for plain messages)

    # Scale factor expressed as a percentage change (x1.1 = +10 %).
    @property
    def change_pct(self) -> float:
        return (self.factor - 1.0) * 100.0


# Scale all coordinates with the same text rounding that writing a 6-decimal .obj uses (NumPy's
# own rounding differs on exact ties).
def scale_flat(flat: np.ndarray, factor: float) -> np.ndarray:
    """Scale coordinates exactly as saving the model to an .obj file (6 decimals) and re-opening
    it would. It uses the same arithmetic and the same text rounding as write_scaled_obj(), so the
    result is identical to a real file round trip (NumPy's own rounding differs on exact ties)."""
    return np.array([float(f"{float(v) * factor:.6f}") for v in np.asarray(flat).ravel()],
                    dtype=np.float64).reshape(np.shape(flat))


# Read the message from the UNTOUCHED stego model: the baseline every attack is compared with.
# Works in fragile or robust mode; explains clearly if no message can be read.
def read_reference(stego_vertices: np.ndarray, key: str, used_idx=None):
    """The message hidden in an UNTOUCHED stego model (the baseline the attack is measured against).

    Works on any stego file, not only one made in the current session, in fragile or robust mode
    (robust mode needs `used_idx`, the vertices that faces use). Raises ValueError with a plain
    reason if no intact message can be read.
    """
    V = np.asarray(stego_vertices, dtype=np.float64).reshape(-1, 3)
    ref = stego_codec.extract_from(V.reshape(-1), key)
    if ref.status != "ok" and used_idx is not None:
        rob = robust_codec.extract(V, used_idx, key)
        if rob.status == "ok":
            return rob
    if ref.status != "ok":
        raise ValueError("No intact hidden message could be read from this model with this key, so there is "
                         "nothing to measure. Check that it is the stego file and that the key is the one used "
                         "when the message was hidden.\n\n(" + ref.detail + ")")
    return ref


# Scale by each factor, then re-extract and measure. The standard sweep has 15 factors from x0.5
# to x2.
def evaluate_scaling(stego_vertices: np.ndarray, key: str, original_message: str | None = None,
                     factors=None, used_idx=None) -> list:
    """Scale the stego model by each factor and measure what is left of the message.

    original_message=None uses the message found in the untouched model as the reference.
    used_idx (vertices used by faces) is needed for models hidden in robust mode.
    """
    factors = list(STANDARD_FACTORS if factors is None else factors)
    flat0 = np.asarray(stego_vertices, dtype=np.float64).reshape(-1)

    ref = read_reference(flat0, key, used_idx)
    if original_message is None:
        original_message = ref.message
    elif ref.message != original_message:
        raise ValueError("The stego model does not contain this message with this key, "
                         "so there is nothing to measure.")
    if ref.mode == "robust":
        return _evaluate_robust(flat0.reshape(-1, 3), key, original_message, ref, factors, used_idx)
    payload_bytes = stego_codec.HEADER_BYTES + ref.length_bytes + stego_codec.CRC_BYTES
    idx = stego_codec.payload_indices(flat0.size, key, payload_bytes)
    bits0 = stego_codec.read_bits(flat0, idx)
    body = slice(stego_codec.HEADER_BYTES, stego_codec.HEADER_BYTES + ref.length_bytes)

    results = []
    for f in factors:
        flat = flat0.copy()
        flat[idx] = scale_flat(flat0[idx], f)       # extraction only ever reads the hidden-bit positions
        bits = stego_codec.read_bits(flat, idx)
        bits_pct = float((bits == bits0).mean() * 100.0)
        got = stego_codec.extract_from(flat, key)
        extractable = got.status == "ok" and got.message == original_message
        if ref.encrypted:
            chars = 100.0 if extractable else 0.0
            received = got.message if extractable else ""
        else:
            raw = np.packbits(bits).tobytes()[body]                 # read at the known positions
            received = raw.decode("utf-8", errors="replace")
            chars = compare_messages(original_message, received).accuracy_pct
        results.append(ScaleResult(f, extractable, bits_pct, chars, extractable, got.status, received))
    return results


# Same measurements for robust mode: every vertex is scaled and the ratios should survive.
def _evaluate_robust(V0: np.ndarray, key: str, original: str, ref, factors, used) -> list:
    """Same measurements for a robust-mode model. Every vertex is scaled (the model's own centre and size
    are part of how the message is read), rounded to 6 decimals like a saved .obj file."""
    base = robust_codec.slot_decisions(V0, used, key, ref.length_bytes, ref.copies)
    results = []
    for f in factors:
        V = np.round(V0 * f, 6)
        dec = robust_codec.slot_decisions(V, used, key, ref.length_bytes, ref.copies)
        bits_pct = float((dec == base).mean() * 100.0)
        got = robust_codec.extract(V, used, key)
        extractable = got.status == "ok" and got.message == original
        if ref.encrypted:
            chars = 100.0 if extractable else 0.0
            received = got.message if extractable else ""
        else:
            raw = robust_codec.decode_body(V, used, key, ref.length_bytes, ref.copies)
            received = raw.decode("utf-8", errors="replace")
            chars = compare_messages(original, received).accuracy_pct
        results.append(ScaleResult(f, extractable, bits_pct, chars, extractable, got.status, received))
    return results


# Write a scaled copy of an .obj (only 'v' lines change).
def write_scaled_obj(src: str, dst: str, factor: float) -> int:
    """Save a scaled copy of an .obj file (only the 'v' lines change). Returns vertices scaled."""
    n = 0
    with open(src, "r", newline="") as fh:
        lines = fh.readlines()
    for i, line in enumerate(lines):
        if line.startswith("v "):
            body = line.rstrip("\r\n")
            p = body.split()
            x, y, z = (float(p[k]) * factor for k in (1, 2, 3))
            lines[i] = " ".join(["v", f"{x:.6f}", f"{y:.6f}", f"{z:.6f}"] + p[4:]) + line[len(body):]
            n += 1
    with open(dst, "w", newline="") as fh:
        fh.writelines(lines)
    return n


# Save the attacked copy as a NEW .obj together with its .mtl and textures.
def save_scaled_model(src: str, dst: str, factor: float) -> list:
    """Save the attacked (scaled) copy of a model as a NEW .obj file, with its .mtl and texture images.

    The source file is never changed or overwritten. Returns the names of the colour files copied along.
    """
    import os
    from core.materials import copy_material_files
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("The attacked copy would overwrite the original file. Choose a new name.")
    if not 0.01 <= factor <= 100:
        raise ValueError("The scale factor must be between 0.01 and 100.")
    write_scaled_obj(src, dst, factor)
    return copy_material_files(src, dst)


# Write the scaling results to a CSV file (opened in Excel).
def export_csv(path: str, rows: list, model_name: str = "") -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["model", "scale_factor", "change_pct", "receiver_can_extract", "hidden_bits_intact_pct",
                    "characters_correct_pct", "exact_match", "extraction_status", "text_received"])
        for r in rows:
            w.writerow([model_name, f"{r.factor:.6f}", f"{r.change_pct:+.4f}", r.extractable,
                        f"{r.bits_intact_pct:.1f}", f"{r.chars_correct_pct:.1f}", r.exact_match,
                        r.status, r.received])


# =====================================================================================================
# Rotation and translation attacks
# =====================================================================================================
# Rotation turns the whole model about one axis; translation moves it along one axis by a share of its
# own size (the bounding-box diagonal). Both change every coordinate, so a message hidden in the last
# digit (fragile mode) is lost, while robust mode reads the ratio of each vertex's distance from the
# model's centre to its mean radius, which neither attack changes.
AXES = ("X", "Y", "Z")
STANDARD_ROTATIONS = [1, 15, 45, 90, 180]        # degrees
STANDARD_SHIFTS = [1, 10, 100]                   # percent of the model's diagonal


# Result of one rotation or translation test.
@dataclass
class TransformResult:
    kind: str                   # "none" (baseline), "rotation" or "translation"
    axis: str
    value: float                # degrees for rotation, percent of the diagonal for translation
    extractable: bool
    bits_intact_pct: float
    chars_correct_pct: float
    exact_match: bool
    status: str
    received: str

    # Readable name such as 'Rotate about X, 45 degrees'.
    @property
    def label(self) -> str:
        if self.kind == "rotation":
            return f"Rotate about {self.axis}, {self.value:g}°"
        if self.kind == "translation":
            return f"Move along {self.axis}, {self.value:g}% of size"
        return "No change (baseline)"


# The agreed test set: rotation about X, Y, Z at 1, 15, 45, 90 and 180 degrees (15 tests);
# translation along X, Y, Z by 1 %, 10 % and 100 % of the model size (9 tests).
def standard_transforms(kind: str, axes=AXES) -> list:
    """The agreed test set as (kind, axis, value) tuples: rotation 5 angles per axis, translation 3 shifts per axis."""
    values = STANDARD_ROTATIONS if kind == "rotation" else STANDARD_SHIFTS
    return [(kind, a, float(v)) for a in axes for v in values]


# Size of the model (bounding-box diagonal), so translation is a percentage of it.
def model_diagonal(V: np.ndarray) -> float:
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    return float(np.linalg.norm(V.max(axis=0) - V.min(axis=0)))


# Round to 6 decimals the way writing the number into an .obj does.
def _round6(arr: np.ndarray) -> np.ndarray:
    """Round to 6 decimals exactly as writing the number into an .obj file would."""
    a = np.asarray(arr, dtype=np.float64)
    return np.array([float(f"{v:.6f}") for v in a.ravel()], dtype=np.float64).reshape(a.shape)


# Rotation matrix about X, Y or Z.
def _rotation_matrix(axis: str, degrees: float) -> np.ndarray:
    t = np.radians(degrees)
    c, s = np.cos(t), np.sin(t)
    return {"X": np.array([[1, 0, 0], [0, c, -s], [0, s, c]]),
            "Y": np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]),
            "Z": np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])}[axis]


# Apply one rotation or translation to the vertices and round like a saved file.
def apply_transform(V: np.ndarray, kind: str, axis: str, value: float) -> np.ndarray:
    """Return the transformed vertices (n x 3), rounded to 6 decimals like a saved .obj file."""
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    axis = axis.upper()
    if axis not in AXES:
        raise ValueError("The axis must be X, Y or Z.")
    if kind == "rotation":
        out = V @ _rotation_matrix(axis, value).T
    elif kind == "translation":
        out = V.copy()
        out[:, AXES.index(axis)] += model_diagonal(V) * value / 100.0
    else:
        raise ValueError("Unknown attack: " + kind)
    return _round6(out)


# Build a function that, for any attacked vertex array, extracts the message and returns
# (extractable, bits %, characters %, text, status).
def _measurer(flat0: np.ndarray, key: str, original: str, ref, used_idx):
    """Return measure(V) -> (extractable, bits_pct, chars_pct, received, status) for an attacked vertex array."""
    if ref.mode == "robust":
        base = robust_codec.slot_decisions(flat0.reshape(-1, 3), used_idx, key, ref.length_bytes, ref.copies)

        def measure(V):
            dec = robust_codec.slot_decisions(V, used_idx, key, ref.length_bytes, ref.copies)
            bits_pct = float((dec == base).mean() * 100.0)
            got = robust_codec.extract(V, used_idx, key)
            ok = got.status == "ok" and got.message == original
            if ref.encrypted:
                return ok, bits_pct, (100.0 if ok else 0.0), (got.message if ok else ""), got.status
            raw = robust_codec.decode_body(V, used_idx, key, ref.length_bytes, ref.copies)
            received = raw.decode("utf-8", errors="replace")
            return ok, bits_pct, compare_messages(original, received).accuracy_pct, received, got.status
        return measure

    payload = stego_codec.HEADER_BYTES + ref.length_bytes + stego_codec.CRC_BYTES
    idx = stego_codec.payload_indices(flat0.size, key, payload)
    bits0 = stego_codec.read_bits(flat0, idx)
    body = slice(stego_codec.HEADER_BYTES, stego_codec.HEADER_BYTES + ref.length_bytes)

    def measure(V):
        flat = np.asarray(V, dtype=np.float64).reshape(-1)
        bits = stego_codec.read_bits(flat, idx)
        bits_pct = float((bits == bits0).mean() * 100.0)
        got = stego_codec.extract_from(flat, key)
        ok = got.status == "ok" and got.message == original
        if ref.encrypted:
            return ok, bits_pct, (100.0 if ok else 0.0), (got.message if ok else ""), got.status
        received = np.packbits(bits).tobytes()[body].decode("utf-8", errors="replace")
        return ok, bits_pct, compare_messages(original, received).accuracy_pct, received, got.status
    return measure


# Run every (kind, axis, value) test and collect the results; calls 'progress' so the window can
# show work in progress.
def evaluate_transforms(stego_vertices: np.ndarray, key: str, tests, used_idx=None, progress=None) -> list:
    """Apply each (kind, axis, value) attack to the stego model and measure what is left of the message.

    The first result is always the untouched model (the baseline). Works for fragile and robust models;
    robust models need `used_idx`, the vertices that faces use. `progress(done, total)` is called after each test.
    """
    flat0 = np.asarray(stego_vertices, dtype=np.float64).reshape(-1)
    V0 = flat0.reshape(-1, 3)
    ref = read_reference(flat0, key, used_idx)
    measure = _measurer(flat0, key, ref.message, ref, used_idx)
    tests = list(tests)

    def result(kind, axis, value, V):
        ok, bits, chars, received, status = measure(V)
        return TransformResult(kind, axis, value, ok, bits, chars, ok, status, received)

    results = [result("none", "-", 0.0, V0)]
    for n, (kind, axis, value) in enumerate(tests, 1):
        results.append(result(kind, axis, value, apply_transform(V0, kind, axis, value)))
        if progress:
            progress(n, len(tests))
    return results


# Write a rotated or moved copy of an .obj (only 'v' lines change).
def write_transformed_obj(src: str, dst: str, kind: str, axis: str, value: float) -> int:
    """Save a rotated or moved copy of an .obj file (only the 'v' lines change). Returns vertices changed."""
    with open(src, "r", newline="") as fh:
        lines = fh.readlines()
    where = [i for i, line in enumerate(lines) if line.startswith("v ")]
    parts = [lines[i].rstrip("\r\n").split() for i in where]
    V = np.array([[float(p[1]), float(p[2]), float(p[3])] for p in parts], dtype=np.float64)
    out = apply_transform(V, kind, axis, value)
    for i, p, (x, y, z) in zip(where, parts, out):
        body = lines[i].rstrip("\r\n")
        lines[i] = " ".join(["v", f"{x:.6f}", f"{y:.6f}", f"{z:.6f}"] + p[4:]) + lines[i][len(body):]
    with open(dst, "w", newline="") as fh:
        fh.writelines(lines)
    return len(where)


# Save the attacked copy as a NEW .obj with its .mtl and textures. The source is never
# overwritten.
def save_transformed_model(src: str, dst: str, kind: str, axis: str, value: float) -> list:
    """Save the attacked copy as a NEW .obj with its .mtl and textures. The source is never overwritten."""
    import os
    from core.materials import copy_material_files
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("The attacked copy would overwrite the original file. Choose a new name.")
    if kind == "rotation" and not -360 <= value <= 360:
        raise ValueError("The rotation must be between -360 and 360 degrees.")
    if kind == "translation" and not -1000 <= value <= 1000:
        raise ValueError("The shift must be between -1000 and 1000 percent of the model size.")
    write_transformed_obj(src, dst, kind, axis, value)
    return copy_material_files(src, dst)


# Write the rotation/translation results to a CSV file.
def export_transform_csv(path: str, rows: list, model_name: str = "") -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["model", "attack", "axis", "value", "unit", "receiver_can_extract", "hidden_bits_intact_pct",
                    "characters_correct_pct", "exact_match", "extraction_status", "text_received"])
        for r in rows:
            unit = {"rotation": "degrees", "translation": "% of diagonal"}.get(r.kind, "")
            w.writerow([model_name, r.kind, r.axis, f"{r.value:g}", unit, r.extractable,
                        f"{r.bits_intact_pct:.1f}", f"{r.chars_correct_pct:.1f}", r.exact_match, r.status, r.received])
