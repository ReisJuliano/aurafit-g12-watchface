"""Frame codec for the AuraFit G12 (JieLi JL701N).

The G12 firmware accepts several frame encodings, but only ONE was found to be
both reproducible from the phone side and stable on the watch:

    compr = 0, fmt = 5  (uncompressed)

        header (4 bytes): [5][(W*4) & 0xFF][((H % 8) << 5) | ((W*4) >> 8)][H // 8]
        body            : per pixel -> RGB565 little-endian (2 bytes) + alpha (1 byte)
                          no per-row padding

Everything else that was tried bricked the render or crashed the watch at 99 %
of the transfer:

    * compr = 4 (per-row RLE, what the vendor's BmpConvert emits) -> crash
    * compr = 8 (proprietary 4-line strip RLE)  -> no encoder exists off-device
    * fmt = 1 / fmt = 3 raw                      -> crash

The byte order was pinned by decoding a factory pointer sprite both ways: read as
little-endian it is the watch's orange (#FF9D10); as big-endian it would be
magenta. See docs/REVERSE-ENGINEERING.md.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

FMT = 5  # the only frame format the G12 firmware renders from a pushed face


def pack_frame(img: Image.Image) -> bytes:
    """Serialize an RGBA image as an uncompressed compr=0 / fmt=5 G12 frame."""
    img = img.convert("RGBA")
    w, h = img.size
    a = np.asarray(img, dtype=np.uint16)
    v = ((a[..., 0] >> 3) << 11) | ((a[..., 1] >> 2) << 5) | (a[..., 2] >> 3)
    out = np.empty((h, w, 3), dtype=np.uint8)
    out[..., 0] = (v & 0xFF).astype(np.uint8)          # low byte first
    out[..., 1] = ((v >> 8) & 0xFF).astype(np.uint8)
    out[..., 2] = a[..., 3].astype(np.uint8)           # alpha
    hdr = bytes(
        [
            FMT,
            (w * 4) & 0xFF,
            (((h % 8) << 5) | ((w * 4) >> 8)) & 0xFF,
            (h // 8) & 0xFF,
        ]
    )
    return hdr + out.tobytes()


def decode_frame(frame: bytes) -> Image.Image:
    """Inverse of :func:`pack_frame`; used to validate a generated face."""
    w = (((frame[2] & 0x07) << 8) | frame[1]) // 4
    h = (frame[2] >> 5) | (frame[3] << 3)
    a = np.frombuffer(frame[4:], dtype=np.uint8).reshape(h, w, 3)
    v = a[..., 0].astype(np.uint16) | (a[..., 1].astype(np.uint16) << 8)
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0] = ((v >> 11) & 0x1F) * 255 // 31
    out[..., 1] = ((v >> 5) & 0x3F) * 255 // 63
    out[..., 2] = (v & 0x1F) * 255 // 31
    out[..., 3] = a[..., 2]
    return Image.fromarray(out, "RGBA")


def check_frame(frame: bytes, w: int, h: int) -> None:
    """Assert a frame round-trips to the expected dimensions and byte length."""
    w2 = (((frame[2] & 0x07) << 8) | frame[1]) // 4
    h2 = (frame[2] >> 5) | (frame[3] << 3)
    assert frame[0] == FMT, f"bad fmt {frame[0]}"
    assert (w2, h2) == (w, h), f"frame dims {w2}x{h2} != {w}x{h}"
    assert len(frame) == 4 + w * h * 3, f"frame len {len(frame)} != {4 + w * h * 3}"
