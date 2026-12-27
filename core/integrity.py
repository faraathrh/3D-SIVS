# ================================================================================================
# FILE: core/integrity.py
# PURPOSE: the INTEGRITY SIGNATURE. It builds a SHA-256 fingerprint of the whole model (every
# vertex and every face).
# Used by: embedding (to create it), extraction + verification (to recompute it and compare).
# Key idea: the last bit of every coordinate is ignored by the hash, because that is where
# hidden data is stored,
# so hiding a message never changes the signature.
# ================================================================================================
"""Integrity signature = SHA-256 over the WHOLE model (every vertex and every face).

Why this fixes the weak points of the first prototype
  * whole model   : a change to any vertex or any face changes the signature
  * self-contained: the verifier rebuilds the signature from the model itself, so no
                    _meta.json file is needed and nothing has to be typed in
  * optional key  : the system does not ask for one. If a key IS passed, the signature becomes an
                    HMAC-SHA256, so nobody without the key can create a valid signature after
                    editing. Kept as an option for future work (extra security), unused for now.

The "canonical form" that gets hashed
  * every coordinate is rounded to 1e-6 and its last bit is cleared. That bit is where
    hidden data lives (signature or secret message), so hiding data never changes the hash
  * the face list (vertex indices, in file order) is added
Anything else in the file (normals, UVs, materials, comments) is not part of the geometry
and is not covered.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass

import numpy as np

from core.config import PRECISION


# Container for what the signature needs from an .obj file: the vertices, the number of corners
# per face,
# the face vertex indices (flat) and the file line number of every 'v' line (used later when
# saving).
@dataclass
class Geometry:
    vertices: np.ndarray        # (N, 3) float64, file order
    face_sizes: np.ndarray      # (F,)  number of corners of each face
    face_idx: np.ndarray        # flat 0-based vertex indices of all faces
    vertex_lines: list          # line number of every 'v' line (used when saving)


# Single parser used by embedding, extraction and verification, so all three read the file the
# same way.
# Loops over the lines: 'v ' lines become vertices, 'f ' lines become faces (negative OBJ
# indices are converted).
def read_geometry(lines) -> Geometry:
    """Single parser shared by embedding, extraction and verification."""
    verts, vline, sizes, idx = [], [], [], []
    for n, line in enumerate(lines):
        if line.startswith("v "):
            p = line.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
            vline.append(n)
        elif line.startswith("f "):
            tokens = line.split()[1:]
            sizes.append(len(tokens))
            for t in tokens:
                i = int(t.split("/")[0])
                idx.append(i - 1 if i > 0 else len(verts) + i)      # negative = relative index
    return Geometry(np.asarray(verts, dtype=np.float64).reshape(-1, 3),
                    np.asarray(sizes, dtype=np.int64), np.asarray(idx, dtype=np.int64), vline)


# Build the exact bytes that get hashed (the 'canonical form'): a label, the counts, every
# coordinate rounded to
# 1e-6 with its last bit cleared, then the face sizes and indices. Same model in = same bytes
# out.
def canonical_bytes(geo: Geometry) -> bytes:
    # Round to 1e-6, make it an integer, then clear the last bit (& ~1) so hidden data
    # cannot change the hash.
    q = (np.rint(geo.vertices * PRECISION).astype(np.int64) & ~np.int64(1)).astype("<i8")
    return b"".join([
        b"3D-SIVS/canonical/v1",
        struct.pack("<QQ", len(q), len(geo.face_sizes)),
        q.tobytes(),
        geo.face_sizes.astype("<i8").tobytes(),
        geo.face_idx.astype("<i8").tobytes(),
    ])


# Return the 64-character hex signature. Without a key: plain SHA-256 (what the app uses).
# With a key: HMAC-SHA256 (optional extra security, kept for future work and not used by the
# application).
def compute_signature(geo: Geometry, key: str | None = None) -> str:
    """64 hex characters (= the 512 bits the embedding module hides).

    key=None  -> plain SHA-256 of the canonical model (what the application uses)
    key="..." -> HMAC-SHA256 with that key (optional extra security)
    """
    data = canonical_bytes(geo)
    if key:
        return hmac.new(key.encode("utf-8"), data, hashlib.sha256).hexdigest()
    return hashlib.sha256(data).hexdigest()
