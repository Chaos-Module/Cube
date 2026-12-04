"""Installer compatibility regressions for the .043 Lua watchface profile."""

from pathlib import Path
import re
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import assets  # noqa: E402
import installer  # noqa: E402


class WatchfaceContainer(unittest.TestCase):
    def setUp(self):
        self.resources = [
            ("main.lua", b"print('native')"),
            ("platform.bin", b"native-module"),
            ("icon.bin", assets.icon(96)),
        ]

    def test_watchface_id_is_twelve_ascii_decimal_digits(self):
        packed = installer.pack(self.resources, assets.preview())
        self.assertRegex(packed[0x28:0x34], rb"^[0-9]{12}$")

    def test_pack_rejects_non_decimal_and_malformed_ids(self):
        for identifier in [
            b"CUBE00000001",
            b"123",
            b"1234567890123",
            b"12345678901\0",
            b"12345678901-",
        ]:
            with (
                self.subTest(identifier=identifier),
                self.assertRaisesRegex(ValueError, "12 ASCII decimal digits"),
            ):
                installer.pack(self.resources, assets.preview(), watchface_id=identifier)

    def test_existing_bad_id_is_rejected_by_inspection(self):
        packed = bytearray(installer.pack(self.resources, assets.preview()))
        packed[0x28:0x34] = b"CUBE00000001"
        with self.assertRaisesRegex(ValueError, "12 ASCII decimal digits"):
            installer.inspect(packed)

    def test_decimal_identifier_preserves_leading_zeroes(self):
        packed = installer.pack(self.resources, assets.preview(), watchface_id=b"000000000031")
        self.assertEqual(packed[0x28:0x34], b"000000000031")

    def test_resources_use_the_device_lua_directory(self):
        entries = installer.inspect(installer.pack(self.resources, assets.preview()))
        self.assertEqual(
            set(entries),
            {
                "_lua/xiaomi-band-10-pro/main.lua",
                "_lua/xiaomi-band-10-pro/platform.bin",
                "_lua/xiaomi-band-10-pro/icon.bin",
            },
        )

    def test_built_artifact_resolves_entrypoint_and_payloads(self):
        version = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"][
            "version"
        ]
        artifact = (
            ROOT / "dist/band10pro-3.101.043" / f"cube-installer-10pro-3.101.043-v{version}.bin"
        )
        packed = artifact.read_bytes()
        # The numeric ID check is independent of this project's container reader.
        self.assertIsNotNone(re.fullmatch(rb"[0-9]{12}", packed[0x28:0x34]))
        entries = installer.inspect(packed)
        self.assertEqual(
            entries["_lua/xiaomi-band-10-pro/main.lua"], (ROOT / "installer/main.lua").read_bytes()
        )
        self.assertEqual(
            entries["_lua/xiaomi-band-10-pro/platform.bin"],
            (artifact.parent / "platform.ko").read_bytes(),
        )
        self.assertEqual(entries["_lua/xiaomi-band-10-pro/icon.bin"], assets.icon(96))
        self.assertEqual(entries["_lua/xiaomi-band-10-pro/logo.bin"], assets.icon(64))


if __name__ == "__main__":
    unittest.main()
