"""Which colours a PNG tile draws, and the release check that every one is in the viewer's legend (#8, #13).

Every tile's bytes are read and hashed on every call. A tile is decoded once per distinct SHA-256 within
one call; nothing is remembered between calls or on disk, so a changed file is always decoded again.
Each decoded RGBA pixel is packed into one 32-bit integer: the set of colours is the same as with
`np.unique(pixels, axis=0)`, which sorts four-byte records and took most of the packaging time.
"""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np

CLEAR = (0, 0, 0, 0)


def drawn(data: bytes) -> set:
    """The distinct RGBA colours of a PNG as tuples of int; every fully transparent colour counts as one."""
    from PIL import Image
    px = np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(data)).convert("RGBA")))
    packed = np.unique(px.reshape(-1, 4).view(np.uint32))
    got = {tuple(c) for c in packed.view(np.uint8).reshape(-1, 4).tolist()}
    return {c if c[3] else CLEAR for c in got}


def check(paths, allowed, require, what: str) -> dict:
    """Refuse any tile that draws a colour outside `allowed`; an unreadable or missing tile raises."""
    allowed, seen, n = {tuple(c) for c in allowed}, set(), 0
    for p in sorted(map(Path, paths)):
        data = p.read_bytes()
        n += 1
        h = hashlib.sha256(data).digest()
        if h in seen:
            continue
        extra = drawn(data) - allowed
        require(not extra, f"{what}: {p.name} ({p}) {sorted(extra)[:3]}")
        seen.add(h)
    return {"tiles": n, "decoded": len(seen)}
