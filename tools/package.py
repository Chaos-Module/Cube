"""Build the CBM1 package profile using only the Python standard library."""

import hashlib
import json
import re
import struct
import zipfile
from pathlib import Path
from buildlib.targets import load_target

MAX_PACKAGE = 4 * 1024 * 1024
RESERVED_IDS = {"modules", "plugin", "archive"}


def metadata(source, module, icon, resources=(), *, target=None):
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
    target = target or load_target(source["target"])
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", source["id"]) or source["id"] in RESERVED_IDS:
        raise ValueError("invalid plugin id")
    if (
        source["schema"] != 1
        or source["abi"] != 1
        or source["target"] != target.id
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
    result[16:48] = bytes.fromhex(target.data["firmware"]["ap_sha256"])
    for offset, size, value in [
        (48, 32, source["id"]),
        (80, 64, source["name"]),
        (144, 16, source["version"]),
        (160, 32, target.id),
    ]:
        value = value.encode("utf-8")
        if not value or len(value) >= size or any(b < 32 for b in value):
            raise ValueError("manifest string exceeds field")
        result[offset : offset + len(value)] = value
    result[192:224] = hashlib.sha256(module).digest()
    result[224:256] = hashlib.sha256(icon).digest()
    if resources:
        digest = hashlib.sha256()
        for name, data in resources:
            name = name.encode("utf-8")
            digest.update(struct.pack("<H", len(name)))
            digest.update(name)
            digest.update(struct.pack("<I", len(data)))
            digest.update(data)
        result.extend(digest.digest())
    return bytes(result)


def resource_entries(directory):
    """Collect only the conventional resources/ tree, including empty dirs."""
    root = Path(directory) / "resources"
    if root.is_symlink():
        raise ValueError("resource symlinks are unsupported")
    if not root.exists():
        return []
    if not root.is_dir():
        raise ValueError("resources must be a directory")
    paths = [root, *root.rglob("*")]
    entries = []
    size = 22
    for item in paths:
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("resource symlinks and special files are unsupported")
        relative = item.relative_to(root.parent).as_posix()
        name = relative + ("/" if item.is_dir() else "")
        if (
            len(name.encode("utf-8")) > 128
            or len(relative.split("/")) > 9
            or any(
                part in {"", ".", ".."}
                or any(
                    c.isspace() or c in "\\:" or ord(c) < 32 or 127 <= ord(c) < 160 for c in part
                )
                for part in relative.split("/")
            )
        ):
            raise ValueError("unsafe or overlong resource path")
        size += 76 + 2 * len(name.encode("utf-8")) + (0 if item.is_dir() else item.stat().st_size)
        if size > MAX_PACKAGE:
            raise ValueError("package exceeds 4 MiB")
        entries.append((name, b"" if item.is_dir() else item.read_bytes()))
    entries.sort(key=lambda entry: tuple(entry[0].rstrip("/").encode().split(b"/")))
    return entries


def write(path, entries):
    # Account for both ZIP headers and names, not just the unpacked payload.
    if (
        len(entries) > 65535
        or 22 + sum(76 + 2 * len(name.encode("utf-8")) + len(data) for name, data in entries)
        > MAX_PACKAGE
    ):
        raise ValueError("package exceeds 4 MiB including ZIP overhead")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = 3
            info.external_attr = (0o40755 << 16 | 0x10) if name.endswith("/") else 0o100644 << 16
            archive.writestr(info, data)


def build(manifest_path, module_path, icon, path, *, target=None):
    source = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    module = Path(module_path).read_bytes()
    resources = resource_entries(Path(manifest_path).parent)
    entries = [
        ("manifest.cbm", metadata(source, module, icon, resources, target=target)),
        ("icon.bin", icon),
        ("module.ko", module),
        ("manifest.json", (json.dumps(source, ensure_ascii=False, indent=2) + "\n").encode()),
    ]
    write(path, entries + resources)
    return source
