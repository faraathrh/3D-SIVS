# ================================================================================================
# FILE: core/robust_codec.py  (ROBUST MODE)
# PURPOSE: hide the message so it survives RESIZING, ROTATING and MOVING the model.
# Problem with fragile mode: scaling changes every coordinate, so every hidden last digit is
# lost.
# Idea here: hide each bit in a RATIO that these operations do not change:
#     ratio = (distance of a vertex from the model's centre) / (the model's average such
# distance)
# Writing a bit = nudge the vertex along the line to the centre until its ratio lands on a '0
# point' or '1 point' of a fine grid
# (quantisation index modulation, QIM). Reading = measure the ratio again; the nearer point
# wins.
# Strengthening: each bit is stored in 5-15 different vertices and the copies VOTE; the key
# decides which vertices carry bits.
# ================================================================================================
"""ROBUST hiding: the message survives resizing, rotating and moving the model.

The problem with the fragile method (core/stego_codec.py)
    It hides a bit in the last digit of a coordinate. Resize the model and every coordinate changes,
    so every hidden bit is lost.

The idea here
    Hide each bit in a RATIO that resizing, rotating and moving do not change:

        ratio = (distance of a vertex from the model's centre) / (the model's average such distance)

    * the centre and the average distance are measured from the model itself, so after the model is
      scaled, rotated or moved they change together with it and the ratio stays the same
    * to write a bit, the vertex is nudged along the line to the centre until its ratio lands on a
      "0 point" or a "1 point" of a fine grid (quantisation index modulation). The nudge is at most
      half a grid step: about 0.1 - 0.4 mm on a car, far below what the eye can see
    * to read a bit, the ratio is measured again and the nearer point (0 or 1) wins

Strengthening
    * every bit is stored in many vertices (5 - 15 copies) and the copies vote with their confidence
    * the header (marker, length, number of copies) is stored with 15 copies
    * which vertices carry bits is decided by the key (a repeatable shuffle), like the fragile mode
    * vertices that sit at the same position (duplicates in the file) are moved together

What it does NOT survive: stretching one axis only, cutting parts off, remeshing, or a re-export that
reorders the vertices (the carriers are found by their position in the file).
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass

import numpy as np

from core import crypto, stego_codec
from core.config import CRC_BYTES, MAGIC, MAGIC_ENCRYPTED, MAX_MESSAGE_BYTES, PRECISION, SIGNATURE_BITS

# Grid step of the ratio. Larger = more robust but moves vertices more (max shift = STEP/2 x
# average radius, about 0.3 mm on a car).
STEP = 3e-4                         # grid step of the ratio (the largest vertex shift is STEP/2 x average radius)
HEADER_BYTES = 5                    # marker (2) + length (2) + copies (1)
# The header (marker, length, copies) is stored 15 times so it is read reliably even after
# damage.
HEADER_COPIES = 15
HEADER_SLOTS = HEADER_BYTES * 8 * HEADER_COPIES
# Each message bit is stored between 5 and 15 times.
MIN_COPIES, MAX_COPIES = 5, 15
RESERVED_VERTICES = math.ceil(SIGNATURE_BITS / 3)     # the first vertices hold the integrity signature
# Smallest safe reading margin: must stay well above the 0.5 micrometre rounding error of a
# 6-decimal .obj file.
MIN_MARGIN = 4e-6                   # reading margin must stay well above the 0.5 micrometre rounding of a 6-decimal .obj
DOMAIN = b"robust"


# ---------------------------------------------------------------------------- helpers
# Vertices allowed to carry a bit: those used by faces, except the first ones reserved for the
# signature.
def candidates(used, n_vertices: int) -> np.ndarray:
    """Vertices that may carry a bit: those used by faces, except the ones reserved for the signature."""
    idx = np.asarray(used, dtype=np.int64)
    if idx.size > 1 and not (np.diff(idx) > 0).all():            # sort only if needed (callers usually pass a unique list)
        idx = np.unique(idx)
    return idx[(idx >= RESERVED_VERTICES) & (idx < n_vertices)]


# The model's own centre (mean of vertices) and average distance from it. They scale/rotate/move
# together with the model, which is why the ratio stays the same.
def frame(V: np.ndarray):
    """The model's own centre and average distance from it. They move and scale together with the model."""
    c = V.mean(axis=0)
    return c, float(np.linalg.norm(V - c, axis=1).mean())


# Longest message that fits while keeping at least 5 copies of every bit (header uses 15
# copies).
def capacity_bytes(n_candidates: int, encrypted: bool = False) -> int:
    """Longest message (UTF-8 bytes) that fits with at least MIN_COPIES copies of every bit."""
    avail = n_candidates - HEADER_SLOTS
    if avail <= 0:
        return 0
    body_bytes = (avail // MIN_COPIES) // 8                      # message + CRC
    msg = body_bytes - CRC_BYTES - (crypto.OVERHEAD if encrypted else 0)
    return int(max(0, min(MAX_MESSAGE_BYTES, msg)))


# Is robust mode usable for this model, and how much can it hold? Refuses models that are too
# small (values would be lost in 6-decimal rounding) or have too few vertices.
def assess(vertices, used) -> dict:
    """Is robust mode usable for this model, and how much can it hold?"""
    V = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    n = len(candidates(used, len(V)))
    _, s = frame(V)
    margin = STEP / 4 * s
    cap, cap_enc = capacity_bytes(n, False), capacity_bytes(n, True)
    ok, reason = True, ""
    if margin < MIN_MARGIN:
        ok, reason = False, (f"the model is too small for robust mode: its average radius is {s:.4f} units, but at least "
                             f"{MIN_MARGIN * 4 / STEP:.3f} is needed to keep the hidden values readable in a 6-decimal .obj file")
    elif cap < 1:
        ok, reason = False, (f"the model has too few usable vertices ({n:,}) for robust mode "
                             f"(it needs at least about {HEADER_SLOTS + MIN_COPIES * 8 * (CRC_BYTES + 1):,})")
    return dict(ok=ok, reason=reason, candidates=n, capacity_plain=cap, capacity_encrypted=cap_enc,
                max_shift=STEP / 2 * s, mean_radius=s)


# For each carrier vertex, return a score: >0 means 'looks like a 1', <0 'looks like a 0'. Its
# size tells how sure we are (used for voting).
def _soft(V, c, s, idx) -> np.ndarray:
    """Per carrier: > 0 means 'looks like a 1', < 0 'looks like a 0'. The size says how sure it is."""
    r = np.linalg.norm(V[idx] - c, axis=1) / s
    f = (r / STEP) % 1.0
    return np.minimum(f, 1 - f) - np.abs(f - 0.5)                # distance to the 0-grid minus distance to the 1-grid


# Pick the largest odd number of copies (15, 13 ... 5) that still fits in the available
# vertices.
def _choose_copies(body_bits: int, avail: int) -> int:
    r = MAX_COPIES
    while r >= MIN_COPIES and body_bits * r > avail:
        r -= 2
    return r if r >= MIN_COPIES else 0


# ---------------------------------------------------------------------------- embed
# Result of embedding: the changed vertices, which ones moved, number of copies and number of
# slots used.
@dataclass
class RobustEmbed:
    vertices: np.ndarray            # the model with the bits written (not yet rounded to the file's 6 decimals)
    moved: np.ndarray               # every vertex that moved (the carriers and their duplicates)
    copies: int
    slots: int


# Write the payload into vertex distance ratios.
# 1) choose copies  2) build the bit list (header x15 copies + body x copies)  3) pick carrier
# vertices with the key  4) group duplicate vertices so they move together  5) nudge each
# carrier to the nearest 0/1 grid point.
def embed(vertices, used, payload: bytes, key: str) -> RobustEmbed:
    """Write `payload` (MAGIC | LENGTH | BODY | CRC) into the vertex distance ratios."""
    V = np.array(vertices, dtype=np.float64).reshape(-1, 3)
    N = len(V)
    cands = candidates(used, N)
    rest = payload[stego_codec.HEADER_BYTES:]
    body_bits = len(rest) * 8
    copies = _choose_copies(body_bits, len(cands) - HEADER_SLOTS)
    if copies == 0:
        raise ValueError("The message is too long for robust mode on this model.")
    header = payload[:stego_codec.HEADER_BYTES] + bytes([copies])
    slot_bits = np.concatenate([np.tile(np.unpackbits(np.frombuffer(header, np.uint8)), HEADER_COPIES),
                                np.tile(np.unpackbits(np.frombuffer(rest, np.uint8)), copies)])
    n_slots = len(slot_bits)
    carriers = cands[stego_codec.positions(key, len(cands), n_slots, DOMAIN)]

    # vertices at the same position (duplicates in the file) must move together
    q = np.rint(V * PRECISION).astype(np.int64)
    order = np.lexsort((q[:, 2], q[:, 1], q[:, 0]))
    qs = q[order]
    gid_sorted = np.concatenate([[0], np.cumsum(np.any(qs[1:] != qs[:-1], axis=1))])
    gid = np.empty(N, dtype=np.int64)
    gid[order] = gid_sorted
    counts = np.bincount(gid_sorted)
    starts = np.cumsum(counts) - counts

    c, s = frame(V)
    moved, taken = [], set()
    for k, bit in zip(carriers.tolist(), slot_bits.tolist()):
        g = int(gid[k])
        if g in taken:                                           # another carrier already wrote this position
            continue
        taken.add(g)
        d = V[k] - c
        r = float(np.linalg.norm(d)) / s
        if r < 1e-3:
            continue
        # Two interleaved grids: bit 0 sits on whole grid steps, bit 1 on half steps.
        # Choose the nearest point of the wanted grid.
        off = 0.5 * bit
        u2 = round(r / STEP - off) + off                         # nearest grid point of the "bit" grid
        delta = c + d * (u2 * STEP / r) - V[k]
        members = order[starts[g]:starts[g] + counts[g]]
        # Move the vertex (and any duplicate at the same position) to the new distance
        # along the line to the centre.
        V[members] += delta
        moved.append(members)
    moved_idx = np.unique(np.concatenate(moved)) if moved else np.empty(0, dtype=np.int64)
    return RobustEmbed(V, moved_idx, copies, n_slots)


# --------------------------------------------------------------------------- extract
# Helper that builds a 'no message found' result in robust mode.
def _no_message(detail: str) -> stego_codec.MessageResult:
    return stego_codec.MessageResult("no_message", None, detail, mode="robust")


# Read a robust message from the model as received (scaled, rotated, moved...): read the header
# votes -> check marker, length, copies ->
# read the body votes -> pass the bytes to result_from_raw() for CRC and decryption.
def extract(vertices, used, key: str) -> stego_codec.MessageResult:
    """Read a message written by embed(). Works on the model as received (scaled, rotated, moved...)."""
    V = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    cands = candidates(used, len(V))
    if len(cands) < HEADER_SLOTS + 8 * (CRC_BYTES + 1) * MIN_COPIES:
        return _no_message("Model is too small to hold a robust message.")
    c, s = frame(V)
    head_idx = cands[stego_codec.positions(key, len(cands), HEADER_SLOTS, DOMAIN)]
    soft = _soft(V, c, s, head_idx).reshape(HEADER_COPIES, HEADER_BYTES * 8).sum(axis=0)
    header = np.packbits((soft > 0).astype(np.uint8)).tobytes()
    # Wrong key or no message: the header does not start with 'SV'/'SE'.
    if header[:2] not in (MAGIC, MAGIC_ENCRYPTED):
        return _no_message("No hidden message found. Either the key is wrong or this model does not contain a message.")
    length = struct.unpack(">H", header[2:4])[0]
    copies = header[4]
    body_bits = (length + CRC_BYTES) * 8
    if copies % 2 == 0 or not MIN_COPIES <= copies <= MAX_COPIES or HEADER_SLOTS + body_bits * copies > len(cands):
        return _no_message("Message header is invalid (it does not fit this model).")
    rest = _decode_rest(V, c, s, cands, key, body_bits, copies)
    return stego_codec.result_from_raw(header[:4] + rest, key, length, header[:2] == MAGIC_ENCRYPTED, "robust", copies)


# Read the body bits: for each bit add up the soft scores of all its copies and take the sign
# (majority vote with confidence).
def _decode_rest(V, c, s, cands, key, body_bits: int, copies: int) -> bytes:
    n_slots = HEADER_SLOTS + body_bits * copies
    idx = cands[stego_codec.positions(key, len(cands), n_slots, DOMAIN)][HEADER_SLOTS:]
    soft = _soft(V, c, s, idx).reshape(copies, body_bits).sum(axis=0)
    return np.packbits((soft > 0).astype(np.uint8)).tobytes()


# Raw 0/1 decision of every carrier before voting. Used by the attack tests to count how many
# hidden bits survived.
def slot_decisions(vertices, used, key: str, length: int, copies: int) -> np.ndarray:
    """Raw 0/1 decision of every carrier (before the copies vote). Used to measure how much an attack damaged them."""
    V = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    cands = candidates(used, len(V))
    c, s = frame(V)
    n_slots = HEADER_SLOTS + (length + CRC_BYTES) * 8 * copies
    idx = cands[stego_codec.positions(key, len(cands), n_slots, DOMAIN)]
    return (_soft(V, c, s, idx) > 0).astype(np.uint8)


# Read the body bytes using the known layout without validity checks (used to count surviving
# characters after an attack).
def decode_body(vertices, used, key: str, length: int, copies: int) -> bytes:
    """Body bytes read with the known layout, without any validity check (to count surviving characters)."""
    V = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    cands = candidates(used, len(V))
    c, s = frame(V)
    return _decode_rest(V, c, s, cands, key, (length + CRC_BYTES) * 8, copies)[:length]


# ------------------------------------------------------------------------------ test
# Rotation matrix about any axis (Rodrigues' formula). Used by the self-test.
def rotation(axis, degrees: float) -> np.ndarray:
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    t = math.radians(degrees)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * (K @ K)


# After embedding, simulate resize + rotation + move (rounded to 6 decimals like a saved file)
# and confirm the message still comes back.
# The app shows this as the 'self-check' result.
def self_test(vertices, used, key: str, message: str) -> bool:
    """Does the message survive a resize + rotation + move, saved with 6 decimals like a real file?"""
    V = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    moved = np.round((V * 1.37) @ rotation([1, 2, 3], 41).T + np.array([3.0, -2.0, 5.0]), 6)
    r = extract(moved, used, key)
    return r.status == "ok" and r.message == message
