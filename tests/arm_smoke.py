#!/usr/bin/env python3
"""Execute the actual ARM platform/plugin with mocked .043 firmware APIs.
This is an ARM integration test, not firmware emulation or device validation.
"""

import argparse
import hashlib
import io
import json
import struct
import tomllib
import zipfile
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
)

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["workspace"]["package"]["version"]
MAJOR, MINOR, PATCH = map(int, VERSION.split("."))
BUILD_VERSION = (MAJOR << 16) | (MINOR << 8) | PATCH
PLUGIN_METADATA = json.loads((ROOT / "plugins/brightness/manifest.json").read_text())
PLUGIN_VERSION = PLUGIN_METADATA["version"]
PLUGIN_VERSION_CODE = PLUGIN_METADATA["version_code"]
PLUGIN_VERSION_PREFIX, plugin_patch = PLUGIN_VERSION.rsplit(".", 1)
PLUGIN_VERSION_PATCH = int(plugin_patch)
UPDATED_PLUGIN_VERSION = f"{PLUGIN_VERSION_PREFIX}.{PLUGIN_VERSION_PATCH + 1}"
R = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
STOP = 0x20000100
TRAP = 0x20000200


def signed(n, bits=32):
    return n - (1 << bits) if n & (1 << (bits - 1)) else n


class Machine:
    def __init__(self, firmware):
        self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.cpu.mem_map(0x20000000, 0x08000000)
        self.cpu.mem_map(0x0C0C0000, 0x01000000)
        self.cpu.mem_write(0x0C0C0000, firmware)
        self.cpu.mem_map(0x1C000000, 0x00100000)
        self.cpu.mem_write(0x1C000000, firmware[0x4D440:0xCD940])
        # Read the real vendor label-class defaults, independently of Cube.
        label_class = struct.unpack_from("<I", firmware, 0xBB6D4)[0]
        defaults = label_class - 0x20000000 - 0x0C0C0000 + 24
        width_default, self.content_size = struct.unpack_from("<II", firmware, defaults)
        assert width_default == self.content_size
        self.heap = 0x20800000
        self.files = {}
        self.dirs = {"/", "/data"}
        self.fds = {}
        self.nextfd = 3
        self.handles = {}
        self.objects = {}
        self.events = {}
        self.frames = []
        self.navigation = []
        self.stack = []
        self.retired = []
        self.fail_open = set()
        self.fail_rename = set()
        self.fail_remove = set()
        self.fail_remove_once = set()
        self.directory_opens = []
        self.render_count = 0
        self.dispatching = False
        self.keep_pages = set()
        self.cached_pages = {}
        self.operations = 0
        self.timer = 0
        self.pages = []
        self.loaded = 0
        self.plugin_symbols = []
        self.module_names = []
        self.patch_plugin = {}
        self.intermediate_resume = False
        self.early_cached_resume = False
        self.return_data = "saved"
        self.recreate_parent_descriptor = False
        self.last_request_data = 0
        self.transition_frames = []
        self.entry_frames = []
        self.pending_frames = 0
        self.in_transition = False
        self.transition_work = []
        self.api_calls = []
        self.timer_period = 0
        self.label_line_height = 32
        self.label_char_width = 16
        self.brightness = []
        self.power = []
        self.stopped = False
        self.late_teardown = True
        self.api = {
            0x0C1AFF60: self.register_driver,
            0x0CA69934: self.app_lookup,
            0x0CA6A30C: self.app_install,
            0x0C513A44: lambda a: 0,
            0x0C587ED0: self.timer_create,
            0x0CA6CF4C: lambda a: self.stack[-1][1] if self.stack else 0,
            0x0CA6C358: self.page_goto,
            0x0CA76FB4: self.page_back,
            0x0CA67244: self.content,
            0x0C5893C0: lambda a: 0,
            0x0C4CA6C4: self.title,
            0x0C54CA3C: self.row,
            0x0C4C8904: self.row_update,
            0x0C4C8C60: lambda a: self.objects[a[0]].get("control", 0),
            0x0C589188: self.align,
            0x0C588EF0: self.align_to,
            0x0C588628: self.size,
            0x0C5883F0: self.add_event,
            0x0C588210: lambda a: self.events[a[0]]["code"],
            0x0C588310: lambda a: self.events[a[0]]["tag"],
            0x0C588DE8: self.delete,
            0x0C588D58: lambda a: self.object(a[0], "image"),
            0x0C587FA0: self.image_source,
            0x0C5881E0: lambda a: self.object(a[0], "box"),
            0x0C588F30: lambda a: self.object(a[0], "label"),
            0x0C589490: self.label_text,
            0x0C4BF898: lambda a: 0,
            0x0CAC0BB0: self.style,
            0x0C5884C8: lambda a: self.objects[a[0]].update(scroll_dir=a[1]) or 0,
            0x0C5891B0: self.clear_flag,
            0x0C588960: self.add_flag,
            0x0C588CB8: self.background,
            0x0CAC0A38: self.textarea,
            0x0CAC0E78: self.textarea_text,
            0x0CAC1120: self.textarea_cursor,
            0x0C588BF8: lambda a: self.objects[a[0]].update(long_mode=a[1]) or 0,
            0x0C5880E8: self.height,
            0x0C588090: self.layout,
            0x0C588768: self.coords,
            0x0C4C88F8: lambda a: 0,
            0x0C1D0A28: self.open,
            0x0C1B9E48: self.close,
            0x0C1D129C: self.read,
            0x0C1D2640: self.write,
            0x0C1D0524: self.seek,
            0x0C1D2A7C: lambda a: 0,
            0x0C1D05E8: self.mkdir,
            0x0C1D12E8: self.rename,
            0x0C1EABE0: self.remove,
            0x0C1E4528: self.opendir,
            0x0C1E4590: self.readdir,
            0x0C1E4564: self.closedir,
            0x0C203A50: self.insmod,
            0x0CA6F6F8: self.auto,
            0x0CA6F660: self.bright,
            0x0CA6F7D8: lambda a: self.power.append(a[0]) or 0,
        }
        self.cpu.hook_add(UC_HOOK_CODE, self.firmware_hook, begin=0x0C0C0000, end=0x0D0BFFFF)
        self.cpu.hook_add(UC_HOOK_CODE, self.trap_hook, begin=STOP, end=TRAP + 256)

    def alloc(self, n=256):
        p = self.heap
        self.heap = (p + n + 15) & ~15
        return p

    def u32(self, p):
        return struct.unpack("<I", self.cpu.mem_read(p, 4))[0]

    def put32(self, p, n):
        self.cpu.mem_write(p, struct.pack("<I", n & 0xFFFFFFFF))

    def string(self, p):
        if not p:
            return ""
        data = bytearray()
        while len(data) < 8192:
            b = self.cpu.mem_read(p + len(data), 1)[0]
            if not b:
                return data.decode("utf-8")
            data.append(b)
        raise AssertionError("unterminated string")

    def arguments(self):
        return [self.cpu.reg_read(r) for r in R]

    def result(self, n):
        self.cpu.reg_write(UC_ARM_REG_R0, n & 0xFFFFFFFF)
        self.cpu.reg_write(UC_ARM_REG_PC, self.cpu.reg_read(UC_ARM_REG_LR))

    def firmware_hook(self, cpu, address, size, data):
        if address not in self.api:
            raise AssertionError(f"unmocked firmware call {address:08x}")
        self.api_calls.append(address)
        if self.in_transition and address in (
            0x0CA67244,
            0x0C4CA6C4,
            0x0C54CA3C,
            0x0C4C8904,
            0x0C588DE8,
            0x0C588D58,
            0x0C5881E0,
            0x0C588F30,
            0x0C589490,
            0x0C203A50,
            0x0C1E4528,
        ):
            self.transition_work.append(address)
        value = self.api[address](self.arguments())
        if value is not None:
            self.result(value)

    def nested(self, address, args, override=None):
        original = self.cpu.reg_read(UC_ARM_REG_LR)
        trap = TRAP + len(self.frames) * 4
        self.frames.append((original, override))
        for register, value in zip(R, args):
            self.cpu.reg_write(register, value)
        self.cpu.reg_write(UC_ARM_REG_LR, trap | 1)
        self.cpu.reg_write(UC_ARM_REG_PC, address | 1)

    def trap_hook(self, cpu, address, size, data):
        if address == STOP:
            self.stopped = True
            cpu.emu_stop()
            return
        if address >= TRAP:
            original, override = self.frames.pop()
            if override is not None:
                cpu.reg_write(UC_ARM_REG_R0, override)
            cpu.reg_write(UC_ARM_REG_LR, original)
            cpu.reg_write(UC_ARM_REG_PC, original)

    def call(self, address, *args):
        assert not self.frames
        for register, value in zip(R, args):
            self.cpu.reg_write(register, value)
        self.cpu.reg_write(UC_ARM_REG_SP, 0x23FF0000)
        self.cpu.mem_write(0x23FF0000 - 8192, b"\xa5" * 256)
        self.cpu.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.stopped = False
        try:
            self.cpu.emu_start(address | 1, 0, count=40_000_000)
        except Exception as e:
            raise AssertionError(
                f"ARM execution failed at {self.cpu.reg_read(UC_ARM_REG_PC):08x}: {e}"
            ) from e
        assert self.stopped, "ARM execution exceeded instruction budget"
        assert bytes(self.cpu.mem_read(0x23FF0000 - 8192, 256)) == b"\xa5" * 256, (
            "Cube code exceeded adapter stack budget"
        )
        return signed(self.cpu.reg_read(UC_ARM_REG_R0))

    def load(self, data, base):
        shoff = struct.unpack_from("<I", data, 32)[0]
        count = struct.unpack_from("<H", data, 48)[0]
        sec = [struct.unpack_from("<10I", data, shoff + i * 40) for i in range(count)]
        where = {}
        cursor = base
        for i, s in enumerate(sec):
            if not s[2] & 2:
                continue
            align = max(4, s[8])
            cursor = (cursor + align - 1) & -align
            where[i] = cursor
            if s[1] != 8:
                self.cpu.mem_write(cursor, data[s[4] : s[4] + s[5]])
            cursor += s[5]
        tables = {}
        symbols = {}
        for i, s in enumerate(sec):
            if s[1] != 2:
                continue
            table = []
            strings = sec[s[6]]
            for j in range(s[5] // 16):
                name, value, length, info, other, index = struct.unpack_from(
                    "<IIIBBH", data, s[4] + 16 * j
                )
                symbol = value + (where.get(index, 0) if index != 0xFFF1 else 0)
                table.append(symbol)
                if name:
                    start = strings[4] + name
                    end = data.index(0, start)
                    symbols[data[start:end].decode()] = symbol
            tables[i] = table
        for s in sec:
            if s[1] != 9 or s[7] not in where:
                continue
            target = where[s[7]]
            table = tables[s[6]]
            for j in range(s[5] // 8):
                offset, info = struct.unpack_from("<II", data, s[4] + j * 8)
                kind = info & 255
                symbol = table[info >> 8]
                place = target + offset
                if kind == 0:
                    continue
                if kind in (2, 38):
                    self.put32(place, self.u32(place) + symbol)
                elif kind == 42:
                    addend = signed(self.u32(place) & 0x7FFFFFFF, 31)
                    self.put32(place, (symbol + addend - place) & 0x7FFFFFFF)
                elif kind in (47, 48):
                    first, second = struct.unpack("<HH", self.cpu.mem_read(place, 4))
                    addend = (
                        ((first & 15) << 12)
                        | ((first >> 10 & 1) << 11)
                        | ((second >> 12 & 7) << 8)
                        | (second & 255)
                    )
                    value = symbol + (addend if kind == 47 else addend << 16)
                    immediate = (value if kind == 47 else value >> 16) & 65535
                    first = (
                        (first & ~0x040F) | ((immediate >> 12) & 15) | ((immediate >> 11 & 1) << 10)
                    )
                    second = (second & ~0x70FF) | ((immediate >> 8 & 7) << 12) | (immediate & 255)
                    self.cpu.mem_write(place, struct.pack("<HH", first, second))
                elif kind in (10, 30):
                    first, second = struct.unpack("<HH", self.cpu.mem_read(place, 4))
                    sign = first >> 10 & 1
                    i1 = 1 ^ ((second >> 13 & 1) ^ sign)
                    i2 = 1 ^ ((second >> 11 & 1) ^ sign)
                    addend = signed(
                        (sign << 24)
                        | (i1 << 23)
                        | (i2 << 22)
                        | ((first & 1023) << 12)
                        | ((second & 2047) << 1),
                        25,
                    )
                    value = (symbol & ~1) + addend - place
                    assert -(1 << 24) <= value < (1 << 24)
                    sign = value >> 24 & 1
                    i1 = value >> 23 & 1
                    i2 = value >> 22 & 1
                    j1 = 1 ^ (i1 ^ sign)
                    j2 = 1 ^ (i2 ^ sign)
                    first = (first & 0xF800) | (sign << 10) | ((value >> 12) & 1023)
                    second = (second & 0xD000) | (j1 << 13) | (j2 << 11) | ((value >> 1) & 2047)
                    self.cpu.mem_write(place, struct.pack("<HH", first, second))
                else:
                    raise AssertionError(f"unhandled relocation {kind}")
        return symbols

    def object(self, parent, kind, text=""):
        p = self.alloc()
        self.objects[p] = {"parent": parent, "kind": kind, "text": text, "flags": 0x12}
        if kind == "root":
            self.objects[p].update(width=336, height=480)
        return p

    def image_source(self, a):
        self.objects[a[0]]["source"] = self.string(a[1])
        return 0

    def size(self, a):
        self.objects[a[0]].update(width=signed(a[1]), height=signed(a[2]))
        return 0

    def height(self, a):
        self.objects[a[0]]["height"] = signed(a[1])
        return 0

    def align(self, a):
        self.objects[a[0]].pop("base", None)
        self.objects[a[0]].update(align=a[1], x=signed(a[2]), y=signed(a[3]))
        return 0

    def align_to(self, a):
        self.objects[a[0]].update(
            base=a[1],
            align=a[2],
            x=signed(a[3]),
            y=signed(self.u32(self.cpu.reg_read(UC_ARM_REG_SP))),
        )
        return 0

    def dimensions(self, p):
        obj = self.objects[p]
        width = obj.get("width", 304)
        height = obj.get("height", 80)
        if height == self.content_size:
            if obj["kind"] == "label":
                columns = max(1, width // self.label_char_width)
                lines = sum(
                    max(1, (len(line) + columns - 1) // columns) for line in obj["text"].split("\n")
                )
                height = lines * self.label_line_height
            else:
                height = max(
                    (
                        self.local_position(child)[1] + self.dimensions(child)[1]
                        for child, o in self.objects.items()
                        if o["parent"] == p
                    ),
                    default=0,
                )
        elif height & 0xE0000000 == 0x20000000:
            percentage = height & 0x1FFFFFFF
            assert 0 <= percentage <= 1000, "unknown vendor size encoding"
            parent_height = self.dimensions(obj["parent"])[1]
            height = parent_height * percentage // 100
        return width, height

    def local_position(self, p):
        # Geometry adapter, not font rendering: vary metrics to exercise wrapping
        # and content sizing independently of the platform's placement code.
        obj = self.objects[p]
        width, height = self.dimensions(p)
        x, y = obj.get("x", 0), obj.get("y", 0)
        if "base" in obj:
            base = obj["base"]
            assert self.objects[base]["parent"] == obj["parent"]
            bx, by = self.local_position(base)
            bw, bh = self.dimensions(base)
            assert obj["align"] == 14
            return bx + (bw - width) // 2 + x, by + bh + y
        if obj["parent"] in self.objects:
            parent = self.objects[obj["parent"]]
            pw = parent.get("width", 304)
            if obj.get("align") in (2, 9):
                x += (pw - width) // 2
            if obj.get("align") == 9:
                ph = self.dimensions(obj["parent"])[1]
                y += (ph - height) // 2
        return x, y

    def bounds(self, p):
        obj = self.objects[p]
        width, height = self.dimensions(p)
        x, y = self.local_position(p)
        if obj["parent"] in self.objects:
            px, py, _, _ = self.bounds(obj["parent"])
            x, y = px + x, py + y
        return x, y, width, height

    def background(self, a):
        self.objects[a[0]].setdefault("styles", {})[28, a[2]] = a[1]
        return 0

    def layout(self, a):
        self.objects[a[0]]["layout_resolved"] = True
        return 0

    def style(self, a):
        self.objects[a[0]].setdefault("styles", {})[a[1], a[3]] = a[2]
        return 0

    def clear_flag(self, a):
        self.objects[a[0]]["flags"] &= ~a[1]
        return 0

    def add_flag(self, a):
        self.objects[a[0]]["flags"] |= a[1]
        return 0

    def coords(self, a):
        # Only a layout adapter: visual wrapping remains a device gate.
        width, height = self.dimensions(a[0])
        self.cpu.mem_write(a[1], struct.pack("<4i", 0, 0, width - 1, height - 1))
        return 0

    def textarea(self, a):
        obj = self.object(a[0], "textarea")
        self.put32(obj + 0x54, 0)
        return obj

    def textarea_text(self, a):
        self.objects[a[0]]["text"] = self.string(a[1])
        self.put32(a[0] + 0x54, len(self.objects[a[0]]["text"]))
        return 0

    def textarea_cursor(self, a):
        value = min(a[1], len(self.objects[a[0]]["text"]))
        self.put32(a[0] + 0x54, value)
        return 0

    def editor(self):
        root = self.stack[-1][1]
        return next(
            p for p, o in self.objects.items() if o["kind"] == "textarea" and self.belongs(p, root)
        )

    def belongs(self, p, root):
        while p in self.objects:
            if p == root:
                return True
            p = self.objects[p]["parent"]
        return False

    def visible(self, p):
        while p in self.objects:
            if self.objects[p]["flags"] & 1:
                return False
            if self.objects[p]["kind"] == "root":
                # Native activity roots, rather than Cube's child layers,
                # determine which cached page is presented after a transition.
                return bool(self.stack) and p == self.stack[-1][1]
            p = self.objects[p]["parent"]
        return True

    def capture_transition(self, root, phase):
        layers = [o for o in self.objects.values() if o["parent"] == root]
        if layers:
            self.transition_frames.append((phase, all(not o["flags"] & 1 for o in layers)))

    def register_driver(self, a):
        assert self.string(a[0]) == "/dev/cube"
        self.operations = a[1]
        return 0

    def app_lookup(self, a):
        return 0x2000F000 if self.pages else 0

    def app_install(self, a):
        assert self.string(self.u32(a[0] + 8)) == "com.cube.manager"
        assert self.u32(a[0] + 16) == 205 and a[2] == 11
        self.pages = [self.u32(a[1] + 4 * i) for i in range(a[2])]
        return 0

    def timer_create(self, a):
        self.timer = a[0]
        self.timer_period = a[1]
        return self.alloc()

    def page_goto(self, a):
        self.navigation.append(("open", a[0] & 65535, a[1]))
        return 0

    def page_back(self, a):
        self.navigation.append(("back",))
        return 0

    def content(self, a):
        return self.object(a[0], "content")

    def title(self, a):
        self.render_count += 1
        return self.object(a[0], "title", self.string(a[1]))

    def row(self, a):
        obj = self.object(a[0], "row", self.string(a[1]))
        self.objects[obj]["subtitle"] = self.string(a[2])
        self.objects[obj]["trailing"] = a[3]
        self.objects[obj]["selected"] = False
        body = self.object(obj, "text-box")
        primary = self.object(body, "label", self.string(a[1]))
        self.objects[body].update(width=280, height=80)
        self.put32(obj + 0x38, body)
        self.put32(obj + 0x3C, primary)
        if a[3] in (1, 6):
            self.objects[obj]["control"] = self.object(obj, "switch" if a[3] == 1 else "radio")
        return obj

    def label_text(self, a):
        self.objects[a[0]]["text"] = self.string(a[1])
        return a[0]

    def row_update(self, a):
        selected = bool(self.cpu.mem_read(self.cpu.reg_read(UC_ARM_REG_SP) + 4, 1)[0])
        obj = self.objects[a[0]]
        if a[2]:
            obj["text"] = self.string(a[2])
            self.objects[self.u32(a[0] + 0x3C)]["text"] = obj["text"]
        obj["subtitle"] = self.string(a[3])
        changed = obj["selected"] != selected
        obj["selected"] = selected
        control = obj.get("control")
        if control:
            self.objects[control]["selected"] = selected
            if changed and self.objects[control].get("filter") == 30:
                # Model programmatic VALUE_CHANGED too: the host must suppress
                # it while syncing, or a switch would recursively toggle.
                callback, tag = self.objects[control]["event"]
                event = self.alloc()
                self.events[event] = {"tag": tag, "code": 30}
                self.nested(callback, [event], override=0)
                return None
        return 0

    def add_event(self, a):
        self.objects[a[0]]["event"] = (a[1], a[3])
        self.objects[a[0]]["filter"] = a[2]
        return self.alloc()

    def delete(self, a):
        assert not self.dispatching, "never delete a tree during event dispatch"
        parent = a[0]
        children = [p for p, o in self.objects.items() if o["parent"] == parent]
        for child in children:
            self.delete([child])
        self.objects.pop(parent, None)
        return 0

    def open(self, a):
        path = self.string(a[0])
        flags = a[1]
        if path in self.fail_open:
            return -1
        if path == "/dev/cube" and self.operations:
            pass
        elif path not in self.files:
            if not flags & 4:
                return -1
            if str(Path(path).parent) not in self.dirs:
                return -1
            self.files[path] = b""
        fd = self.nextfd
        self.nextfd += 1
        self.fds[fd] = [path, 0]
        return fd

    def close(self, a):
        self.fds.pop(a[0], None)
        return 0

    def read(self, a):
        path, offset = self.fds[a[0]]
        if path == "/dev/cube":
            self.nested(self.u32(self.operations + 8), a[:3])
            return None
        chunk = self.files[path][offset : offset + a[2]]
        self.cpu.mem_write(a[1], chunk)
        self.fds[a[0]][1] += len(chunk)
        return len(chunk)

    def write(self, a):
        path, offset = self.fds[a[0]]
        if path == "/dev/cube":
            self.nested(self.u32(self.operations + 12), a[:3])
            return None
        chunk = bytes(self.cpu.mem_read(a[1], a[2]))
        old = self.files[path]
        self.files[path] = old[:offset] + chunk + old[offset + len(chunk) :]
        self.fds[a[0]][1] += len(chunk)
        return len(chunk)

    def seek(self, a):
        fd = a[0]
        offset = signed(a[2] | a[3] << 32, 64)
        whence = self.u32(self.cpu.reg_read(UC_ARM_REG_SP))
        path, current = self.fds[fd]
        value = offset + (len(self.files[path]) if whence == 2 else current if whence == 1 else 0)
        if value < 0:
            return -1
        self.fds[fd][1] = value
        self.cpu.reg_write(UC_ARM_REG_R1, 0)
        return value

    def mkdir(self, a):
        path = self.string(a[0]).rstrip("/")
        if path in self.dirs:
            return -1
        if str(Path(path).parent) not in self.dirs:
            return -1
        self.dirs.add(path)
        return 0

    def rename(self, a):
        old, new = map(self.string, a[:2])
        if (
            old in self.fail_rename
            or new in self.fail_rename
            or str(Path(new).parent) not in self.dirs
            or new in self.dirs
            or new in self.files
        ):
            return -1
        if old in self.files:
            self.files[new] = self.files.pop(old)
            return 0
        if old in self.dirs:
            self.dirs.remove(old)
            self.dirs.add(new)
            for name in list(self.files):
                if name.startswith(old + "/"):
                    self.files[new + name[len(old) :]] = self.files.pop(name)
            return 0
        return -1

    def remove(self, a):
        path = self.string(a[0]).rstrip("/")
        if path in self.fail_remove:
            return -1
        if path in self.fail_remove_once:
            self.fail_remove_once.remove(path)
            return -1
        if path in self.files:
            del self.files[path]
            return 0
        if path in self.dirs and not any(
            p.startswith(path + "/") for p in [*self.files, *self.dirs]
        ):
            self.dirs.remove(path)
            return 0
        return -1

    def opendir(self, a):
        path = self.string(a[0]).rstrip("/")
        self.directory_opens.append(path)
        if path not in self.dirs:
            return 0
        prefix = path + "/"
        entries = {}
        for name in [*self.files, *self.dirs]:
            if name.startswith(prefix) and "/" not in name[len(prefix) :] and name != path:
                entries[name[len(prefix) :]] = 4 if name in self.dirs else 8
        handle = self.alloc()
        self.handles[handle] = iter(sorted(entries.items()))
        return handle

    def readdir(self, a):
        item = next(self.handles[a[0]], None)
        if item is None:
            return 0
        name, kind = item
        p = self.alloc()
        self.cpu.mem_write(p, bytes([kind]) + name.encode() + b"\0")
        return p

    def closedir(self, a):
        self.handles.pop(a[0], None)
        return 0

    def insmod(self, a):
        path = self.string(a[0])
        name = self.string(a[1])
        assert name not in self.module_names, "each resident generation needs its own modlib name"
        self.module_names.append(name)
        assert path.endswith("/module.ko")
        symbols = self.load(self.files[path], 0x22100000 + self.loaded * 0x100000)
        self.loaded += 1
        for function, value in self.patch_plugin.items():
            self.cpu.mem_write(symbols[function] & ~1, bytes([value & 255, 0x20, 0x70, 0x47]))
        self.plugin_symbols.append(symbols)
        self.nested(symbols["cube_module_ctor"], [], override=0x2000F100 + self.loaded * 4)
        return None

    def auto(self, a):
        self.cpu.mem_write(0x2013F14C, bytes([a[0]]))
        return 0

    def bright(self, a):
        self.brightness.append(a[0])
        return 0

    def tick(self):
        self.call(self.timer, 0)
        self.drain()

    def sync_stack(self):
        self.cpu.mem_write(0x2013EDE4, struct.pack("<HH", len(self.stack), len(self.stack)))

    def open_page(self, page, data=0, settle=True):
        self.last_request_data = data
        outgoing = self.stack[-1][1] if self.stack else 0
        if self.stack:
            desc = self.stack[-1][3]
            if self.intermediate_resume:
                self.call(self.u32(self.stack[0][3] + 20 * 4), self.stack[0][3])
            self.call(self.u32(desc + 23 * 4), desc)  # actual .043 pause
            self.capture_transition(outgoing, "push after pause")
        if page in self.cached_pages:
            root, old_data, desc = self.cached_pages.pop(page)
            self.stack.append((page, root, data, desc))
            self.sync_stack()
            if self.early_cached_resume:
                self.call(self.u32(desc + 20 * 4), desc)
            foreground = self.u32(desc + 21 * 4)
            if foreground:
                self.call(foreground, desc, data)
        else:
            root = self.object(0, "root")
            desc = self.alloc(29 * 4)
            self.cpu.mem_write(desc, bytes(self.cpu.mem_read(self.pages[page], 29 * 4)))
            self.put32(desc + 0x30, root)
            self.stack.append((page, root, data, desc))
            self.sync_stack()
            self.call(self.u32(desc + 19 * 4), desc, root, data)
        self.call(self.u32(desc + 22 * 4), desc)  # start, not pause
        self.entry_frames.append((page, [o["text"] for p, o in self.rows()]))
        self.call(self.u32(desc + 20 * 4), desc)
        self.pending_frames = 20
        self.capture_transition(outgoing, "push after destination resume")
        if settle:
            self.drain()

    def evict_parent(self):
        # The covered activity remains in the native stack even when its UI
        # root is released. Its next on_create need not receive its old token.
        page, root, data, desc = self.stack[-2]
        self.call(self.u32(desc + 25 * 4), desc)
        self.put32(desc + 0x30, 0)
        self.delete([root])
        self.stack[-2] = (page, 0, data, desc)

    def resume_parent(self):
        page, root, data, desc = self.stack[-1]
        callback_data = {"saved": data, "zero": 0, "last": self.last_request_data}[self.return_data]
        if root == 0:
            if self.recreate_parent_descriptor:
                self.retired.append(desc)
                desc = self.alloc(29 * 4)
                self.cpu.mem_write(desc, bytes(self.cpu.mem_read(self.pages[page], 29 * 4)))
            root = self.object(0, "root")
            self.put32(desc + 0x30, root)
            self.stack[-1] = (page, root, data, desc)
            self.sync_stack()
            self.call(self.u32(desc + 19 * 4), desc, root, callback_data)
            self.call(self.u32(desc + 22 * 4), desc)
        foreground = self.u32(desc + 21 * 4)
        if foreground:
            self.call(foreground, desc, callback_data)
        self.call(self.u32(desc + 20 * 4), desc)

    def drain(self):
        while True:
            while self.navigation:
                action = self.navigation.pop(0)
                if action[0] == "open":
                    self.open_page(*action[1:], settle=False)
                else:
                    page, root, data, desc = self.stack.pop()
                    self.sync_stack()
                    if not self.late_teardown:
                        self.call(self.u32(desc + 23 * 4), desc)
                    if self.stack and self.late_teardown:
                        self.resume_parent()
                    if self.late_teardown:
                        self.call(self.u32(desc + 23 * 4), desc)
                    self.call(self.u32(desc + 24 * 4), desc)  # stop retains tree
                    self.capture_transition(root, "pop before native root destruction")
                    if page in self.keep_pages:
                        self.cached_pages[page] = (root, data, desc)
                    else:
                        self.call(self.u32(desc + 25 * 4), desc)  # true UI destruction
                        self.put32(desc + 0x30, 0)
                        self.delete([root])
                        self.retired.append(desc)
                    if self.stack and not self.late_teardown:
                        self.resume_parent()
                    self.pending_frames = 20
            if self.timer:
                self.in_transition = self.pending_frames > 1
                self.call(self.timer, 0)
                self.in_transition = False
                self.pending_frames = max(0, self.pending_frames - 1)
            if not self.navigation and self.pending_frames == 0:
                break

    def back(self):
        self.page_back([])
        self.drain()

    def suspend(self):
        desc = self.stack[-1][3]
        self.call(self.u32(desc + 23 * 4), desc)
        self.call(self.u32(desc + 24 * 4), desc)

    def resume(self, null=False, remapped=False):
        desc = self.stack[-1][3]
        key = self.u32(desc + 0x14)
        if remapped:
            self.put32(desc + 0x14, 0xFFFFFFFF)
        self.call(self.u32(desc + 20 * 4), 0 if null else desc)
        self.pending_frames = 20
        self.put32(desc + 0x14, key)
        self.drain()

    def rows(self):
        root = self.stack[-1][1]

        def belongs(p):
            while p in self.objects:
                if p == root:
                    return True
                p = self.objects[p]["parent"]
            return False

        return [(p, o) for p, o in self.objects.items() if o["kind"] == "row" and belongs(p)]

    def click(self, title, control=True, code=None):
        matches = [o for p, o in self.rows() if o["text"] == title]
        assert len(matches) == 1, (title, [o["text"] for p, o in self.rows()])
        obj = matches[0]
        if control and obj.get("control"):
            obj = self.objects[obj["control"]]
        callback, tag = obj["event"]
        self.fire(callback, tag, obj["filter"] if code is None else code)

    def fire(self, callback, tag, code=7, settle=True):
        event = self.alloc()
        self.events[event] = {"tag": tag, "code": code}
        self.dispatching = True
        self.call(callback, event)
        self.dispatching = False
        if settle:
            self.drain()

    def row_event(self, title):
        obj = next(o for p, o in self.rows() if o["text"] == title)
        if obj.get("control"):
            obj = self.objects[obj["control"]]
        return (*obj["event"], obj["filter"])

    def click_key(self, text):
        root = self.stack[-1][1]
        matches = []
        for p, obj in self.objects.items():
            if obj["kind"] != "label" or obj["text"] != text:
                continue
            parent = self.objects.get(obj["parent"], {})
            if "event" not in parent:
                continue
            q = obj["parent"]
            while q in self.objects and q != root:
                q = self.objects[q]["parent"]
            if q == root:
                matches.append(parent)
        assert len(matches) == 1, (text, len(matches))
        self.fire(*matches[0]["event"], 7)


def boot(data, files=None, dirs=None, platform=None):
    m = Machine(data)
    if files is not None:
        m.files = dict(files)
        m.dirs = set(dirs)
    m.cpu.mem_write(0x2013F14C, b"\1")
    platform = platform or (ROOT / "dist/band10pro-3.101.043/platform.ko").read_bytes()
    symbols = m.load(platform, 0x22000000)
    m.call(symbols["cube_module_ctor"])
    assert m.operations
    frame = m.alloc()
    m.cpu.mem_write(frame, b"CBH1" + struct.pack("<III", 1, 0, 0))
    assert m.call(m.u32(m.operations + 12), 0, frame, 16) == 16
    m.tick()
    assert len(m.pages) == 11
    return m


def titles(m):
    return [o["text"] for p, o in m.rows()]


def entry(m):
    while m.stack:
        m.back()
    m.open_page(0)


def remove_feature(m):
    m.click("删除功能")
    assert titles(m)[-1] == "再次点击确认删除"
    m.click("再次点击确认删除")


def revised_package(
    package, code=PLUGIN_VERSION_CODE + 1, version=UPDATED_PLUGIN_VERSION, brightness=129
):
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as old:
        entries = {n: old.read(n) for n in old.namelist()}
    module = entries["module.ko"]
    pattern = struct.pack("<III", 48, 128, 220)
    assert module.count(pattern) == 1
    module = module.replace(pattern, struct.pack("<III", 48, brightness, 220))
    entries["module.ko"] = module
    manifest = bytearray(entries["manifest.cbm"])
    struct.pack_into("<I", manifest, 8, code)
    manifest[144:160] = version.encode().ljust(16, b"\0")
    manifest[192:224] = hashlib.sha256(module).digest()
    entries["manifest.cbm"] = manifest
    metadata = json.loads(entries["manifest.json"])
    metadata.update(version=version, version_code=code)
    entries["manifest.json"] = json.dumps(metadata, ensure_ascii=False).encode()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as new:
        for name, payload in entries.items():
            new.writestr(name, payload)
    return buffer.getvalue()


def loaded_version(m):
    return (
        m.files["/data/cube/modules/display-brightness/manifest.cbm"][144:160]
        .rstrip(b"\0")
        .decode()
    )


def verify_preset(m, value):
    if m.stack[-1][0] == 0:
        m.click("亮度")
    m.click("预设亮度")
    before = len(m.brightness)
    m.click("适中")
    assert m.brightness[before:] == [value]
    m.back()


def check_hot_update(data, files, dirs, package):
    updated = revised_package(package)
    source = "/data/cube/plugin/update.cube"
    m = boot(data, files, dirs)
    m.open_page(0)
    m.keep_pages = {2, 3}
    m.click("亮度")
    stale = m.row_event("预设亮度")
    host = m.u32(m.plugin_symbols[0]["host"])
    old_owner = m.u32(host + 8)
    old_open = m.u32(host + 12)
    verify_preset(m, 128)
    m.files[source] = updated
    entry(m)
    assert m.loaded == 2 and source not in m.files
    assert loaded_version(m) == UPDATED_PLUGIN_VERSION
    assert (
        m.files[f"/data/cube/archive/display-brightness/{PLUGIN_VERSION_CODE + 1}.cube"] == updated
    )
    m.click("亮度")
    before = len(m.stack)
    m.fire(*stale)
    assert len(m.stack) == before, "retired-generation rows cannot navigate the new module"
    assert m.call(old_open, old_owner, 1) < 0, "retired HostV1 handles are rejected"
    verify_preset(m, 129)  # execute changed ARM module data, not just a version label
    versions = [
        o
        for p, o in m.objects.items()
        if o["kind"] == "label" and o["text"] == UPDATED_PLUGIN_VERSION and m.visible(p)
    ]
    assert len(versions) == 1 and versions[0]["styles"][88, 0] == 0x888888
    m.files[source] = updated
    entry(m)
    assert m.loaded == 2 and source not in m.files, "identical imports are idempotent"
    m.files[source] = package
    entry(m)
    assert source in m.files and m.loaded == 2 and loaded_version(m) == UPDATED_PLUGIN_VERSION
    verify_preset(m, 129)

    # A failed activation invokes candidate cleanup and restores both executable
    # behavior and persistent files; a retry must get a fresh native module name.
    m = boot(data, files, dirs)
    m.patch_plugin = {"activate": 1}
    m.files[source] = updated
    m.open_page(0)
    assert source in m.files and loaded_version(m) == PLUGIN_VERSION and m.loaded == 2
    verify_preset(m, 128)
    m.patch_plugin.clear()
    entry(m)
    assert source not in m.files and loaded_version(m) == UPDATED_PLUGIN_VERSION and m.loaded == 3
    verify_preset(m, 129)

    # Refusal by the old module leaves it active and never loads a candidate.
    m = boot(data, files, dirs)
    address = m.plugin_symbols[0]["deactivate"] & ~1
    m.cpu.mem_write(address, bytes.fromhex("01207047"))
    m.files[source] = updated
    m.open_page(0)
    assert source in m.files and m.loaded == 1 and loaded_version(m) == PLUGIN_VERSION
    verify_preset(m, 128)

    # Filesystem switch failure restores the previous catalog and live module.
    m = boot(data, files, dirs)
    m.fail_rename.add("/data/cube/modules/.pending-display-brightness")
    m.files[source] = updated
    m.open_page(0)
    assert source in m.files and m.loaded == 1 and loaded_version(m) == PLUGIN_VERSION
    verify_preset(m, 128)

    # A commit-marker I/O failure rolls back even after the candidate ran.
    m = boot(data, files, dirs)
    m.fail_remove_once.add("/data/cube/modules/display-brightness/trial")
    m.files[source] = updated
    m.open_page(0)
    assert source in m.files and loaded_version(m) == PLUGIN_VERSION and m.loaded == 2
    verify_preset(m, 128)

    # Disabled state survives update, reboot, and later enable.
    disabled = dict(files)
    disabled["/data/cube/modules/display-brightness/disabled"] = b"1"
    m = boot(data, disabled, dirs)
    assert m.loaded == 0
    m.files[source] = updated
    m.open_page(0)
    assert source not in m.files and loaded_version(m) == UPDATED_PLUGIN_VERSION
    m.click("亮度")
    assert titles(m) == ["状态", "启用功能", "删除功能"]
    m = boot(data, m.files, m.dirs)
    assert m.loaded == 0
    m.open_page(0)
    m.click("亮度")
    m.click("启用功能")
    verify_preset(m, 129)

    # Recover power loss between either rename and the final commit marker.
    prefix = "/data/cube/modules/display-brightness"
    previous = "/data/cube/modules/.previous-display-brightness"
    for phase in ("old-moved", "trial", "committed"):
        recovery_files = {k: v for k, v in files.items() if not k.startswith(prefix + "/")}
        for k, v in files.items():
            if k.startswith(prefix + "/"):
                recovery_files[previous + k[len(prefix) :]] = v
        recovery_dirs = set(dirs) - {prefix} | {previous}
        if phase != "old-moved":
            recovery_dirs.add(prefix)
            with zipfile.ZipFile(io.BytesIO(updated)) as z:
                for name in z.namelist():
                    recovery_files[prefix + "/" + name] = z.read(name)
            if phase == "trial":
                recovery_files[prefix + "/trial"] = b"1"
        recovered = boot(data, recovery_files, recovery_dirs)
        assert loaded_version(recovered) == (
            UPDATED_PLUGIN_VERSION if phase == "committed" else PLUGIN_VERSION
        )
        assert not any(k.startswith(previous + "/") for k in recovered.files)
        recovered.open_page(0)
        verify_preset(recovered, 129 if phase == "committed" else 128)

    # Resident code is bounded and kept alive; hitting the cap asks for reboot.
    m = boot(data, files, dirs)
    m.open_page(0)
    for revision in range(1, 33):
        m.files[source] = revised_package(
            package,
            PLUGIN_VERSION_CODE + revision,
            f"{PLUGIN_VERSION_PREFIX}.{PLUGIN_VERSION_PATCH + revision}",
        )
        entry(m)
    assert (
        m.loaded == 32
        and source in m.files
        and loaded_version(m) == f"{PLUGIN_VERSION_PREFIX}.{PLUGIN_VERSION_PATCH + 31}"
    )
    assert len(set(m.module_names)) == 32


def independent_plugin(package, identifier, name, brightness):
    """Give a real ARM module its own descriptor, static state, and behavior."""
    package = revised_package(
        package, code=PLUGIN_VERSION_CODE, version=PLUGIN_VERSION, brightness=brightness
    )
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        entries = {entry: archive.read(entry) for entry in archive.namelist()}
    old_id = b"display-brightness\0"
    new_id = identifier.encode() + b"\0"
    module = entries["module.ko"]
    assert len(new_id) <= len(old_id) and module.count(old_id) == 1
    module = module.replace(old_id, new_id.ljust(len(old_id), b"\0"))
    entries["module.ko"] = module
    manifest = bytearray(entries["manifest.cbm"])
    manifest[48:80] = identifier.encode().ljust(32, b"\0")
    manifest[80:144] = name.encode().ljust(64, b"\0")
    manifest[192:224] = hashlib.sha256(module).digest()
    entries["manifest.cbm"] = manifest
    metadata = json.loads(entries["manifest.json"])
    metadata.update(id=identifier, name=name)
    entries["manifest.json"] = json.dumps(metadata, ensure_ascii=False).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for entry, payload in entries.items():
            archive.writestr(entry, payload)
    return buffer.getvalue()


def feature_icon(m):
    root = m.stack[-1][1]
    return next(
        obj["source"]
        for p, obj in m.objects.items()
        if obj["kind"] == "image" and m.belongs(p, root)
    )


def plugin_host(m, identifier):
    symbols = next(
        symbols
        for symbols in m.plugin_symbols
        if m.string(m.u32(symbols["cube_plugin"] + 12)) == identifier
    )
    return m.u32(symbols["host"])


def route_machine(data, platform=None):
    package = (ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube").read_bytes()
    m = boot(data, platform=platform)
    m.files["/data/cube/plugin/a-first.cube"] = package
    m.files["/data/cube/plugin/b-other.cube"] = independent_plugin(
        package, "other-feature", "功能乙", 129
    )
    m.files["/data/cube/plugin/c-third.cube"] = independent_plugin(
        package, "third-feature", "功能丙", 130
    )
    m.files["/data/cube/plugin/d-input.cube"] = (
        ROOT / "dist/band10pro-3.101.043/plugins/input-demo.cube"
    ).read_bytes()
    m.open_page(0)
    assert titles(m) == ["关于", "亮度", "功能乙", "功能丙", "输入示例"]
    return m


def check_cross_plugin_returns(data, platform=None):
    restored = 0
    for late in (False, True):
        for context in ("zero", "last", "saved"):
            for cached in (False, True):
                m = route_machine(data, platform)
                m.late_teardown = late
                m.return_data = context
                m.recreate_parent_descriptor = not cached
                m.intermediate_resume = True
                m.early_cached_resume = True
                if cached:
                    m.keep_pages = {2, 3, 4, 10}
                for name, identifier, value in (
                    ("功能丙", "third-feature", 130),
                    ("亮度", "display-brightness", 128),
                    ("功能乙", "other-feature", 129),
                ):
                    m.click(name)
                    stale = m.row_event("预设亮度")
                    m.click("预设亮度")
                    before = len(m.brightness)
                    m.click("适中")
                    assert m.brightness[before:] == [value]
                    m.evict_parent()
                    m.back()
                    expected = f"/data/cube/modules/{identifier}/icon.bin"
                    assert feature_icon(m) == expected, (
                        "return must restore the originating feature, not slot zero",
                        name,
                        context,
                        cached,
                        feature_icon(m),
                        expected,
                    )
                    restored += 1
                    before = len(m.stack)
                    m.fire(*stale)
                    assert len(m.stack) == before, "destroyed parent rows must be inert"
                    m.click("预设亮度")
                    before = len(m.brightness)
                    m.click("适中")
                    assert m.brightness[before:] == [value]
                    m.back()
                    m.suspend()
                    m.resume(null=True)
                    assert feature_icon(m) == expected
                    m.back()
    return {"recreated_parent_returns": restored, "features": 3, "callback_contexts": 3}


def check_abandoned_navigation(data, platform=None):
    m = route_machine(data, platform)
    m.click("功能乙")
    m.fire(*m.row_event("预设亮度"), settle=False)
    m.page_back([])  # native Back wins before the UI timer sends the request
    m.drain()
    assert m.stack[-1][0] == 0, (
        "a queued forward request must not reopen a child after its source has left",
        m.stack[-1][0],
        titles(m),
    )
    m.open_page(2, 0)
    assert titles(m) == [], "a page without a live branch must not default to the first feature"
    m.back()
    m.click("功能乙")
    host = plugin_host(m, "other-feature")
    owner, open_page = m.u32(host + 8), m.u32(host + 12)
    page, root, data, desc = m.stack[-1]
    external_root = m.object(0, "root")
    m.stack[-1] = (page, external_root, data, desc)
    result = m.call(open_page, owner, 1)
    m.stack[-1] = (page, root, data, desc)
    m.delete([external_root])
    assert result < 0, "a background native root must not start a plugin navigation"
    m.drain()
    assert feature_icon(m) == "/data/cube/modules/other-feature/icon.bin"
    assert m.stack[-1][0] == 2
    return {"back_before_dispatch": "passed", "unbound_depth": "passed", "native_top": "passed"}


def check_route_depth_and_keyboard(data):
    m = route_machine(data)
    m.keep_pages = set(range(2, 11))
    m.return_data = "last"
    m.recreate_parent_descriptor = True
    m.intermediate_resume = True
    m.early_cached_resume = True
    m.click("功能乙")
    host = plugin_host(m, "other-feature")
    owner, open_page = m.u32(host + 8), m.u32(host + 12)
    logical_pages = {2: 0}
    for depth in range(3, 10):
        logical = 1 if depth % 2 else 2
        assert m.call(open_page, owner, logical) == 0
        m.drain()
        assert m.stack[-1][0] == depth
        logical_pages[depth] = logical
        m.evict_parent()
    assert m.call(open_page, owner, 1) < 0, "the ninth plugin depth must be refused"
    for depth in range(9, 2, -1):
        assert m.stack[-1][0] == depth
        logical = logical_pages[depth]
        expected = ["柔和", "适中", "明亮"] if logical == 1 else ["高亮模式", "恢复常规模式"]
        assert titles(m) == expected
        if logical == 1:
            before = len(m.brightness)
            m.click("适中")
            assert m.brightness[before:] == [129]
        m.back()
    assert feature_icon(m) == "/data/cube/modules/other-feature/icon.bin"
    assert titles(m) == ["自动亮度", "预设亮度", "高级设置", "启用功能", "删除功能"]
    # Late callbacks from destroyed descriptors and unrelated global data must
    # not replace the branch restored into the current native top root.
    for desc in m.retired:
        for callback in (20, 23, 24, 25):
            m.call(m.u32(desc + callback * 4), desc)
    current = m.stack[-1][3]
    for token in (0, 0xFFFFFFFF):
        m.call(m.u32(current + 21 * 4), current, token)
    m.drain()
    assert feature_icon(m) == "/data/cube/modules/other-feature/icon.bin"
    foreign = plugin_host(m, "display-brightness")
    assert m.call(m.u32(foreign + 12), m.u32(foreign + 8), 1) < 0
    m.back()
    m.click("输入示例")
    for field, button in (("文本输入", "取消"), ("数字输入", "完成")):
        m.click(field)
        m.evict_parent()
        if button == "完成":
            m.click_key("7")
        m.click_key(button)
        assert m.stack[-1][0] == 2
        assert feature_icon(m) == "/data/cube/modules/input-demo/icon.bin"
        assert titles(m) == ["文本输入", "数字输入", "控件示例", "启用功能", "删除功能"]
    assert next(obj for p, obj in m.rows() if obj["text"] == "数字输入")["subtitle"] == "7"
    m.click("控件示例")
    m.evict_parent()
    m.back()
    assert feature_icon(m) == "/data/cube/modules/input-demo/icon.bin"
    return {"plugin_depths": 8, "keyboard_recreated_parent_returns": 2, "late_callbacks": "passed"}


def check_lua_scroll_bindings(data):
    class LuaBindingMachine(Machine):
        def firmware_hook(self, cpu, address, size, data):
            # Run the actual .043 Lua wrappers; only the VM stack operations
            # and final native drawing/scrolling calls are mocked.
            if 0x0CAAB02C <= address < 0x0CAAB114 or 0x0CAAB2E8 <= address < 0x0CAAB3F8:
                return
            super().firmware_hook(cpu, address, size, data)

    m = LuaBindingMachine(data)
    obj = m.alloc()
    state = {"mode": "table", "field": None}
    table = {"y": 32767, "anim": False}
    positional = {2: 0, 3: -32767, 4: False}
    calls = []

    def value(arguments):
        index = signed(arguments[1])
        if state["mode"] == "positional":
            return positional[index]
        return table if state["field"] is None else table.get(state["field"])

    def lua_type(arguments):
        item = value(arguments)
        return (
            0
            if item is None
            else 1
            if isinstance(item, bool)
            else 5
            if isinstance(item, dict)
            else 3
        )

    def get_field(arguments):
        state["field"] = m.string(arguments[2] - 0x20000000)
        return 0

    def pop(arguments):
        state["field"] = None
        return 0

    m.api.update(
        {
            0x0CAA896C: lambda a: obj,
            0x0C6C93A8: lua_type,
            0x0C6C94B0: lambda a: 1,
            0x0C6C9928: lambda a: int(value(a)),
            0x0C6C99C8: lambda a: int(bool(value(a))),
            0x0C6CA0E8: get_field,
            0x0C6C90BC: pop,
            0x0CAC0948: lambda a: calls.append(("horizontal", a[:3])) or 0,
            0x0CAC0460: lambda a: calls.append(("bounded_xy", a[:4])) or 0,
        }
    )
    m.call(0x0CAAB2E9, 0x20001000)
    assert calls == [("horizontal", [obj, 32767, 0])], (
        "scroll_to's y field must not be mistaken for a real vertical call",
        calls,
    )
    state["mode"] = "positional"
    m.call(0x0CAAB02D, 0x20001000)
    assert calls[-1] == ("bounded_xy", [obj, 0, (-32767) & 0xFFFFFFFF, 0]), calls
    return {
        "actual_scroll_to_y_field": "horizontal native entry",
        "actual_bounded_delta": [0, -32767],
        "animation": False,
    }


def check_header_layout(data, platform=None):
    package = (ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube").read_bytes()
    for version, line_height, char_width in ((PLUGIN_VERSION, 32, 16), ("123456789012345", 48, 24)):
        m = boot(data, platform=platform)
        m.label_line_height, m.label_char_width = line_height, char_width
        m.files["/data/cube/plugin/header.cube"] = revised_package(
            package, version=version, brightness=128
        )
        m.open_page(0)
        m.click("亮度")
        root = m.stack[-1][1]
        label = next(
            p
            for p, o in m.objects.items()
            if o["kind"] == "label" and o["text"] == version and m.belongs(p, root)
        )
        image = next(p for p, o in m.objects.items() if o["kind"] == "image" and m.belongs(p, root))
        x, y, width, height = m.bounds(label)
        ix, iy, iw, ih = m.bounds(image)
        text_width = min(width, len(version) * char_width)
        text_x = (
            x + (width - text_width) // 2 if m.objects[label]["styles"].get((94, 0)) == 2 else x
        )
        assert abs((2 * text_x + text_width) - (2 * ix + iw)) <= 1, (
            "version text must be centered under the icon"
        )
        assert y >= iy + ih + 6, "version must clear the icon"
        assert height >= line_height, "version must have real content height, not a percentage"
        first = m.rows()[0][0]
        assert m.bounds(first)[1] >= iy + ih + 8, "options must not cover the icon"
        assert m.bounds(first)[1] >= y + height + 8, (
            "options must not cover the version, including wrapped versions"
        )
        m.objects[m.objects[first]["parent"]]["scroll_y"] = 71
        m.click("预设亮度")
        m.back()
        assert m.bounds(first)[1] >= m.bounds(label)[1] + m.bounds(label)[3] + 8
        assert m.objects[m.objects[first]["parent"]]["scroll_y"] == 71


def navigation_metrics(data, platform=None):
    m = boot(data, platform=platform)
    m.files["/data/cube/plugin/display-brightness.cube"] = (
        ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube"
    ).read_bytes()
    m.open_page(0)
    m.keep_pages = {2, 3}
    m.api_calls.clear()
    m.transition_work.clear()
    m.click("亮度")
    m.click("预设亮度")
    m.back()
    m.click("高级设置")
    m.back()
    root = m.stack[-1][1]
    overlays = [
        o
        for o in m.objects.values()
        if o["parent"] == root
        and o["kind"] == "box"
        and o.get("width") == 336
        and o.get("height") == 480
    ]
    return {
        "request_period_ms": m.timer_period,
        "destination_first_frames": [rows for page, rows in m.entry_frames if page in (2, 3)],
        "ui_or_import_calls_during_transition": len(m.transition_work),
        "extra_fullscreen_overlays": len(overlays),
    }


def check_transition_work(data):
    metrics = navigation_metrics(data)
    assert metrics["request_period_ms"] <= 16, "navigation must not wait on a 100 ms timer"
    assert metrics["destination_first_frames"] == [
        ["自动亮度", "预设亮度", "高级设置", "启用功能", "删除功能"],
        ["柔和", "适中", "明亮"],
        ["高亮模式", "恢复常规模式"],
    ], "new and reused destinations must be populated before native on_start/resume"
    assert metrics["ui_or_import_calls_during_transition"] == 0, metrics
    assert metrics["extra_fullscreen_overlays"] == 0, metrics
    return metrics


def check_about(data):
    for line_height in (32, 48):
        m = boot(data)
        m.label_line_height = line_height
        m.open_page(0)
        m.keep_pages.add(1)
        m.api_calls.clear()
        m.click("关于")
        assert m.entry_frames[-1] == (1, [])
        assert m.rows() == [], "about content must not be list items"
        assert 0x0C54CA3C not in m.api_calls, "about must not call native row_create"
        root = m.stack[-1][1]
        image = next(p for p, o in m.objects.items() if o["kind"] == "image" and m.belongs(p, root))
        assert m.objects[image]["source"] == "/data/cube/icon.bin"
        ix, iy, iw, ih = m.bounds(image)
        assert iw == ih == 96 and ix * 2 + iw == 336
        labels = sorted(
            ((p, o) for p, o in m.objects.items() if o["kind"] == "label" and m.belongs(p, root)),
            key=lambda item: m.bounds(item[0])[1],
        )
        assert [o["text"] for p, o in labels] == [
            "Cube",
            "v" + VERSION,
            "developers",
            "@Lhy",
            "License",
            "AGPL-3.0-only",
        ]
        assert m.bounds(labels[0][0])[1] >= iy + ih + 12
        for p, o in labels:
            x, y, width, height = m.bounds(p)
            assert o["styles"][94, 0] == 2 and x * 2 + width == 336
            assert height >= line_height, "text must have native content height"
            assert "event" not in o and not o["flags"] & 2
        for (previous, _), (following, _) in zip(labels, labels[1:]):
            assert m.bounds(following)[1] >= m.bounds(previous)[1] + m.bounds(previous)[3] + 6
        body = m.objects[image]["parent"]
        _, by, _, bh = m.bounds(body)
        last = m.bounds(labels[-1][0])
        assert by + bh >= last[1] + last[3], "body must grow with every about section"
        objects = {p for p in m.objects if m.belongs(p, root)}
        content = m.objects[body]["parent"]
        m.objects[content]["scroll_y"] = 17
        m.back()
        m.click("关于")
        assert m.rows() == []
        assert {p for p in m.objects if m.belongs(p, root)} == objects
        assert m.objects[content]["scroll_y"] == 17


def check_transition_presentation(data):
    m = boot(data)
    m.files["/data/cube/plugin/display-brightness.cube"] = (
        ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube"
    ).read_bytes()
    m.open_page(0)
    m.keep_pages = {2, 3}
    m.click("亮度")
    for late in (False, True):
        m.late_teardown = late
        for title in ("预设亮度", "高级设置"):
            m.click(title)
            m.back()
    m.back()
    assert len(m.transition_frames) >= 15
    assert all(visible for phase, visible in m.transition_frames), (
        "native transitions require visible outgoing content",
        m.transition_frames,
    )


def check_keyboard_presentation(data):
    m = boot(data)
    m.files["/data/cube/plugin/input-demo.cube"] = (
        ROOT / "dist/band10pro-3.101.043/plugins/input-demo.cube"
    ).read_bytes()
    m.open_page(0)
    m.click("输入示例")
    m.click("文本输入")
    root = m.stack[-1][1]
    labels = [o for p, o in m.objects.items() if o["kind"] == "label" and m.belongs(p, root)]
    assert not any("点选光标" in o["text"] or "滑动查看全文" in o["text"] for o in labels)
    assert all(o.get("long_mode") != 3 for o in labels), (
        "keyboard instructions must not scroll as a marquee"
    )
    styles = m.objects[m.editor()]["styles"]
    assert styles.get((29, 0x60000)) == 0, "caret must not paint a selected block"
    assert styles.get((48, 0x60000), 0) > 0
    assert styles.get((49, 0x60000)) == 0xFFFFFF
    assert styles.get((52, 0x60000)) == 4, "caret is a white left border"
    m.click_key("取消")
    m.click("数字输入")
    root = m.stack[-1][1]
    zero = next(
        p
        for p, o in m.objects.items()
        if o["kind"] == "label" and o["text"] == "0" and m.belongs(p, root)
    )
    key = m.objects[zero]["parent"]
    panel = m.objects[key]["parent"]
    viewport = m.objects[panel]["parent"]
    vw, vh = m.dimensions(viewport)
    pw, ph = m.dimensions(panel)
    assert m.objects[viewport]["scroll_dir"] == 3, "numeric keys must scroll horizontally"
    assert pw > vw and ph <= vh
    for p, o in m.objects.items():
        if o["parent"] == panel and "event" in o:
            width, height = m.dimensions(p)
            assert 0 <= o["x"] and o["x"] + width <= pw
            assert 0 <= o["y"] and o["y"] + height <= vh, (
                "every numeric key must fit without vertical scrolling"
            )
    m.click_key("-")
    m.click_key("0")
    m.click_key(".")
    m.click_key("5")
    m.click_key("完成")
    assert next(o for p, o in m.rows() if o["text"] == "数字输入")["subtitle"] == "-0.5"


def check_keyboard(data):
    m = boot(data)
    package = (ROOT / "dist/band10pro-3.101.043/plugins/input-demo.cube").read_bytes()
    m.files["/data/cube/plugin/input-demo.cube"] = package
    m.open_page(0)
    assert titles(m) == ["关于", "输入示例"]
    m.click("输入示例")
    m.keep_pages.add(10)  # cached editor sessions must close and reopen independently
    callbacks = []
    completed = m.plugin_symbols[0]["completed"] & ~1
    m.cpu.hook_add(
        UC_HOOK_CODE,
        lambda uc, pc, size, user: callbacks.append(pc),
        begin=completed,
        end=completed,
    )
    ids = [p for p, o in m.rows()]
    content = m.objects[ids[0]]["parent"]
    m.objects[content]["scroll_y"] = 91
    # Model a navigation request accepted but then discarded by the manager.
    callback, tag, code = m.row_event("文本输入")
    m.fire(callback, tag, code, settle=False)
    m.call(m.timer, 0)
    m.navigation.clear()
    for _ in range(200):
        m.tick()
    m.click("文本输入")
    assert m.stack[-1][0] == 10
    m.click_key("中/英")
    for c in "ni":
        m.click_key(c)
    m.click_key("你")
    for c in "hao":
        m.click_key(c)
    m.click_key("好")
    # Suspend retains the entire input session and its unfinished draft.
    m.suspend()
    m.resume()
    m.click_key("中/英")
    m.click_key("大/小")
    m.click_key("A")
    m.click_key("符号")
    m.click_key("!")
    m.click_key("完成")
    assert m.stack[-1][0] == 2
    row = next(o for p, o in m.rows() if o["text"] == "文本输入")
    assert row["subtitle"] == "你好A!"
    assert [p for p, o in m.rows()] == ids and m.objects[content]["scroll_y"] == 91
    m.click("文本输入")
    m.click_key("清空")
    m.click_key("取消")
    assert next(o for p, o in m.rows() if o["text"] == "文本输入")["subtitle"] == "你好A!"
    m.click("数字输入")
    m.click_key("-")
    m.click_key("完成")
    assert m.stack[-1][0] == 10, "a rejected value must keep the keyboard open"
    for c in "12.5":
        m.click_key(c)
    m.click_key("完成")
    assert next(o for p, o in m.rows() if o["text"] == "数字输入")["subtitle"] == "-12.5"
    m.click("数字输入")
    m.click_key("清空")
    m.back()
    assert next(o for p, o in m.rows() if o["text"] == "数字输入")["subtitle"] == "-12.5"
    # Reopening after a true keyboard destruction is a new independent session.
    m.click("文本输入")
    m.click_key("清空")
    m.click_key("x")
    m.click_key("完成")
    assert next(o for p, o in m.rows() if o["text"] == "文本输入")["subtitle"] == "x"
    assert m.loaded == 1
    assert len(callbacks) == 7, "one callback per submit/cancel, none on sleep"
    # Native text area supplies tap-selected codepoint positions. Its real ARM
    # cursor getter runs from the firmware's copied PSRAM code in this harness.
    m.click("文本输入")
    editor = m.editor()
    assert m.objects[editor]["width"] == 320 and m.objects[editor]["height"] == 108
    assert m.objects[editor]["scroll_dir"] == 12
    m.put32(editor + 0x54, 0)  # native tap before the initial x
    m.click_key("a")
    assert m.objects[editor]["text"] == "ax" and m.u32(editor + 0x54) == 1
    m.click_key("中/英")
    m.click_key("n")
    m.click_key("i")
    m.click_key("你")
    assert m.objects[editor]["text"] == "a你x"
    m.click_key("中/英")
    m.put32(editor + 0x54, 1)
    m.click_key("b")
    m.click_key("退格")
    assert m.objects[editor]["text"] == "a你x"
    m.click_key("换行")
    assert m.objects[editor]["text"] == "a\n你x"
    m.objects[editor]["scroll_y"] = 44
    m.click_key("符号")
    assert m.editor() == editor and m.objects[editor]["scroll_y"] == 44
    m.click_key("完成")
    assert next(o for p, o in m.rows() if o["text"] == "文本输入")["subtitle"] == "a\n你x"
    # The module chooses 1024 bytes; neither a UI hint nor a rejected keystroke
    # replaces the draft. A separate short numeric request still uses 32 bytes.
    m.cpu.mem_write(m.plugin_symbols[0]["text"], b"a" * 1000 + b"\0")
    m.click("文本输入")
    editor = m.editor()
    for _ in range(24):
        m.click_key("q")
    assert len(m.objects[editor]["text"].encode()) == 1023
    m.click_key("取消")
    m.click("控件示例")
    root = m.stack[-1][1]
    plain = [
        (p, o)
        for p, o in m.objects.items()
        if o["text"].startswith("这是一段") and m.belongs(p, root)
    ]
    assert len(plain) == 1
    p, o = plain[0]
    assert o["kind"] == "label" and o["long_mode"] == 0 and o["width"] == 304
    assert not o["flags"] & 2 and "event" not in o and o["styles"][88, 0] == 0xFFFFFF
    wrapping, marquee = m.rows()
    assert m.objects[m.u32(wrapping[0] + 0x3C)]["long_mode"] == 0
    assert m.objects[m.u32(marquee[0] + 0x3C)]["long_mode"] == 3
    assert m.objects[m.u32(marquee[0] + 0x3C)]["height"] == 48
    m.back()
    assert len(callbacks) == 9


def smoke(firmware):
    data = Path(firmware).read_bytes()
    if zipfile.is_zipfile(firmware):
        with zipfile.ZipFile(firmware) as z:
            data = z.read("vela_ap.bin")
    assert (
        hashlib.sha256(data).hexdigest()
        == "519307675665e4866d722a8119a98589c397b614ac3294cb87bfc86de45756ec"
    )
    m = boot(data)
    # The old 32-byte status remains compatible; new installers read a version tail.
    status = m.alloc()
    assert m.call(m.u32(m.operations + 8), 0, status, 32) == 32
    assert m.call(m.u32(m.operations + 8), 0, status, 36) == 36
    assert m.u32(status + 32) == BUILD_VERSION
    m.open_page(0)
    assert titles(m) == ["关于"]
    assert not any("guide.done" in p for p in m.files)
    assert m.render_count == 1, "one initial render after the scan"
    m.tick()
    assert m.render_count == 1, "idle ticks must not rebuild the page"
    # A launcher entry scans once. Returning from a child must not scan.
    for late in (False, True):
        m.late_teardown = late
        for _ in range(10):
            before = m.directory_opens.count("/data/cube/plugin")
            m.click("关于")
            assert m.stack[-1][0] == 1
            m.back()
            assert titles(m) == ["关于"]
            assert m.directory_opens.count("/data/cube/plugin") == before
            m.back()
            assert not m.stack
            m.open_page(0)
            assert m.directory_opens.count("/data/cube/plugin") == before + 1
    source = "/data/cube/plugin/display-brightness.cube"
    archive = f"/data/cube/archive/display-brightness/{PLUGIN_VERSION_CODE}.cube"
    package = (ROOT / "dist/band10pro-3.101.043/plugins/display-brightness.cube").read_bytes()
    m.files[source] = package
    m.files["/data/cube/plugin/cube-documentation.zip"] = b"documentation archive"
    m.files["/data/cube/plugin/display-brightness.zip"] = package
    m.click("关于")
    m.back()
    assert m.loaded == 0 and source in m.files
    # Installation survives an archive failure; retries never reload live code.
    m.dirs.remove("/data/cube/archive")
    m.fail_rename.add(source)
    entry(m)
    assert m.loaded == 1 and source in m.files
    assert titles(m) == ["关于", "亮度", "导入提示"]
    entry(m)
    assert m.loaded == 1
    m.fail_rename.clear()
    m.files["/data/cube/plugin/another-copy.cube"] = package
    entry(m)
    assert source not in m.files and "/data/cube/plugin/another-copy.cube" not in m.files
    assert m.files[archive] == package and m.loaded == 1
    assert titles(m) == ["关于", "亮度"]
    assert "/data/cube/modules/display-brightness/module.ko" in m.files
    for late in (False, True):
        m.late_teardown = late
        for _ in range(10):
            scans = m.directory_opens.count("/data/cube/plugin")
            m.click("亮度")
            assert m.stack[-1][0] == 2
            assert titles(m) == ["自动亮度", "预设亮度", "高级设置", "启用功能", "删除功能"]
            auto = next(o for p, o in m.rows() if o["text"] == "自动亮度")
            assert auto["trailing"] == 1
            m.click("预设亮度")
            assert m.stack[-1][0] == 3
            assert titles(m) == ["柔和", "适中", "明亮"]
            m.back()
            m.back()
            assert m.stack[-1][0] == 0
            assert m.directory_opens.count("/data/cube/plugin") == scans
    m.click("亮度")
    prior = bytes(m.cpu.mem_read(0x2013F14C, 1))
    m.click("自动亮度", code=7)
    assert bytes(m.cpu.mem_read(0x2013F14C, 1)) == prior
    m.click("自动亮度")
    assert bytes(m.cpu.mem_read(0x2013F14C, 1)) != prior
    for late in (False, True):
        m.late_teardown = late
        for _ in range(20):
            for title in ("预设亮度", "高级设置"):
                m.click(title)
                assert m.stack[-1][0] == 3
                retired = next(
                    (d for d in reversed(m.retired) if m.u32(d + 0x14) & 65535 == 3), None
                )
                if retired is not None:
                    old_root = m.object(0, "root")
                    m.put32(retired + 0x30, old_root)
                    for callback in (23, 24, 25, 20):
                        m.call(m.u32(retired + callback * 4), retired)
                    m.put32(retired + 0x30, 0)
                    m.delete([old_root])
                action, values, value = (
                    ("适中", m.brightness, 128) if title == "预设亮度" else ("高亮模式", m.power, 1)
                )
                before = len(values)
                m.click(action)
                assert values[before:] == [value]
                selected = [o["text"] for p, o in m.rows() if o["selected"]]
                assert selected == [action], "radio state must follow the selected choice"
                m.suspend()
                before = len(values)
                m.click(action)
                assert len(values) == before
                m.resume(remapped=True)
                m.click(action, control=False)
                assert values[before:] == [value], "row and circle must both work"
                m.back()
                assert m.stack[-1][0] == 2
    # Preserve live row objects and native scroll offset for value changes,
    # sleep/resume and returning from a child page.
    parent = m.objects[m.rows()[0][0]]["parent"]
    m.objects[parent]["scroll_y"] = 137
    row_ids = [p for p, o in m.rows()]
    m.click("自动亮度")
    assert [p for p, o in m.rows()] == row_ids
    m.suspend()
    m.resume()
    assert [p for p, o in m.rows()] == row_ids and m.objects[parent]["scroll_y"] == 137
    # Two taps delivered before the transition settles must enqueue one page.
    callback, tag, code = m.row_event("预设亮度")
    m.fire(callback, tag, code, settle=False)
    m.fire(callback, tag, code, settle=False)
    assert len(m.navigation) == 0, "forward navigation is deferred outside input dispatch"
    m.call(m.timer, 0)
    assert len(m.navigation) == 1
    m.drain()
    assert m.stack[-1][0] == 3
    m.back()
    assert [p for p, o in m.rows()] == row_ids
    assert m.objects[parent]["scroll_y"] == 137
    # Firmware may resume a cached target without on_create: pending logical
    # data must replace the old subpage's data, rather than mixing both lists.
    m.keep_pages = {3}
    m.intermediate_resume = True
    m.early_cached_resume = True
    for title, expected in (
        ("预设亮度", ["柔和", "适中", "明亮"]),
        ("高级设置", ["高亮模式", "恢复常规模式"]),
        ("预设亮度", ["柔和", "适中", "明亮"]),
    ):
        m.click(title)
        assert titles(m) == expected
        current_title = [
            o["text"]
            for p, o in m.objects.items()
            if o["kind"] == "title" and m.belongs(p, m.stack[-1][1])
        ]
        assert current_title == [title]
        assert all(m.visible(p) for p, o in m.rows())
        m.back()
    m.keep_pages.clear()
    m.intermediate_resume = False
    m.early_cached_resume = False
    marker = "/data/cube/modules/display-brightness/disabled"
    m.fail_open.add(marker)
    m.click("启用功能")
    assert marker not in m.files and "启用功能" in titles(m)
    assert m.stack[-1][0] == 2
    m.fail_open.clear()
    stale_switch = m.row_event("启用功能")
    m.click("启用功能")
    assert marker in m.files
    m.fire(*stale_switch)
    assert marker in m.files
    assert titles(m) == ["状态", "启用功能", "删除功能"]
    m.back()
    assert next(o for p, o in m.rows() if o["text"] == "亮度")["subtitle"] == "已停用"
    entry(m)
    assert m.loaded == 1
    # Disabled state persists through an actual fresh ARM VM, not only a UI refresh.
    m = boot(data, m.files, m.dirs)
    assert m.loaded == 0
    m.open_page(0)
    m.click("亮度")
    assert titles(m) == ["状态", "启用功能", "删除功能"]
    m.click("启用功能")
    assert m.loaded == 1 and marker not in m.files
    assert titles(m)[-2:] == ["启用功能", "删除功能"]
    check_hot_update(data, m.files, m.dirs, package)
    # A pending source cannot survive a successful delete and silently reinstall.
    m.files[source] = package
    m.fail_remove.add(source)
    remove_feature(m)
    assert m.stack[-1][0] == 2 and "启用功能" in titles(m)
    assert source in m.files and "/data/cube/modules/display-brightness/manifest.cbm" in m.files
    m.fail_remove.clear()
    remove_feature(m)
    assert m.stack[-1][0] == 0 and titles(m) == ["关于"]
    assert (
        source not in m.files
        and "/data/cube/modules/display-brightness/manifest.cbm" not in m.files
    )
    entry(m)
    assert titles(m) == ["关于"] and m.loaded == 1
    m = boot(data, m.files, m.dirs)
    m.open_page(0)
    assert titles(m) == ["关于"] and m.loaded == 0
    # Bad sources produce feedback without adding a permanent management option.
    bad_source = "/data/cube/plugin/broken.cube"
    m.files[bad_source] = b"broken"
    entry(m)
    assert titles(m) == ["关于", "导入提示"] and bad_source in m.files
    del m.files[bad_source]
    entry(m)
    assert titles(m) == ["关于"]
    m.suspend()
    m.click("关于")
    assert m.stack[-1][0] == 0
    m.resume(null=True)
    m.click("关于")
    assert m.stack[-1][0] == 1
    route_returns = check_cross_plugin_returns(data)
    abandoned_navigation = check_abandoned_navigation(data)
    route_depth = check_route_depth_and_keyboard(data)
    lua_scroll = check_lua_scroll_bindings(data)
    check_header_layout(data)
    navigation = check_transition_work(data)
    check_transition_presentation(data)
    check_about(data)
    check_keyboard_presentation(data)
    check_keyboard(data)
    bad = bytearray(data)
    bad[0x0C1AFF60 - 0x0C0C0000] ^= 1
    wrong = Machine(bytes(bad))
    bad_symbols = wrong.load(
        (ROOT / "dist/band10pro-3.101.043/platform.ko").read_bytes(), 0x22000000
    )
    wrong.call(bad_symbols["cube_module_ctor"])
    assert not wrong.operations
    result = {
        "wrong_firmware_refusal": "passed",
        "constructor": "passed",
        "native_pages": 11,
        "home_only_about_and_features": "passed",
        "no_guide_or_connectivity_ui": "passed",
        "automatic_entry_import": "passed",
        "one_scan_per_entry_no_scan_on_back": "passed",
        "one_initial_render_after_import": "passed",
        "source_archive_and_retry": "passed",
        "archive_failure_blocks_delete": "passed",
        "root_management_footer": "passed",
        "real_043_lifecycle_slots": "passed",
        "scroll_and_widgets_retained_on_value_resume_back": "passed",
        "double_tap_navigation_gate": "passed",
        "cached_logical_subpage_isolation": "passed",
        "foreground_data_tokens_and_intermediate_resumes": "passed",
        "cross_plugin_parent_recreation": route_returns,
        "abandoned_navigation_and_native_top_isolation": abandoned_navigation,
        "nested_route_and_keyboard_ownership": route_depth,
        "actual_firmware_lua_scroll_axis": lua_scroll,
        "stale_deleted_switch_event": "passed",
        "disable_io_failure": "passed",
        "disable_persists_across_boot": "passed",
        "native_switch_and_radio": "passed",
        "standard_keyboard_chinese_english_symbols": "passed",
        "numeric_keyboard_signed_decimal": "passed",
        "keyboard_cancel_back_reopen_and_sleep": "passed",
        "keyboard_returns_to_same_scrolled_list": "passed",
        "native_editor_cursor_multibyte_insertion_and_multiline": "passed",
        "plugin_input_capacity_and_editor_scroll_retention": "passed",
        "plain_wrapping_text_and_wrap_marquee_cards": "passed",
        "gray_version_under_plugin_icon": "passed",
        "centered_version_clear_of_options_with_wrapped_text": "passed",
        "outgoing_content_preserved_during_native_transitions": "passed",
        "keyboard_without_marquee_instructions_or_blue_block_caret": "passed",
        "numeric_keys_horizontal_scroll_without_vertical_overflow": "passed",
        "native_destination_ready_before_first_transition_frame": navigation,
        "about_plain_sections_icon_name_version_developers_license": "passed",
        "vendor_content_size_from_actual_label_class": "passed",
        "repeated_back_and_reenter": "20 app cycles and 80 nested page cycles passed",
        "home_plugin_reentry": "20 home/plugin/nested-page/back cycles passed",
        "callback_order": "parent-first and child-first teardown passed",
        "stale_page_instance": "passed",
        "sleep_wake_and_null_resume": "passed",
        "documentation_zip_ignored": "passed",
        "no_reload_on_repeated_entries": "passed",
        "hot_update_generation_swap_and_rollback": "passed",
        "delete_does_not_resurrect_after_boot": "passed",
        "invalid_source_feedback": "passed",
        "level": "ARM instructions with mocked firmware APIs; no actual device verification",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    smoke(args.firmware)
