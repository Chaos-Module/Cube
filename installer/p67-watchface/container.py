# SPDX-License-Identifier: AGPL-3.0-only
"""Vela p67 Lua watchface container, adapted as cited in THIRD_PARTY_NOTICES.md."""

import re
import struct

WATCHFACE_ID = b"980010430001"
LUA_RESOURCE_PREFIX = "_lua/xiaomi-band-10-pro/"


def validate_watchface_id(identifier):
    if not isinstance(identifier, bytes) or re.fullmatch(rb"[0-9]{12}", identifier) is None:
        raise ValueError("watchface ID must be exactly 12 ASCII decimal digits")
    return identifier


def validate_resource_prefix(prefix):
    if re.fullmatch(r"_lua/[A-Za-z0-9_-]+/", prefix) is None:
        raise ValueError("invalid device Lua directory")
    return prefix


def pack(
    files,
    preview,
    title="Cube 注入器",
    version=0x00000100,
    *,
    watchface_id=WATCHFACE_ID,
    resource_prefix=LUA_RESOURCE_PREFIX,
):
    validate_watchface_id(watchface_id)
    validate_resource_prefix(resource_prefix)
    if not files or files[0][0] != "main.lua":
        raise ValueError("the first resource must be main.lua")
    if len({name for name, _ in files}) != len(files):
        raise ValueError("duplicate Lua resource")
    count = len(files)
    props = 0x158 + 16 * count
    thumb = props + 16
    cursor = thumb + len(preview)
    blocks = []
    for name, data in files:
        if re.fullmatch(r"[A-Za-z0-9_.-]+", name) is None or name in (".", ".."):
            raise ValueError("Lua resource must be a relative file name")
        name = (resource_prefix + name).encode("ascii")
        if len(name) > 255 or len(data) > 0xFFFFFF:
            raise ValueError("resource exceeds container limits")
        block = struct.pack("<I", len(data) | (len(name) << 24)) + bytes(16) + name + data
        blocks.append((cursor, block))
        cursor += len(block)
    out = bytearray(cursor)
    struct.pack_into("<II", out, 0, 0x1234A55A, version)
    struct.pack_into("<II", out, 0x10, 0x800, 0x10000)
    struct.pack_into("<H", out, 0x1C, 1)
    struct.pack_into("<I", out, 0x20, thumb)
    out[0x28:0x34] = watchface_id
    name = title.encode("utf-8")
    if len(name) > 59:
        raise ValueError("title too long")
    out[0x68 : 0x68 + len(name)] = name
    out[0x100 : 0x100 + len(name)] = name
    pairs = (
        [(0x80000000, thumb), (1, 0x148)] + [(0, 0x158)] * 4 + [(count, 0x158)] + [(0, props)] * 4
    )
    for i, pair in enumerate(pairs):
        struct.pack_into("<II", out, 0xA8 + i * 8, *pair)

    def record(index, kind, offset, length):
        return struct.pack("<HBBIII", index, 0, kind, 0, offset, length)

    out[0x148:0x158] = record(0, 0, props, 16)
    for i, (offset, block) in enumerate(blocks):
        out[0x158 + i * 16 : 0x168 + i * 16] = record(i, 5, offset, len(block))
        out[offset : offset + len(block)] = block
    out[props : props + 16] = record(0, 5, 0, 0)
    out[thumb : thumb + len(preview)] = preview
    return bytes(out)


def inspect(data, *, resource_prefix=LUA_RESOURCE_PREFIX):
    validate_resource_prefix(resource_prefix)
    if len(data) < 0x178 or struct.unpack_from("<I", data)[0] != 0x1234A55A:
        raise ValueError("bad container")
    validate_watchface_id(bytes(data[0x28:0x34]))
    n, table = struct.unpack_from("<II", data, 0xD8)
    if not 1 <= n <= 255 or table != 0x158 or table + n * 16 > len(data):
        raise ValueError("invalid resource table")
    entries = {}
    for i in range(n):
        offset, length = struct.unpack_from("<II", data, table + i * 16 + 8)
        if offset + length > len(data):
            raise ValueError("truncated resource")
        packed = struct.unpack_from("<I", data, offset)[0]
        name_len = packed >> 24
        size = packed & 0xFFFFFF
        name = data[offset + 20 : offset + 20 + name_len].decode("ascii")
        if not name.startswith(resource_prefix):
            raise ValueError("resource is outside the device Lua directory")
        relative = name[len(resource_prefix) :]
        if re.fullmatch(r"[A-Za-z0-9_.-]+", relative) is None or relative in (".", ".."):
            raise ValueError("invalid Lua resource name")
        if i == 0 and relative != "main.lua":
            raise ValueError("the first Lua resource is not main.lua")
        if 20 + name_len + size != length or name in entries:
            raise ValueError("invalid resource")
        entries[name] = data[offset + 20 + name_len : offset + length]
    return entries
