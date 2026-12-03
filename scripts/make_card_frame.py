"""Draw the picture card's background for the notifier (no dependencies).

    uv run python scripts/make_card_frame.py

One 9-patch PNG, tv-app/notifier-dotnet/res/frames/card.9.png: a dark rounded
rectangle that the TV stretches to any size while keeping the corners round
(NUI's own corner radius is not available on older TVs). The black marks on the
top and left edge say which middle part may stretch; the right and bottom marks
say the whole inside is for content. Must look like PictureToast.cs expects.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "tv-app/notifier-dotnet/res/frames"
SIZE = 64  # the picture inside the one-pixel marker border
RADIUS = 26
STRETCH = (27, 36)  # inclusive, in picture pixels: clear of both corners
COLOUR = (14, 22, 38)
ALPHA = 245


def inside(x: float, y: float) -> float:
    """How much of the pixel at (x, y) is inside the rounded rectangle (0 to 1)."""
    r = RADIUS
    dx = abs(x - SIZE / 2) - (SIZE / 2 - r)
    dy = abs(y - SIZE / 2) - (SIZE / 2 - r)
    distance = math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - r
    return min(1.0, max(0.0, 0.5 - distance))


def pixel(i: int, j: int) -> bytes:
    """One RGBA pixel of the 66 by 66 image (i, j count from the outer border)."""
    last = SIZE + 1
    on_border = i in (0, last) or j in (0, last)
    if on_border:
        if i in (0, last) and j in (0, last):
            return bytes(4)
        along = j if i in (0, last) else i
        if i == 0 or j == 0:  # stretch marks
            marked = STRETCH[0] + 1 <= along <= STRETCH[1] + 1
        else:  # content marks: all of it
            marked = 1 <= along <= SIZE
        return bytes((0, 0, 0, 255)) if marked else bytes(4)
    cover = inside(i - 1 + 0.5, j - 1 + 0.5)
    return bytes((*COLOUR, round(ALPHA * cover)))


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def main() -> None:
    full = SIZE + 2
    rows = [b"\x00" + b"".join(pixel(i, j) for i in range(full)) for j in range(full)]
    header = struct.pack(">IIBBBBB", full, full, 8, 6, 0, 0, 0)
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "card.9.png"
    target.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + chunk(b"IEND", b"")
    )
    print(f"{target.name}: {full}x{full}, {target.stat().st_size} bytes")


if __name__ == "__main__":
    main()
