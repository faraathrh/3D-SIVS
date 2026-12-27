# ================================================================================================
# FILE: embedding/embed.py
# PURPOSE: the EMBEDDING MODULE. Hides data in the vertex coordinates and writes the result as a
# NEW .obj file.
# Two independent payloads, either or both:
#  1) the integrity signature (SHA-256 of the whole model) -> first 512 coordinates
#  2) a secret message -> key-chosen coordinates AFTER those 512 (fragile) or distance ratios
# (robust)
# The result is always rebuilt from the untouched ORIGINAL vertices, so repeating an action
# never leaves stale bits.
# Only the 'v' lines that carry data are rewritten; every other line is copied through
# unchanged.
# ================================================================================================
"""Embedding module: hides data in the least-significant bit of the vertex coordinates and
writes the result as a new OBJ file.

Two independent payloads can be embedded (in this order, either or both):
  1. the integrity signature (SHA-256 of the whole model) -> first 512 coordinates
  2. a secret message                 -> key-chosen coordinates AFTER those 512

The result is always rebuilt from the untouched original vertices, so calling a method twice
(or changing the message) never leaves stale bits behind.

Only the 'v' lines that carry payload are rewritten. Every other line (normals, UVs,
materials, groups, comments, faces) is copied through untouched.
"""
import math
import os

import numpy as np

from core import crypto, robust_codec, stego_codec
from core.config import PRECISION, SIGNATURE_BITS
from core.integrity import Geometry, compute_signature, read_geometry
from core.materials import copy_material_files


# Holds the loaded model, the signature, the message and the embedded vertices. Methods follow
# the workflow: load -> sign -> embed -> save.
class EmbeddingModule:
    # Start with an empty state. original_vertices is never modified; embedded_vertices is
    # the working copy.
    def __init__(self):
        self.source_path = None
        self.original_vertices = None       # never modified
        self.embedded_vertices = None
        self.signature = None
        self.geometry = None                # vertices + faces, used for the signature
        self.message = None                 # text that will be / was embedded
        self.encrypted = False              # was the message encrypted before hiding?
        self.robust = False                 # robust mode (survives resize / rotate / move) instead of fragile
        self.robust_copies = 0              # robust mode: copies stored of every bit
        self._sign_key = None               # optional key of the integrity signature
        self._payload = None                # exact bytes hidden (an encrypted payload is random, so keep it)
        self._signature_bits = None
        self._key = None
        self._dirty_vertices = np.empty(0, dtype=np.int64)   # vertices whose 'v' line is rewritten
        self._lines = []
        self._vertex_line_idx = []          # line number of every 'v' line

    # ------------------------------------------------------------------ load
    # Read the .obj (lines + geometry). Rejects empty or too-small models (need at least 171
    # vertices for the 512-bit signature).
    def load_obj(self, file_path):
        try:
            with open(file_path, "r", errors="replace", newline="") as fh:
                lines = fh.readlines()
            geo = read_geometry(lines)
        except FileNotFoundError:
            return False, f"File not found: {file_path}"
        except (ValueError, IndexError) as exc:
            return False, f"Malformed line in OBJ: {exc}"

        n = len(geo.vertices)
        if n == 0:
            return False, "No vertices found in OBJ file"
        if n * 3 < SIGNATURE_BITS:
            return False, (f"Model too small: needs at least {math.ceil(SIGNATURE_BITS / 3)} "
                           f"vertices, has {n}")

        self.source_path = file_path
        self.geometry = geo
        self.original_vertices = geo.vertices
        self.embedded_vertices = None
        self.signature = self.message = self._signature_bits = self._key = self._payload = None
        self.encrypted = self.robust = False
        self.robust_copies = 0
        self._dirty_vertices = np.empty(0, dtype=np.int64)
        self._lines, self._vertex_line_idx = lines, geo.vertex_lines
        return True, f"Loaded {n:,} vertices"

    # Indices of vertices that faces actually use (robust mode only hides bits in those).
    def _used(self):
        """Indices of the vertices that faces use (robust mode only hides bits in those)."""
        return np.unique(self.geometry.face_idx)

    # How many bytes the model can hold in the chosen mode (fragile or robust, plain or
    # encrypted).
    def message_capacity(self, encrypted=False, robust=False):
        """Longest message in UTF-8 bytes this model can hold (0 if nothing loaded)."""
        if self.original_vertices is None:
            return 0
        if robust:
            return robust_codec.capacity_bytes(len(robust_codec.candidates(self._used(), len(self.original_vertices))), encrypted)
        return stego_codec.capacity_bytes(len(self.original_vertices), encrypted)

    # Ask robust_codec whether robust mode can be used on this model.
    def robust_assessment(self):
        """Can robust mode be used for the loaded model, and how much can it hold?"""
        return robust_codec.assess(self.original_vertices, self._used())

    # ------------------------------------------------------------- signature
    # Compute the SHA-256 signature over every vertex and face (HMAC only if an optional key
    # is given).
    def generate_signature(self, key=None):
        """SHA-256 over every vertex and face (HMAC-SHA256 if an optional key is given)."""
        if self.geometry is None:
            return False, "No mesh loaded. Call load_obj() first."
        self._sign_key = key or None
        self.signature = compute_signature(self.geometry, self._sign_key)
        return True, f"Signature generated: {self.signature[:16]}..."

    # -------------------------------------------------------------- embedding
    # Turn the 64-character signature into 512 bits and mark them for writing, then rebuild
    # the output vertices.
    def embed_signature(self):
        if self.signature is None:
            return False, "No signature. Call generate_signature() first."
        self._signature_bits = np.unpackbits(np.frombuffer(self.signature.encode("ascii"), dtype=np.uint8))
        self._rebuild()
        return True, (f"Embedded {SIGNATURE_BITS} bits in the first "
                      f"{math.ceil(SIGNATURE_BITS / 3)} vertices")

    # Validate (model loaded, message and key present, encryption available, robust
    # possible, message fits), build the payload ONCE,
    # remember the choices and rebuild. Returns (ok, text) so the GUI can show the reason if
    # it fails.
    def embed_message(self, message, key, encrypt=False, robust=False):
        """Hide a short text message. The key decides which vertices / coordinates carry the bits.

        encrypt=True also encrypts the text (AES-256-GCM, same key) before hiding it.
        robust=True hides it so that it survives resizing, rotating and moving the model (core/robust_codec.py);
        the default (fragile) hides it in the last digit of coordinates (core/stego_codec.py).
        """
        if self.original_vertices is None:
            return False, "No mesh loaded. Call load_obj() first."
        if not isinstance(message, str) or message == "":
            return False, "The secret message is empty."
        if not isinstance(key, str) or key == "":
            return False, "A key is required."
        if encrypt and not crypto.AVAILABLE:
            return False, ("Encryption needs the 'cryptography' package. "
                           "Install it with: pip install cryptography")
        if robust:
            info = self.robust_assessment()
            if not info["ok"]:
                return False, "Robust mode cannot be used: " + info["reason"] + "."
        size = len(message.encode("utf-8"))
        cap = self.message_capacity(encrypt, robust)
        if size > cap:
            return False, (f"Message is too long: {size:,} bytes, but this model can hold at most "
                           f"{cap:,} bytes" + (" when encrypted" if encrypt else "") + (" in robust mode." if robust else "."))
        self._payload = stego_codec.build_payload(message, key, encrypt)     # encrypt once, reuse on rebuild
        self.message, self._key, self.encrypted, self.robust = message, key, bool(encrypt), bool(robust)
        self._rebuild()
        how = (" (encrypted)" if encrypt else "") + (f", robust mode with {self.robust_copies} copies per bit" if robust else "")
        return True, f"Embedded {len(message):,} characters ({size:,} bytes){how} using the key"

    # Start from the ORIGINAL vertices and apply every requested payload in a fixed order:
    # 1) robust message (moves vertices slightly)  2) signature (recomputed on the FINAL
    # geometry if robust moved anything)  3) fragile message bits.
    # Finally round every touched vertex the same way the verifier does, so the saved file
    # verifies as AUTHENTIC.
    def _rebuild(self):
        """Start from the original vertices and apply every payload that has been requested."""
        V = self.original_vertices.copy()
        touched = []
        moved = np.empty(0, dtype=np.int64)
        if self.message is not None and self.robust:
            res = robust_codec.embed(V, self._used(), self._payload, self._key)
            V, moved, self.robust_copies = res.vertices, res.moved, res.copies
            V[moved] = np.rint(V[moved] * PRECISION) / PRECISION            # exactly what the saved file will hold
            touched.append(np.concatenate([moved * 3, moved * 3 + 1, moved * 3 + 2]))
        flat = V.reshape(-1)
        if self._signature_bits is not None:
            # Robust mode moved vertices by a fraction of a millimetre, so the
            # signature must describe the FINAL geometry, not the original one.
            if moved.size:
                # Robust mode moved vertices by a fraction of a millimetre, so the signature must describe the
                # FINAL geometry, not the original one.
                geo = Geometry(V, self.geometry.face_sizes, self.geometry.face_idx, self.geometry.vertex_lines)
                self.signature = compute_signature(geo, self._sign_key)
                self._signature_bits = np.unpackbits(np.frombuffer(self.signature.encode("ascii"), dtype=np.uint8))
            n = self._signature_bits.size
            # Write the 512 signature bits into the last bit of the first 512
            # coordinates.
            q = np.rint(flat[:n] * PRECISION).astype(np.int64)
            q = (q & ~np.int64(1)) | self._signature_bits
            flat[:n] = q / PRECISION
            touched.append(np.arange(n))
        if self.message is not None and not self.robust:
            touched.append(stego_codec.embed_payload(flat, self._payload, self._key))
        self.embedded_vertices = flat.reshape(-1, 3)
        self._dirty_vertices = (np.unique(np.concatenate(touched) // 3)
                                if touched else np.empty(0, dtype=np.int64))
        # Every vertex we rewrite is rounded to the 1e-6 grid with the SAME rule the verifier
        # uses. Otherwise a coordinate that carries no hidden bit could be rounded differently
        # when the file is written and the model would fail its own verification.
        d = self._dirty_vertices
        self.embedded_vertices[d] = np.rint(self.embedded_vertices[d] * PRECISION) / PRECISION

    # ------------------------------------------------------------------ save
    # Write the new .obj: copy every original line, replace only the changed 'v' lines
    # (keeping vertex colours), and copy the .mtl/textures beside it.
    # Refuses to overwrite the original file.
    def save_embedded(self, out_path):
        if self.embedded_vertices is None:
            return False, "Nothing to save. Embed a signature or a message first."
        # Safety: never overwrite the user's original model.
        if os.path.abspath(out_path) == os.path.abspath(self.source_path):
            return False, "The output file would overwrite the original model. Choose a new name."
        lines = list(self._lines)
        for k in self._dirty_vertices:
            i = self._vertex_line_idx[k]
            old = lines[i]
            body = old.rstrip("\r\n")
            ending = old[len(body):]
            parts = body.split()
            x, y, z = self.embedded_vertices[k]
            # Keep anything after x y z (vertex colours) exactly as it was.
            tail = parts[4:]                                # keep vertex colours if present
            lines[i] = "v " + " ".join([f"{x:.6f}", f"{y:.6f}", f"{z:.6f}"] + tail) + ending
        try:
            with open(out_path, "w", newline="") as fh:
                fh.writelines(lines)
            copied = copy_material_files(self.source_path, out_path)   # keep the model's colours / textures
        except OSError as exc:
            return False, f"Could not write file: {exc}"
        extra = f" (copied {', '.join(copied)})" if copied else ""
        return True, f"Saved {os.path.basename(out_path)}{extra}"
