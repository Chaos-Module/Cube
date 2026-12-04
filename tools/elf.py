"""ELF layout normalization and inspection. The executable verifier is cube-core."""

import struct


def sections(data):
    offset = struct.unpack_from("<I", data, 32)[0]
    count, strings = struct.unpack_from("<HH", data, 48)
    raw = [struct.unpack_from("<10I", data, offset + i * 40) for i in range(count)]
    string_start = raw[strings][4]
    out = []
    for i, s in enumerate(raw):
        p = string_start + s[0]
        end = data.index(0, p)
        out.append(
            {
                "name": bytes(data[p:end]).decode("ascii"),
                "header": offset + i * 40,
                "kind": s[1],
                "flags": s[2],
                "address": s[3],
                "offset": s[4],
                "size": s[5],
                "alignment": s[8],
            }
        )
    return out


def normalize(path):
    # NuttX's stock module layout uses contiguous section addresses and writable
    # init_array. Derived from the source cited in THIRD_PARTY_NOTICES.md.
    data = bytearray(path.read_bytes())
    current = 0
    for section in sections(data):
        if section["name"] in (".text", ".rodata", ".data", ".bss") and section["size"]:
            alignment = max(8 if section["name"] == ".rodata" else 4, section["alignment"])
            current = (current + alignment - 1) & -alignment
            struct.pack_into("<I", data, section["header"] + 12, current)
            struct.pack_into("<I", data, section["header"] + 32, alignment)
            current += section["size"]
        if section["kind"] == 14:
            struct.pack_into("<I", data, section["header"] + 8, section["flags"] | 1)
    path.write_bytes(data)
    allocated = [s for s in sections(data) if s["flags"] & 2]
    return {
        "file_bytes": len(data),
        "static_resident_bytes": sum(s["size"] for s in allocated),
        "sections": [{k: s[k] for k in ("name", "size", "address")} for s in allocated],
    }
