#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Convert the supplied finished artwork to Cube's device icon format."""

import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def main():
    image = Image.open(ROOT / "assets/icon-master.png").convert("RGBA")
    bounds = image.getchannel("A").point(lambda a: 255 if a >= 64 else 0).getbbox()
    if not bounds:
        raise ValueError("empty icon")
    image = image.crop(bounds).resize((90, 90), Image.Resampling.LANCZOS)
    pixels = image.load()
    for y in range(90):
        for x in range(90):
            if (x - 44.5) ** 2 + (y - 44.5) ** 2 > 45**2:
                pixels[x, y] = (0, 0, 0, 0)
    image.save(ROOT / "assets/icon-90.png")
    header = bytes.fromhex("19100000") + struct.pack("<HHI", 90, 90, 360)
    (ROOT / "icon.bin").write_bytes(header + image.tobytes("raw", "BGRA"))


if __name__ == "__main__":
    main()
