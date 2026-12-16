"""G.711 mu-law, because that is what Twilio sends over a media stream.

Twilio hands you base64 of 8 kHz mu-law bytes. Nothing here is clever; it is the
table-driven decode and encode from the ITU spec, so the audio path has no
dependencies and can be tested without a phone.
"""
from __future__ import annotations

import base64

BIAS = 0x84
CLIP = 32635

_DECODE = []
for _i in range(256):
    _u = ~_i & 0xFF
    _t = ((_u & 0x0F) << 3) + BIAS
    _t <<= (_u & 0x70) >> 4
    _DECODE.append((BIAS - _t) if (_u & 0x80) else (_t - BIAS))


def decode(payload: bytes) -> list[int]:
    """mu-law bytes to signed 16-bit samples."""
    return [_DECODE[b] for b in payload]


def encode(samples: list[int]) -> bytes:
    """Signed 16-bit samples to mu-law bytes."""
    out = bytearray()
    for sample in samples:
        sign = 0x80 if sample < 0 else 0
        magnitude = min(abs(sample), CLIP) + BIAS
        exponent = 7
        mask = 0x4000
        while exponent > 0 and not (magnitude & mask):
            exponent -= 1
            mask >>= 1
        mantissa = (magnitude >> (exponent + 3)) & 0x0F
        out.append(~(sign | (exponent << 4) | mantissa) & 0xFF)
    return bytes(out)


def frames_from_base64(payload_b64: str) -> list[int]:
    return decode(base64.b64decode(payload_b64))
