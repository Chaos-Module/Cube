import hashlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import assets  # noqa: E402
import installer  # noqa: E402
import package  # noqa: E402

CONTROL = Path(os.environ.get("CUBECTL", ROOT / "target/debug/cubectl"))
ARCHIVE = ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube"


class Packages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(ARCHIVE) as z:
            cls.entries = {n: z.read(n) for n in z.namelist()}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def inspect(self, entries=None, data=None):
        file = self.root / "package.cube"
        if data is None:
            package.write(file, list((entries or self.entries).items()))
        else:
            file.write_bytes(data)
        return subprocess.run([str(CONTROL), "inspect", str(file)], capture_output=True, text=True)

    def rejected(self, entries, reason):
        result = self.inspect(entries)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)

    def test_good_package_and_atomic_import(self):
        result = self.inspect()
        self.assertEqual(result.returncode, 0, result.stderr)
        dest = self.root / "modules"
        command = [str(CONTROL), "import", str(self.root / "package.cube"), str(dest)]
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (dest / "display-brightness/module.ko").read_bytes(), self.entries["module.ko"]
        )
        self.assertFalse((dest / ".pending-display-brightness").exists())
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual(
            (dest / "display-brightness/manifest.cbm").read_bytes(), self.entries["manifest.cbm"]
        )

    def test_wrong_firmware(self):
        entries = self.entries.copy()
        m = bytearray(entries["manifest.cbm"])
        m[16] ^= 1
        entries["manifest.cbm"] = m
        self.rejected(entries, "Target")

    def test_wrong_abi(self):
        entries = self.entries.copy()
        m = bytearray(entries["manifest.cbm"])
        m[6] = 2
        entries["manifest.cbm"] = m
        self.rejected(entries, "Abi")

    def test_native_payload_hash_is_checked(self):
        entries = self.entries.copy()
        m = bytearray(entries["module.ko"])
        m[-1] ^= 1
        entries["module.ko"] = m
        self.rejected(entries, "Checksum")

    def test_zip_crc_is_checked(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            for k, v in self.entries.items():
                z.writestr(k, v)
        data = bytearray(stream.getvalue())
        name_len = struct.unpack_from("<H", data, 26)[0]
        data[30 + name_len + 80] ^= 1
        result = self.inspect(data=data)
        self.assertNotEqual(result.returncode, 0)

    def test_path_traversal_is_rejected(self):
        entries = self.entries.copy()
        entries["../module.ko"] = entries.pop("module.ko")
        self.rejected(entries, "UnsafeEntry")
        self.assertFalse((self.root.parent / "module.ko").exists())

    def test_duplicate_entry_is_rejected(self):
        file = self.root / "duplicate.cube"
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            package.write(
                file, list(self.entries.items())[:3] + [("module.ko", self.entries["module.ko"])]
            )
        result = self.inspect(data=file.read_bytes())
        self.assertIn("DuplicateEntry", result.stderr)

    def test_compressed_zip_is_explicitly_rejected(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for k, v in self.entries.items():
                z.writestr(k, v)
        result = self.inspect(data=stream.getvalue())
        self.assertIn("UnsupportedCompression", result.stderr)

    def test_square_icon_is_rejected_even_with_matching_hash(self):
        entries = self.entries.copy()
        icon = bytearray(entries["icon.bin"])
        icon[15] = 255
        entries["icon.bin"] = icon
        metadata = bytearray(entries["manifest.cbm"])
        metadata[224:256] = hashlib.sha256(icon).digest()
        entries["manifest.cbm"] = metadata
        self.rejected(entries, "Icon")

    def test_non_native_code_is_rejected(self):
        entries = self.entries.copy()
        module = b"not an executable" + bytes(64)
        entries["module.ko"] = module
        metadata = bytearray(entries["manifest.cbm"])
        metadata[192:224] = hashlib.sha256(module).digest()
        entries["manifest.cbm"] = metadata
        self.rejected(entries, "Elf")

    def test_missing_module_is_rejected(self):
        entries = self.entries.copy()
        entries.pop("module.ko")
        self.rejected(entries, "MissingEntry")

    def test_truncated_and_appended_archives_are_rejected(self):
        original = ARCHIVE.read_bytes()
        self.assertNotEqual(self.inspect(data=original[:-10]).returncode, 0)
        self.assertNotEqual(self.inspect(data=original + b"extra").returncode, 0)

    def test_bad_relocation_target_is_rejected(self):
        entries = self.entries.copy()
        module = bytearray(entries["module.ko"])
        shoff = struct.unpack_from("<I", module, 32)[0]
        count = struct.unpack_from("<H", module, 48)[0]
        for i in range(count):
            section = struct.unpack_from("<10I", module, shoff + i * 40)
            if section[1] == 9 and section[5]:
                struct.pack_into("<I", module, section[4], 0xFFFFFFF0)
                break
        else:
            self.fail("fixture has no relocation")
        entries["module.ko"] = module
        metadata = bytearray(entries["manifest.cbm"])
        metadata[192:224] = hashlib.sha256(module).digest()
        entries["manifest.cbm"] = metadata
        self.rejected(entries, "Relocation")

    def test_unresolved_native_import_is_rejected(self):
        entries = self.entries.copy()
        module = bytearray(entries["module.ko"])
        shoff = struct.unpack_from("<I", module, 32)[0]
        count = struct.unpack_from("<H", module, 48)[0]
        for i in range(count):
            section = struct.unpack_from("<10I", module, shoff + i * 40)
            if section[1] == 2:
                struct.pack_into("<H", module, section[4] + 16 + 14, 0)
                break
        entries["module.ko"] = module
        metadata = bytearray(entries["manifest.cbm"])
        metadata[192:224] = hashlib.sha256(module).digest()
        entries["manifest.cbm"] = metadata
        self.rejected(entries, "UndefinedSymbol")

    def test_installer_resource_roundtrip(self):
        resources = [
            ("main.lua", b"print('native')"),
            ("platform.bin", b"payload"),
            ("icon.bin", assets.icon(96)),
        ]
        result = installer.pack(resources, assets.preview())
        self.assertEqual(
            installer.inspect(result),
            {"_lua/xiaomi-band-10-pro/" + name: data for name, data in resources},
        )


if __name__ == "__main__":
    unittest.main()
