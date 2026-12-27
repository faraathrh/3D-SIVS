# ================================================================================================
# FILE: core/stego_codec.py  (FRAGILE MODE)
# PURPOSE: how a secret message becomes bits, WHERE those bits go, and how they are read back.
# Used by BOTH embedding/embed.py and extraction/extract.py, so the two can never disagree.
# Layout of the hidden data (one bit per coordinate, in the last digit):  MAGIC | LENGTH | BODY
# | CRC-32
# The KEY decides the positions: same key -> same positions; wrong key -> marker not found ->
# 'no message'.
# ================================================================================================
"""How a secret message is turned into bits, where those bits go, and how they are read back.

Used by BOTH embedding/embed.py and extraction/extract.py, so the two can never disagree.

Layout of the hidden data (every bit goes into the LSB of one vertex coordinate):

    MAGIC (2 bytes) | LENGTH (2 bytes) | BODY | CRC-32 (4 bytes)

    BODY = the message as UTF-8 text                     (marker "SV")
         = salt | nonce | AES-256-GCM(message)           (marker "SE", encrypted, see core/crypto.py)

Where the bits go (the KEY):
    The key is turned into a repeatable shuffle of all coordinates that are not reserved for
    the signature. Bit number i of the payload is stored in the i-th coordinate of that
    shuffle. Same key -> same positions. Different key -> different positions, so the
    receiver finds no MAGIC marker and reports "no message / wrong key".

Important: the key always decides WHERE the bits are. The message is only scrambled if the
encryption option was used (marker "SE"); otherwise it is stored as plain UTF-8 text.
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass

import numpy as np

from core import crypto
from core.config import (CRC_BYTES, LENGTH_BYTES, MAGIC, MAGIC_ENCRYPTED, MAX_MESSAGE_BYTES,
                         OVERHEAD_BYTES, PRECISION, SIGNATURE_BITS)

HEADER_BYTES = len(MAGIC) + LENGTH_BYTES
HEADER_BITS = HEADER_BYTES * 8


# Outcome of an extraction: status (ok / crc_failed / decrypt_failed / no_message ...), the
# text, a plain-language detail,
# length, whether it was encrypted, the mode (fragile or robust) and the number of copies
# (robust).
@dataclass
class MessageResult:
    status: str                 # "ok" | "crc_failed" | "decrypt_failed" | "decrypt_unavailable" | "no_message"
    message: str | None         # decoded text (best effort for a damaged PLAIN message, else None)
    detail: str
    length_bytes: int = 0       # size of the hidden body (for an encrypted message: ciphertext size)
    encrypted: bool = False
    mode: str = "fragile"       # "fragile" (last digit of coordinates) or "robust" (vertex distance ratios)
    copies: int = 0             # robust mode: copies of every bit that were stored

    # True when a message header was found (even if damaged).
    @property
    def found(self) -> bool:
        return self.status != "no_message"


# ----------------------------------------------------------------------------- capacity
# Coordinates available to the message = all coordinates (3 per vertex) minus the 512 reserved
# for the signature.
def free_coordinates(n_vertices: int) -> int:
    """Coordinates available to the message = all coordinates minus the signature area."""
    return max(0, 3 * n_vertices - SIGNATURE_BITS)


# Longest message this model can hold: one bit per free coordinate, minus the 8 bytes of
# marker/length/CRC,
# minus 44 bytes more if the message is encrypted.
def capacity_bytes(n_vertices: int, encrypted: bool = False) -> int:
    """Longest message (in UTF-8 bytes) this model can hold, 1 bit per coordinate.

    An encrypted message needs crypto.OVERHEAD (44) extra bytes for salt, nonce and tag.
    """
    extra = crypto.OVERHEAD if encrypted else 0
    return max(0, min(MAX_MESSAGE_BYTES, free_coordinates(n_vertices) // 8 - OVERHEAD_BYTES) - extra)


# ------------------------------------------------------------------- key -> positions
# Endless stream of numbers made from the key with SHA-256 in counter mode. Written with hashlib
# only (not numpy/random)
# so sender and receiver get identical positions even with different library versions.
def _random_stream(key: str, domain: bytes = b"positions"):
    """Repeatable stream of 64-bit numbers derived from the key (SHA-256 in counter mode).

    Written with hashlib only (not numpy/random) so sender and receiver get identical
    positions even if they have different library versions.
    """
    seed = hashlib.sha256(b"3D-SIVS/" + domain + b"/" + key.encode("utf-8")).digest()
    counter = 0
    while True:
        block = hashlib.sha256(seed + counter.to_bytes(8, "big")).digest()
        for i in range(0, 32, 8):
            yield int.from_bytes(block[i:i + 8], "big")
        counter += 1


# The first 'count' entries of a key-seeded shuffle of 0..n_free-1 (a sparse Fisher-Yates
# shuffle, no repeats).
# The first k entries do not depend on 'count', so the receiver can read the header first and
# then ask for more.
def positions(key: str, n_free: int, count: int, domain: bytes = b"positions") -> np.ndarray:
    """First `count` entries of a key-seeded shuffle of range(n_free) (no repeats).

    The first k entries do not depend on `count`, so the receiver can read the header first
    and then ask for more positions once it knows the message length.
    """
    if count > n_free:
        raise ValueError("Not enough free coordinates")
    stream = _random_stream(key, domain)
    moved: dict[int, int] = {}            # sparse Fisher-Yates: only remembers swapped slots
    out = np.empty(count, dtype=np.int64)
    for i in range(count):
        j = i + next(stream) % (n_free - i)
        out[i] = moved.get(j, j)
        moved[j] = moved.get(i, i)
    return out


# ---------------------------------------------------------------------- LSB primitives
# Write bits into the last bit of the chosen coordinates: scale to an integer, clear the last
# bit, OR the new bit, scale back.
def _write_lsbs(flat: np.ndarray, idx: np.ndarray, bits: np.ndarray) -> None:
    q = np.rint(flat[idx] * PRECISION).astype(np.int64)
    q = (q & ~np.int64(1)) | bits.astype(np.int64)
    flat[idx] = q / PRECISION


# Read the last bit of the chosen coordinates.
def _read_lsbs(flat: np.ndarray, idx: np.ndarray) -> np.ndarray:
    q = np.rint(flat[idx] * PRECISION).astype(np.int64)
    return (q & 1).astype(np.uint8)


# ---------------------------------------------------------------------------- embed
# Message -> the exact bytes to hide: MAGIC | LENGTH | BODY | CRC-32. If encrypting, the body is
# AES-GCM output.
# Built ONCE and reused, because an encrypted payload is different every time (random
# salt/nonce).
def build_payload(message: str, key: str, encrypt: bool = False) -> bytes:
    """Message -> the exact bytes that get hidden. Random salt/nonce make an encrypted payload
    different every time, so build it ONCE and reuse it."""
    body = message.encode("utf-8")
    if encrypt:
        body = crypto.encrypt(body, key)
    if len(body) > MAX_MESSAGE_BYTES:
        raise ValueError("Message is too long")
    magic = MAGIC_ENCRYPTED if encrypt else MAGIC
    return magic + struct.pack(">H", len(body)) + body + struct.pack(">I", zlib.crc32(body))


# Which coordinates (in the flat x,y,z,x,y,z... array) carry a payload of this size: the key
# shuffle, shifted past the 512 signature bits.
def payload_indices(n_coordinates: int, key: str, payload_bytes: int) -> np.ndarray:
    """Coordinate numbers (in the flat x,y,z,x,y,z... array) that carry a payload of this size."""
    n_free = n_coordinates - SIGNATURE_BITS
    return SIGNATURE_BITS + positions(key, n_free, payload_bytes * 8)


# Return the hidden bit stored in each given coordinate.
def read_bits(flat: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """The hidden bit stored in each of the given coordinates."""
    return _read_lsbs(flat, idx)


# Turn the payload bytes into bits and write them into the chosen coordinates (array modified in
# place).
def embed_payload(flat: np.ndarray, payload: bytes, key: str) -> np.ndarray:
    """Write the payload into the flat coordinate array (modified in place).

    Returns the indices of the coordinates that were written.
    """
    bits = np.unpackbits(np.frombuffer(payload, dtype=np.uint8))
    idx = payload_indices(flat.size, key, len(payload))
    _write_lsbs(flat, idx, bits)
    return idx


# Convenience wrapper: build the payload and embed it in one call. NOT USED anywhere in the
# project (embed.py calls build_payload + embed_payload itself).
def embed_into(flat: np.ndarray, message: str, key: str, encrypt: bool = False) -> np.ndarray:
    return embed_payload(flat, build_payload(message, key, encrypt), key)


# --------------------------------------------------------------------------- extract
# Fragile-mode extraction: read the header with the key's positions -> check the MAGIC marker ->
# read the length ->
# read the whole payload -> hand the raw bytes to result_from_raw().
def extract_from(flat: np.ndarray, key: str) -> MessageResult:
    n_free = flat.size - SIGNATURE_BITS
    if n_free < HEADER_BITS + CRC_BYTES * 8:
        return MessageResult("no_message", None, "Model is too small to hold a message")

    # Step 1: read ONLY the header bits (marker + length) using the key's positions.
    head_idx = SIGNATURE_BITS + positions(key, n_free, HEADER_BITS)
    header = np.packbits(_read_lsbs(flat, head_idx)).tobytes()
    magic = header[:len(MAGIC)]
    # Step 2: if the marker is not 'SV' or 'SE', the key is wrong or there is no message.
    if magic not in (MAGIC, MAGIC_ENCRYPTED):
        return MessageResult("no_message", None,
                             "No hidden message found. Either the key is wrong or this model "
                             "does not contain a message.")
    encrypted = magic == MAGIC_ENCRYPTED

    length = struct.unpack(">H", header[len(MAGIC):])[0]
    total_bits = (HEADER_BYTES + length + CRC_BYTES) * 8
    if total_bits > n_free:
        return MessageResult("no_message", None,
                             "Message header is invalid (length larger than the model can hold).")

    # Step 3: now that the length is known, read the whole payload.
    idx = SIGNATURE_BITS + positions(key, n_free, total_bits)
    raw = np.packbits(_read_lsbs(flat, idx)).tobytes()
    return result_from_raw(raw, key, length, encrypted)


# Shared by the fragile AND robust readers. Splits the raw bytes, checks CRC-32, decrypts if the
# marker says 'SE',
# and returns a MessageResult. Wrong key / damaged data are reported, never guessed.
def result_from_raw(raw: bytes, key: str, length: int, encrypted: bool, mode: str = "fragile", copies: int = 0) -> MessageResult:
    """raw = MAGIC | LENGTH | BODY | CRC-32 as read from the model. Checks the CRC and decrypts if needed.

    Shared by the fragile and the robust reader, so both give identical results for identical bytes.
    """
    body = raw[HEADER_BYTES:HEADER_BYTES + length]
    # CRC-32 check: does the checksum of the body match the stored one? A wrong key or
    # damage makes this fail.
    crc_ok = zlib.crc32(body) == struct.unpack(">I", raw[HEADER_BYTES + length:HEADER_BYTES + length + CRC_BYTES])[0]
    where = "" if mode == "fragile" else f" (robust mode, {copies} copies per bit)"

    if not encrypted:
        text = body.decode("utf-8", errors="replace")
        if crc_ok:
            return MessageResult("ok", text, "Message recovered; integrity check (CRC-32) passed." + where, length, False, mode, copies)
        return MessageResult("crc_failed", text,
                             "A message header was found but the data is damaged (CRC-32 mismatch). "
                             "The text shown is a best-effort recovery." + where, length, False, mode, copies)

    if not crc_ok:                                  # encrypted data cannot be read partially
        return MessageResult("crc_failed", None,
                             "An encrypted message was found but its data is damaged (CRC-32 mismatch), "
                             "so it cannot be decrypted." + where, length, True, mode, copies)
    if not crypto.AVAILABLE:
        return MessageResult("decrypt_unavailable", None,
                             "This message is encrypted. Install the 'cryptography' package to read it "
                             "(pip install cryptography).", length, True, mode, copies)
    plain = crypto.decrypt(body, key)
    if plain is None:
        return MessageResult("decrypt_failed", None,
                             "An encrypted message was found but decryption failed (data altered)." + where, length, True, mode, copies)
    return MessageResult("ok", plain.decode("utf-8", errors="replace"),
                         "Message recovered and decrypted (AES-256-GCM); integrity checks passed." + where, length, True, mode, copies)
