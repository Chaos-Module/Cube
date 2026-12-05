"""Target isolation and exact-image checks, using synthetic targets only in temp directories."""

import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from buildlib.context import BuildContext  # noqa: E402
from buildlib.targets import list_targets, load_target  # noqa: E402
import package  # noqa: E402


class Targets(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        source = load_target()
        paths = [
            "targets/registry.toml",
            f"targets/_families/{source.data['family']}.toml",
            f"targets/{source.id}/target.toml",
            source.data["port"],
            source.data["bindings"],
            source.data["signatures"],
            source.data["fingerprints"],
        ]
        paths += [
            source.data[section][key]
            for section, key in (
                ("build", "builder"),
                ("installer", "builder"),
                ("installer", "script"),
                ("tests", "driver"),
                ("tests", "firmware_check"),
            )
        ]
        for name in paths:
            destination = self.root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        self.target = load_target(root=self.root)

    def test_unknown_target_never_falls_back(self):
        with self.assertRaisesRegex(ValueError, "unknown target"):
            load_target("unregistered-firmware", self.root)
        self.assertEqual([t.id for t in list_targets(self.root)], [self.target.id])

    def test_firmware_override_keeps_family_steps_and_isolates_paths(self):
        source = self.target.directory
        destination = source.parent / "fixture-other-firmware"
        shutil.copytree(source, destination)
        manifest = destination / "target.toml"
        text = manifest.read_text().replace(
            f'id = "{self.target.id}"', 'id = "fixture-other-firmware"'
        )
        text += '\n[installer]\nfilename = "alternate-install.pkg"\n'
        manifest.write_text(text)
        other = load_target(destination.name, self.root)
        self.assertEqual(other.data["installer"]["filename"], "alternate-install.pkg")
        self.assertEqual(
            other.data["installer"]["builder"], self.target.data["installer"]["builder"]
        )
        self.assertEqual(other.data["build"], self.target.data["build"])
        first = BuildContext(self.target, Path("unused"))
        second = BuildContext(other, Path("unused"))
        self.assertNotEqual(first.work, second.work)
        self.assertNotEqual(first.output, second.output)
        self.assertNotIn("alternate-install.pkg", self.target.data["installer"]["filename"])

    def test_ap_and_ota_must_both_match_selected_identity(self):
        image = b"synthetic firmware image"
        identity = self.target.data["firmware"]
        identity["ap_size"] = len(image)
        identity["ap_sha256"] = hashlib.sha256(image).hexdigest()
        path = self.root / "image.bin"
        path.write_bytes(image)
        self.assertEqual(self.target.firmware(path), image)
        path.write_bytes(b"X" * len(image))
        with self.assertRaisesRegex(ValueError, "AP identity"):
            self.target.firmware(path)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(identity["ota_member"], image)
        with self.assertRaisesRegex(ValueError, "full firmware"):
            self.target.firmware(path)
        identity["ota_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(self.target.firmware(path), image)

    def test_packager_uses_selected_target_and_rejects_mismatch(self):
        source = {
            "schema": 1,
            "id": "fixture",
            "name": "Fixture",
            "version": "1.0.0",
            "version_code": 1,
            "abi": 1,
            "target": self.target.id,
            "permissions": "full",
            "icon": "icon.bin",
            "module": "module.ko",
        }
        metadata = package.metadata(source, b"module", b"icon", target=self.target)
        self.assertEqual(metadata[16:48], bytes.fromhex(self.target.data["firmware"]["ap_sha256"]))
        self.assertEqual(metadata[160:192].rstrip(b"\0"), self.target.id.encode())
        source["target"] = "different-target"
        with self.assertRaisesRegex(ValueError, "unsupported target"):
            package.metadata(source, b"module", b"icon", target=self.target)

    def test_invalid_target_config_is_not_silently_omitted(self):
        manifest = self.target.directory / "target.toml"
        manifest.write_text(manifest.read_text().replace("schema = 1", "schema = 99"))
        with self.assertRaisesRegex(ValueError, "manifest identity"):
            list_targets(self.root)

    def test_firmware_identity_cannot_be_inherited_from_family(self):
        manifest = self.target.directory / "target.toml"
        manifest.write_text(manifest.read_text().replace("[firmware]", "[not_firmware]"))
        with self.assertRaisesRegex(ValueError, "must be declared by target"):
            load_target(self.target.id, self.root)

    def test_target_can_select_an_independent_injection_strategy(self):
        strategy = self.root / "installer/fixture-native/build.py"
        strategy.parent.mkdir(parents=True)
        strategy.write_text("""def build(context, platform):
    output = context.output / "native.install"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"NATIVE" + platform.read_bytes())
    return {"installer": output}
""")
        manifest = self.target.directory / "target.toml"
        manifest.write_text(
            manifest.read_text() + '\n[installer]\nbuilder = "installer/fixture-native/build.py"\n'
        )
        family = self.root / "targets/_families" / f"{self.target.data['family']}.toml"
        family.write_text(
            "\n".join(
                line for line in family.read_text().splitlines() if not line.startswith("script =")
            )
        )
        target = load_target(self.target.id, self.root)
        self.assertNotIn("script", target.data["installer"])
        context = BuildContext(target, Path("unused"))
        platform = self.root / "platform.native"
        platform.write_bytes(b"code")
        output = context.adapter("installer").build(context, platform)["installer"]
        self.assertEqual(output.name, "native.install")
        self.assertEqual(output.read_bytes(), b"NATIVEcode")


if __name__ == "__main__":
    unittest.main()
