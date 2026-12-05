"""Load one exact firmware target and its device-family defaults."""

from dataclasses import dataclass
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def merge(defaults, overrides):
    result = dict(defaults)
    for key, value in overrides.items():
        result[key] = (
            merge(result[key], value)
            if isinstance(value, dict) and isinstance(result.get(key), dict)
            else value
        )
    return result


@dataclass(frozen=True)
class Target:
    root: Path
    directory: Path
    data: dict

    @property
    def id(self):
        return self.data["id"]

    def path(self, value):
        path = (self.root / value).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"target path escapes repository: {value}")
        return path

    def module(self, value, name):
        spec = importlib.util.spec_from_file_location(name, self.path(value))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    def firmware(self, path):
        data = Path(path).read_bytes()
        identity = self.data["firmware"]
        if zipfile.is_zipfile(path):
            if hashlib.sha256(data).hexdigest() != identity["ota_sha256"]:
                raise ValueError("full firmware package SHA-256 differs from the selected target")
            with zipfile.ZipFile(path) as archive:
                data = archive.read(identity["ota_member"])
        if (
            len(data) != identity["ap_size"]
            or hashlib.sha256(data).hexdigest() != identity["ap_sha256"]
        ):
            raise ValueError("AP identity does not match the selected target")
        return data

    def rust_identity(self):
        digest = list(bytes.fromhex(self.data["firmware"]["ap_sha256"]))
        return f"cube_core::Target {{ id: {json.dumps(self.id)}, ap_sha256: {digest!r} }}"


def load_target(identifier=None, root=ROOT):
    root = Path(root).resolve()
    if identifier is None:
        identifier = tomllib.loads((root / "targets/registry.toml").read_text())["default"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,30}", identifier):
        raise ValueError(f"invalid target id: {identifier}")
    directory = root / "targets" / identifier
    manifest = directory / "target.toml"
    if not manifest.is_file():
        raise ValueError(f"unknown target: {identifier}")
    data = tomllib.loads(manifest.read_text())
    if data.get("schema") != 1 or data.get("id") != identifier:
        raise ValueError(f"target manifest identity differs: {identifier}")
    if not {"ap_sha256", "ap_size", "ap_base"}.issubset(data.get("firmware", {})):
        raise ValueError(f"exact firmware identity must be declared by target {identifier}")
    family = data["family"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", family):
        raise ValueError(f"invalid family: {family}")
    defaults = tomllib.loads((root / "targets/_families" / f"{family}.toml").read_text())
    target = Target(root, directory, merge(defaults, data))
    digest = target.data["firmware"]["ap_sha256"]
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("target AP SHA-256 must contain 64 lowercase hex digits")
    for key in ("port", "bindings", "signatures", "fingerprints"):
        if not target.path(target.data[key]).is_file():
            raise ValueError(f"target {identifier} is missing {key}")
    for section, key in (
        ("build", "builder"),
        ("installer", "builder"),
        ("tests", "driver"),
        ("tests", "firmware_check"),
    ):
        if not target.path(target.data[section][key]).is_file():
            raise ValueError(f"target {identifier} is missing {section}.{key}")
    return target


def list_targets(root=ROOT):
    return [
        load_target(p.parent.name, root)
        for p in sorted((Path(root) / "targets").glob("*/target.toml"))
    ]


def matrix_for(targets):
    return {
        "include": [
            {
                "target": target.id,
                "firmware_url": target.data["firmware"]["url"],
                "rust_target": target.data["build"]["rust_target"],
            }
            for target in targets
        ]
    }
