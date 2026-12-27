# ================================================================================================
# FILE: core/crypto.py
# PURPOSE: optional encryption of the secret message (AES-256-GCM). Steganography hides THAT a
# message exists;
# encryption hides WHAT it says. Used by core/stego_codec.py when the user ticks 'Also encrypt
# the message'.
# ================================================================================================
"""Optional encryption of the secret message  (AES-256-GCM).

Steganography hides THAT a message exists; encryption hides WHAT it says. Using both means that
even if someone knows where to look, they still only see scrambled bytes without the key.

  * the key you type is stretched into a 256-bit key with PBKDF2-HMAC-SHA256 (200,000 rounds)
  * a fresh random salt and nonce are made for every message
  * AES-GCM also adds an authentication tag, so any damaged or altered byte makes decryption fail
    instead of returning wrong text

Needs the `cryptography` package (pip install cryptography). If it is missing the rest of the
system still works; only the encryption option is switched off.
"""
from __future__ import annotations

import hashlib
import os

# The 'cryptography' package is optional: if it is not installed, AVAILABLE is False and the app
# switches only the encryption option off.
try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    AVAILABLE = True
except Exception:                       # package not installed
    AVAILABLE = False

# Sizes: 16-byte salt, 12-byte nonce, 16-byte GCM tag = 44 extra bytes for every encrypted
# message.
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
OVERHEAD = SALT_BYTES + NONCE_BYTES + TAG_BYTES       # extra bytes an encrypted message needs
ITERATIONS = 200_000
# Extra authenticated data: tied into the tag so the ciphertext only validates inside this
# application.
_AAD = b"3D-SIVS/message"


# Stretch the typed key into a 256-bit AES key with PBKDF2-HMAC-SHA256 (200,000 rounds). The
# many rounds make guessing keys slow.
# The salt makes the same key give a different AES key each time.
def _derive(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", b"3D-SIVS/encrypt/" + password.encode("utf-8"),
                               salt, ITERATIONS, dklen=32)


# Encrypt bytes. A fresh random salt and nonce are made every time. Output = salt | nonce |
# ciphertext + tag.
def encrypt(data: bytes, password: str) -> bytes:
    """Returns salt | nonce | ciphertext+tag."""
    if not AVAILABLE:
        raise RuntimeError("Encryption needs the 'cryptography' package. Install it with: pip install cryptography")
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    return salt + nonce + AESGCM(_derive(password, salt)).encrypt(nonce, data, _AAD)


# Reverse of encrypt. AES-GCM checks an authentication tag, so a wrong key or any changed byte
# raises InvalidTag;
# we return None instead of wrong text.
def decrypt(blob: bytes, password: str):
    """Returns the plain bytes, or None if the data is damaged or the key is wrong."""
    if not AVAILABLE:
        raise RuntimeError("Decryption needs the 'cryptography' package. Install it with: pip install cryptography")
    if len(blob) < OVERHEAD:
        return None
    salt, nonce, rest = blob[:SALT_BYTES], blob[SALT_BYTES:SALT_BYTES + NONCE_BYTES], blob[SALT_BYTES + NONCE_BYTES:]
    try:
        return AESGCM(_derive(password, salt)).decrypt(nonce, rest, _AAD)
    except InvalidTag:
        return None
