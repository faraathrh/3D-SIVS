# ================================================================================================
# FILE: core/config.py
# PURPOSE: shared constants. The embedder, extractor, verifier and codecs all read these values,
# so changing a
# number here changes it everywhere (one place to edit, nothing can disagree).
# ================================================================================================
"""Constants shared by embedding and extraction. Change them in ONE place only."""

# Coordinates are rounded to 6 decimal places (x 1,000,000 = whole number). The hidden bit lives
# in the LAST bit of that whole number.
PRECISION = 1_000_000          # coordinates are quantised to 1e-6 before touching the LSB
# SHA-256 written as hex is 64 characters; 64 characters x 8 bits = 512 bits, so the signature
# needs 512 coordinates.
SIGNATURE_CHARS = 64           # SHA-256 as hex
SIGNATURE_BITS = SIGNATURE_CHARS * 8

# ---- Secret-message payload (same LSB technique as the signature) -------------------
# The first SIGNATURE_BITS coordinates are reserved for the integrity signature, so the
# secret message never touches them and both can live in the same model.
# Message layout: MAGIC | LENGTH | BODY | CRC-32. 'SV' marks a plain message, 'SE' marks an
# encrypted one.
MAGIC = b"SV"                  # 2-byte marker: a plain-text message starts here
MAGIC_ENCRYPTED = b"SE"        # 2-byte marker: an encrypted (AES-256-GCM) message starts here
# 2 bytes for the length means a message can be at most 65,535 bytes.
LENGTH_BYTES = 2               # message length field (max 65,535 bytes)
# CRC-32 (4 bytes) is a checksum that detects damage or a wrong key.
CRC_BYTES = 4                  # CRC-32 of the message, detects damage / wrong key
OVERHEAD_BYTES = len(MAGIC) + LENGTH_BYTES + CRC_BYTES
MAX_MESSAGE_BYTES = 2 ** (8 * LENGTH_BYTES) - 1

# A model is called "visually unchanged" when no vertex moved more than this share of the
# model's bounding-box diagonal. 0.01 % is several times smaller than one screen pixel.
# Rule for the label 'Visually unchanged': no vertex moved more than 0.01 % of the model's
# bounding-box diagonal.
IMPERCEPTIBLE_MAX_PCT = 0.01
