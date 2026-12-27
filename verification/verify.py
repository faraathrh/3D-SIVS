# ================================================================================================
# FILE: verification/verify.py
# PURPOSE: decide AUTHENTIC or TAMPERED. It recomputes the signature from the model in front of
# it and compares it
# with the signature that was hidden in that same model. No separate file and no typing needed.
# ================================================================================================
"""Verification module: decides AUTHENTIC or TAMPERED.

It is self-contained: it rebuilds the expected signature from the model in front of it
(all vertices + all faces) and compares it with the signature hidden in that same
model. No metadata file is involved.
"""
import hmac
import re

from core.integrity import compute_signature

# A valid signature is exactly 64 hex characters (0-9, a-f).
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# Holds the two signatures (expected = recomputed now, extracted = read from the hidden bits)
# and the verdict logic.
class VerificationModule:
    # Start with nothing extracted and no signature found.
    def __init__(self):
        self.expected_signature = None      # recomputed from the model + key
        self.extracted_signature = None     # read from the hidden bits
        self.has_signature = False

    # Store the signature read from the model and check that it really looks like 64
    # lowercase hex characters.
    def set_extracted_signature(self, signature):
        self.extracted_signature = signature
        self.has_signature = bool(signature) and _HEX64.match(signature) is not None

    # Return (authentic?, message). Steps: recompute the hash -> reject if the hidden
    # signature is not valid hex ->
    # compare. hmac.compare_digest compares in constant time. Any difference means the model
    # was modified after signing.
    def verify(self, geometry, key=None):
        """Returns (authentic, message). The verdict is binary.

        `key` is only needed if the model was signed with the optional key; the application
        does not use one.
        """
        if self.extracted_signature is None:
            return False, "No signature extracted from the model."
        self.expected_signature = compute_signature(geometry, key)
        if not self.has_signature:
            return False, ("No valid signature found. The model was never signed, or the "
                           "signature area was modified.")
        if hmac.compare_digest(self.expected_signature.encode("ascii"),
                               self.extracted_signature.encode("ascii")):
            return True, "Signature verified. The model is unchanged since it was signed."
        return False, ("Signature does not match. The model was modified after it was signed."
                       if not key else
                       "Signature does not match. The model was modified after signing, or the key is wrong.")
