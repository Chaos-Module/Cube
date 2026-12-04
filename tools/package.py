"""Build the CBM1 package profile using only the Python standard library."""

import hashlib
import json
import re
import struct
import zipfile
from pathlib import Path

TARGET = "band10pro-3.101.043"
AP_SHA256 = "519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec"


def metadata(source, module, icon):
    required = {
        "schema",
        "id",
        "name",
        "version",
        "version_code",
        "abi",
        "target",
        "permissions",
        "icon",
        "module",
    }
    if set(source) != required:
        raise ValueError("manifest fields differ from schema 1")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", source["id"]):
        raise ValueError("invalid plugin id")
    if (
        source["schema"] != 1
        or source["abi"] != 1
        or source["target"] != TARGET
        or source["permissions"] != "full"
    ):
        raise ValueError("unsupported target or ABI")
    if source["icon"] != "icon.bin" or source["module"] != "module.ko":
        raise ValueError("nonstandard entry name")
    if type(source["version_code"]) is not int or not 0 < source["version_code"] <= 0xFFFFFFFF:
        raise ValueError("invalid version code")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", source["version"]):
        raise ValueError("invalid version")
    result = bytearray(256)
    result[:4] = b"CBM1"
    struct.pack_into("<HHII", result, 4, 1, 1, source["version_code"], 1)
    result[16:48] = bytes.fromhex(AP_SHA256)
    for offset, size, value in [
        (48, 32, source["id"]),
        (80, 64, source["name"]),
        (144, 16, source["version"]),
        (160, 32, TARGET),
    ]:
        value = value.encode("utf-8")
        if not value or len(value) >= size or any(b < 32 for b in value):
            raise ValueError("manifest string exceeds field")
        result[offset : offset + len(value)] = value
    result[192:224] = hashlib.sha256(module).digest()
    result[224:256] = hashlib.sha256(icon).digest()
    return bytes(result)


def write(path, entries):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)


def build(manifest_path, module_path, icon, path):
    source = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    module = Path(module_path).read_bytes()
    entries = [
        ("manifest.cbm", metadata(source, module, icon)),
        ("icon.bin", icon),
        ("module.ko", module),
        ("manifest.json", (json.dumps(source, ensure_ascii=False, indent=2) + "\n").encode()),
    ]
    write(path, entries)
    return source
