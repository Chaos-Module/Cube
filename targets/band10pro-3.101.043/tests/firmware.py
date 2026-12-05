"""Check .043 UI and heap ABI against the hash-pinned AP instructions."""

import argparse
import hashlib
import struct
import zipfile
from pathlib import Path

SHA256 = "519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec"
# Instruction addresses independently checked in the hash-pinned AP. These are
# manager wrappers, not a reflection of Cube's callback assignments.
LOADS = {
    "foreground_data": (0x0CA6A92C, 0x54),
    "start": (0x0CA6B0CA, 0x58),
    "pause": (0x0CA6BE5E, 0x5C),
    "stop": (0x0CA6A8C6, 0x60),
    "ui_destroy": (0x0CA6ABDE, 0x64),
}

THUNKS = {
    0x0CAC0A38: 0x1C077991,  # native text area class factory
    0x0CAC0E78: 0x1C0780AD,  # native text area set text (not add_text)
    0x0CAC1120: 0x1C077A15,  # codepoint cursor setter
    0x0C588BF8: 0x1C06F15D,  # long mode: 0 wrap, 3 circular
    0x0C5880E8: 0x1C02A369,  # height
    0x0C588090: 0x1C02C761,  # layout
    0x0C588768: 0x1C02A565,  # int32 coords[4]
    0x0C5881E0: 0x1C028BB5,  # base object factory
    0x0C5891B0: 0x1C028C85,  # clear flags
    0x0C588960: 0x1C028BD9,  # add flags
    0x0CAC0BB0: 0x002BD925,  # generic style setter, copied SRAM code
    0x0C5884C8: 0x1C02CBE9,  # scroll direction
    0x0C588F30: 0x1C06E27D,  # label class factory
    0x0CAC0460: 0x1C02D861,  # scroll_by_bounded, dx and dy
    0x0CAC0948: 0x1C02DFED,  # horizontal scroll_to used by the Lua wrapper
}


def verify(data):
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("unsupported firmware AP")
    for name, (address, expected) in LOADS.items():
        opcode = struct.unpack_from("<H", data, address - 0x0C0C0000)[0]
        if opcode & 0xF800 != 0x6800 or ((opcode >> 6) & 31) * 4 != expected:
            raise ValueError(f"firmware {name} callback load differs")
    for address, target in THUNKS.items():
        offset = address - 0x0C0C0000
        if (
            data[offset : offset + 4] != bytes.fromhex("5ff800f0")
            or struct.unpack_from("<I", data, offset + 4)[0] != target
        ):
            raise ValueError(f"keyboard thunk differs at {address:#x}")
    # Runtime VMA -> flash source mapping from exact startup copy.
    cursor_get = 0x1C07841A - 0x1C000000 + 0x4D440
    if struct.unpack_from("<H", data, cursor_get)[0] != 0x6D40:  # ldr r0,[r0,#0x54]
        raise ValueError("native text-area cursor ABI differs")
    # Both lifecycle callbacks read the same global request-data cell. It is
    # not a per-activity route snapshot that survives a return or recreation.
    for literal in (0x0CA6B028, 0x0CA6A984):
        if struct.unpack_from("<I", data, literal - 0x0C0C0000)[0] != 0x2013EDFC:
            raise ValueError("native shared navigation-data pointer differs")
    # Lua scroll_by_bounded takes positional dx, dy, anim. The scroll_to table
    # wrapper routes y through its horizontal entry; do not use it for logs.
    for offset, key, function in (
        (0xD00D20, 0x2CCBA488, 0x0CAAB2E9),
        (0xD00D78, 0x2CCBA51C, 0x0CAAB02D),
        (0xD01098, 0x2CCBA7C4, 0x0CAA96A1),
    ):
        if struct.unpack_from("<II", data, offset) != (key, function):
            raise ValueError("Lua scroll/image binding differs")
    # Independent vendor layout evidence, not a copy of Cube's size constant:
    # the real label factory loads this class; its two defaults mean CONTENT.
    label_class_literal = 0x1C06E294 - 0x1C000000 + 0x4D440
    if struct.unpack_from("<I", data, label_class_literal)[0] != 0x2CCE6880:
        raise ValueError("native label class pointer differs")
    label_size_defaults = 0x0CCE6898 - 0x0C0C0000
    if struct.unpack_from("<II", data, label_size_defaults) != (0x200007D1, 0x200007D1):
        raise ValueError("vendor CONTENT size ABI differs")
    # mallinfo(out) passes the selected heap in r1 and returns out in r0;
    # malloc(bytes) passes the same heap in r0 and the size in r1.
    for literal in (0x0C1F9020, 0x0C1F9060):
        if struct.unpack_from("<I", data, literal - 0x0C0C0000)[0] != 0x200F4C28:
            raise ValueError("native heap selection differs")
    for address, expected in (
        (0x0C1F900C, "98b50446034b00af1968fff707f8204698bd00bf"),
        (0x0C1F903C, "98b5084b014600af1868fff79ff8044608b1204698bdebf7"),
        # Collector: free bytes at word 5, largest block at word 3.
        (0x0C1F7F80, "4c684a6901341a444a614c604068ca68904288bfcb60f8bd"),
        # Output copy is 4 + 3 words (28 bytes), not a host libc mallinfo.
        (0x0C1F8086, "b646bc46bce80f00aee80f009ce807008ee80700"),
    ):
        offset = address - 0x0C0C0000
        if data[offset : offset + len(expected) // 2] != bytes.fromhex(expected):
            raise ValueError(f"native heap ABI differs at {address:#x}")
    return {name: offset // 4 for name, (_, offset) in LOADS.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    with (
        zipfile.ZipFile(args.firmware)
        if zipfile.is_zipfile(args.firmware)
        else args.firmware.open("rb") as source
    ):
        data = source.read("vela_ap.bin") if isinstance(source, zipfile.ZipFile) else source.read()
    print(verify(data))
