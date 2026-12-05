"""Installer compatibility regressions for the .043 Lua watchface profile."""

from pathlib import Path
import re
import json
import sys
import tomllib
import unittest
import os

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from buildlib.targets import load_target  # noqa: E402

TARGET = load_target(os.environ.get("CUBE_TEST_TARGET"))
sys.path.insert(0, str(ROOT / "tools"))
import assets  # noqa: E402
import installer  # noqa: E402


class WatchfaceContainer(unittest.TestCase):
    def test_selected_lua_directory_is_enforced_during_round_trip(self):
        prefix = "_lua/fixture-device/"
        packed = installer.pack(self.resources, assets.preview(), resource_prefix=prefix)
        entries = installer.inspect(packed, resource_prefix=prefix)
        self.assertEqual(entries[prefix + "main.lua"], b"print('native')")
        with self.assertRaisesRegex(ValueError, "outside the device Lua directory"):
            installer.inspect(packed)
        with self.assertRaisesRegex(ValueError, "invalid device Lua directory"):
            installer.pack(self.resources, assets.preview(), resource_prefix="_lua/../")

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
            ROOT
            / "dist"
            / TARGET.id
            / TARGET.data["installer"]["filename"].format(
                firmware=TARGET.data["version"], version=version
            )
        )
        packed = artifact.read_bytes()
        # The numeric ID check is independent of this project's container reader.
        self.assertIsNotNone(re.fullmatch(rb"[0-9]{12}", packed[0x28:0x34]))
        prefix = TARGET.data["installer"]["resource_prefix"]
        entries = installer.inspect(packed, resource_prefix=prefix)
        self.assertEqual(
            entries[prefix + "main.lua"],
            TARGET.path(TARGET.data["installer"]["script"]).read_bytes(),
        )
        self.assertEqual(
            entries[prefix + "platform.bin"],
            (
                artifact.parent
                / json.loads((artifact.parent / "build-report.json").read_text())["artifacts"][
                    "platform"
                ]
            ).read_bytes(),
        )
        self.assertEqual(entries[prefix + "icon.bin"], assets.icon(96))
        self.assertEqual(entries[prefix + "logo.bin"], assets.icon(64))


if __name__ == "__main__":
    unittest.main()
