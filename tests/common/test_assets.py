"""Brand artwork keeps its white cut-out when rasterized into device assets."""

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import assets  # noqa: E402


class BrandAssets(unittest.TestCase):
    def test_logo_preserves_white_circle_and_evenodd_cutout(self):
        image = assets.logo(100)
        self.assertEqual(image.size, (100, 100))
        self.assertEqual(image.getpixel((0, 0))[3], 0)
        for point in ((50, 5), (45, 55), (48, 50)):
            self.assertEqual(image.getpixel(point), (255, 255, 255, 255))
        self.assertNotEqual(image.getpixel((25, 50))[:3], (255, 255, 255))
        self.assertNotEqual(image.getpixel((70, 50))[:3], (255, 255, 255))

    def test_device_icon_preserves_artwork_and_circular_alpha(self):
        image = assets.logo(96)
        icon = assets.icon(96)
        self.assertEqual(icon[:4], bytes((0x19, 0x10, 0, 0)))
        self.assertEqual(struct.unpack_from("<HHI", icon, 4), (96, 96, 384))
        self.assertEqual(len(icon), 12 + 96 * 96 * 4)
        for x, y in ((43, 53), (24, 48), (67, 48)):
            r, g, b, a = image.getpixel((x, y))
            offset = 12 + (y * 96 + x) * 4
            self.assertEqual(icon[offset : offset + 4], bytes((b, g, r, a)))
        self.assertEqual(icon[15], 0)


if __name__ == "__main__":
    unittest.main()
