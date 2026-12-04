"""User-provided Cube SVG and procedural feature assets."""

import struct
import io
import tomllib
from pathlib import Path
import resvg_py
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]


def logo(size):
    return Image.open(
        io.BytesIO(
            resvg_py.svg_to_bytes(
                svg_path=str(ROOT / "assets/cube.svg"),
                width=size,
                height=size,
                skip_system_fonts=True,
            )
        )
    ).convert("RGBA")


def icon(size=90, kind="platform"):
    if kind == "platform":
        rgba = logo(size)
        pixels = bytearray()
        for y in range(size):
            for x in range(size):
                r, g, b, a = rgba.getpixel((x, y))
                if (2 * x - (size - 1)) ** 2 + (2 * y - (size - 1)) ** 2 > size * size:
                    a = 0
                pixels += bytes((b, g, r, a))
        return bytes((0x19, 0x10, 0, 0)) + struct.pack("<HHI", size, size, size * 4) + pixels
    if kind != "brightness":
        raise ValueError("unknown asset kind")
    pixels = bytearray()
    for y in range(size):
        for x in range(size):
            dx = 2 * x - (size - 1)
            dy = 2 * y - (size - 1)
            outside = dx * dx + dy * dy > size * size
            r, g, b, a = 49, 116, 242, 0 if outside else 255
            if kind == "brightness":
                radius = (dx * dx + dy * dy) ** 0.5
                if radius < size * 0.27 or (
                    size * 0.36 < radius < size * 0.49
                    and (
                        abs(dx) < size * 0.055
                        or abs(dy) < size * 0.055
                        or abs(abs(dx) - abs(dy)) < size * 0.06
                    )
                ):
                    r, g, b = 255, 255, 255
            pixels += bytes((b, g, r, a))
    return bytes((0x19, 0x10, 0, 0)) + struct.pack("<HHI", size, size, size * 4) + pixels


def rle(data):
    output = bytearray()
    i = 0
    while i < len(data):
        j = i + 1
        while j < len(data) and data[j] == data[i] and j - i < 127:
            j += 1
        if j - i >= 3:
            output += bytes((j - i, data[i]))
            i = j
        else:
            start = i
            i += 1
            while i < len(data) and i - start < 127:
                if i + 2 < len(data) and data[i] == data[i + 1] == data[i + 2]:
                    break
                i += 1
            output.append(0x80 | (i - start))
            output += data[start:i]
    return output


def preview_image():
    w, h = 336, 480
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    canvas.alpha_composite(logo(64), (136, 28))
    draw = ImageDraw.Draw(canvas)
    version = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]

    def text(value, center, size, color="white"):
        # Pillow's bundled ASCII font keeps the catalog thumbnail independent
        # of host font packages. The on-device interface uses MiSans Chinese.
        draw.text(center, value, font=ImageFont.load_default(size=size), fill=color, anchor="mm")

    text("Cube", (168, 114), 28)
    draw.rounded_rectangle((124, 136, 212, 162), radius=13, outline="#282828")
    text("v" + version, (168, 149), 16, "#d4d4d4")
    text("10 Pro | 3.101.043", (168, 184), 16, "#a0a0a0")
    text("LOG", (57, 218), 14, "#a0a0a0")
    draw.rounded_rectangle((248, 198, 312, 238), radius=12, outline="#282828")
    text("Clear", (280, 218), 12, "#c4c4c4")
    draw.rounded_rectangle((24, 242, 312, 362), radius=16, outline="#282828")
    draw.text(
        (37, 257), "01  Ready to register", font=ImageFont.load_default(size=16), fill="white"
    )
    draw.rounded_rectangle((36, 376, 300, 432), radius=20, fill="#9050e9")
    text("Register", (168, 404), 22)
    text("Tap to get started", (168, 450), 14, "#a0a0a0")
    return canvas


def preview():
    w, h = 336, 480
    canvas = preview_image()
    indexed = canvas.convert("RGB").quantize(colors=256)
    rgb = indexed.getpalette()
    palette = bytes(
        c for i in range(256) for c in (rgb[i * 3 + 2], rgb[i * 3 + 1], rgb[i * 3], 255)
    )
    image = indexed.tobytes()
    raw = palette + image
    stream = struct.pack("<II", 0x5AA521E0, 1 | (len(raw) << 4)) + rle(raw)
    return struct.pack("<BBHHHI", 0x10, 4, 0, w, h, len(stream)) + stream
