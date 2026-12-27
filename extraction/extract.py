# ================================================================================================
# FILE: extraction/extract.py
# PURPOSE: the EXTRACTION MODULE. Reads the hidden data back from a model: the integrity
# signature and/or the secret message.
# ================================================================================================
"""Extraction module: reads the LSBs of the vertex coordinates and rebuilds the hidden data
(the integrity signature and/or the secret message)."""
import numpy as np

from core import robust_codec, stego_codec
from core.config import PRECISION, SIGNATURE_BITS
from core.integrity import read_geometry


# Holds the loaded model's vertices/geometry and the extracted signature and message result.
class ExtractionModule:
    # Start empty.
    def __init__(self):
        self.vertices = None
        self.geometry = None                # vertices + faces, needed to verify the signature
        self.extracted_signature = None
        self.message_result = None          # stego_codec.MessageResult after extract_message()

    # Read the .obj into a Geometry (the same parser used by embedding).
    def load_obj(self, file_path):
        try:
            with open(file_path, "r", errors="replace") as fh:
                geo = read_geometry(fh)
        except FileNotFoundError:
            return False, f"File not found: {file_path}"
        except (ValueError, IndexError) as exc:
            return False, f"Malformed line in OBJ: {exc}"
        if len(geo.vertices) == 0:
            return False, "No vertices found in OBJ file"
        self.geometry, self.vertices = geo, geo.vertices
        return True, f"Loaded {len(geo.vertices):,} vertices"

    # Read the last bit of the first 512 coordinates, pack them into 64 bytes and keep them
    # as text. Garbage stays garbage, so a model that was never signed simply fails the
    # comparison.
    def extract_signature(self):
        if self.vertices is None:
            return False, "No mesh loaded. Call load_obj() first."
        flat = self.vertices.reshape(-1)
        if flat.size < SIGNATURE_BITS:
            return False, "Model too small to contain a signature"

        q = np.rint(flat[:SIGNATURE_BITS] * PRECISION).astype(np.int64)
        bits = (q & 1).astype(np.uint8)
        raw = np.packbits(bits).tobytes()                   # 64 bytes
        self.extracted_signature = raw.decode("latin-1")    # garbage stays garbage -> mismatch
        return True, f"Extracted signature: {self.extracted_signature[:16]}..."

    # Try FRAGILE mode first; if no message is found, try ROBUST mode with the same key.
    # Returns (True, text) only when a message is found and its CRC-32 passes;
    # the full outcome (including damaged text) is kept in message_result.
    def extract_message(self, key):
        """Read the secret message that embed_message() hid, using the same key.

        Returns (True, text) only when a message was found AND its CRC-32 check passed.
        The full outcome (including a best-effort text when the data is damaged) is kept in
        self.message_result.
        """
        if self.vertices is None:
            return False, "No mesh loaded. Call load_obj() first."
        if not isinstance(key, str) or key == "":
            return False, "A key is required."
        # Fragile first (reads the last digit of key-chosen coordinates).
        r = stego_codec.extract_from(self.vertices.reshape(-1), key)               # fragile mode first
        # Nothing found in fragile mode: try robust mode (needs the faces to know which
        # vertices are used).
        if not r.found and self.geometry is not None:                              # then robust mode
            rr = robust_codec.extract(self.vertices, np.unique(self.geometry.face_idx), key)
            if rr.found:
                r = rr
        self.message_result = r
        return r.status == "ok", (r.message if r.status == "ok" else r.detail)
