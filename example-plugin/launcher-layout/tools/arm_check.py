#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Execute the real package ELF; native display, VFS and scheduler are models.

This is an explicitly invoked feature-package check, separate from Cube CI.
Cube's platform-only adapter supplies its ELF relocation loader and CPU shell.
The package is loaded here directly, never through that adapter's insmod path.
"""

import argparse
import importlib.util
import json
import math
import struct
import zlib
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP
from verify_firmware import ROOT, verify

NATIVE_CLASS = 0x2CD2024C
ICON_CLICK = 0x0C517419
POSITION_EVENT = 0x0C517D9D
SLOTS = [f"/data/cube/launcher-layout/settings/layout-{i}.bin" for i in range(2)]
SETTING = SLOTS[0]
TEMP = "/data/cube/launcher-layout/settings/layout.tmp"
ROW_CB, REDRAW_CB = 0x20001001, 0x20001011


def setting_record(mode, native=255, generation=1):
    choice = b"LLS1" + bytes([mode, native, mode ^ native ^ 0xA7, 0])
    data = b"LLD1" + struct.pack("<I", generation) + choice
    return data + struct.pack("<I", zlib.crc32(data))


def adapter(cube):
    spec = importlib.util.spec_from_file_location(
        "cube_platform_adapter", cube / "tests/arm_smoke.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def machine_type(base):
    class PackageMachine(base.Machine):
        def __init__(self, firmware):
            super().__init__(firmware)
            self.cpu.mem_map(0x2C0C0000, 0x01000000)
            self.cpu.mem_write(0x2C0C0000, firmware)
            self.cpu.mem_write(0x2013FBD2, b"\x02")  # screen ON
            self.files["/dev/cube"] = b""
            self.dirs.add(str(Path(SETTING).parent))
            self.descriptor = 0
            self.timers = {}
            self.deleted_timers = []
            self.node_events = {}
            self.children = {}
            self.layouts = {}
            self.rows_seen = []
            self.redraws = []
            self.native_pref = 2
            self.now_ms = 0
            self.short_io = 0
            self.fail_fsync = False
            self.fail_timer = False
            self.next_layout = 16
            self.layout_callbacks = {}
            self.in_radio = False
            self.geometry_commits = 0
            self.refreshes = 0
            self.launched = []
            self.api.update(
                {
                    0x0C587ED0: self.make_timer,
                    0x0C16D544: self.set_timer,
                    0x0C588128: self.delete_timer,
                    0x0C5883F0: self.add_native_event,
                    0x0C588A48: lambda a: len(self.node_events.get(a[0], [])),
                    0x0C587C90: lambda a: self.node_events[a[0]][a[1]],
                    0x0C589570: self.remove_native_event,
                    0x0C5881D8: lambda a: len(self.children.get(a[0], [])),
                    0x0C5886E0: lambda a: self.children[a[0]][a[1]],
                    0x0C588960: self.set_flag,
                    0x0C5891B0: self.clear_native_flag,
                    0x0C588C98: self.register_layout,
                    0x0C187F18: lambda a: self.layouts.get(a[0], 3),
                    0x0C588BA8: self.set_layout,
                    0x0C5888C8: lambda a: 0,
                    0x0C515CF8: self.refresh_native,
                    0x0C514654: self.commit_rectangles,
                    0x0C10CBB4: lambda a: 0,
                    0x0C5881B8: self.zoom,
                    0x0C514360: lambda a: self.native_pref,
                    0x0C514300: self.select_native,
                    0x0C201FE0: self.clock,
                    0x0C1D2640: self.write_package,
                    0x0C1D129C: self.read_package,
                    0x0C1D2A7C: lambda a: -1 if self.fail_fsync else 0,
                    0x0C517418: lambda a: self.launched.append(a[0]) or 0,
                    0x0C588CC8: lambda a: 0,
                    0x0C515ECC: lambda a: 0,
                    ROW_CB & ~1: self.public_row,
                    REDRAW_CB & ~1: lambda a: self.redraws.append(a[0]) or 0,
                }
            )
            self.cpu.hook_add(
                UC_HOOK_CODE, self.firmware_hook, begin=ROW_CB & ~1, end=REDRAW_CB & ~1
            )
            self.create_grid()

        def make_timer(self, a):
            if self.fail_timer:
                return 0
            p = self.alloc(32)
            self.cpu.mem_write(
                p, struct.pack("<6I", a[1], 0, a[0], a[2], 0xFFFFFFFF, 0)
            )
            self.timers[p] = a[0]
            return p

        def set_timer(self, a):
            assert a[0] in self.timers
            self.put32(a[0], a[1])
            return 0

        def delete_timer(self, a):
            assert a[0] in self.timers, "timer double delete / foreign timer"
            self.deleted_timers.append(a[0])
            del self.timers[a[0]]
            self.cpu.mem_write(a[0], bytes(24))
            return 0

        def tick(self, count=1):
            for _ in range(count):
                self.now_ms += 50
                for timer, callback in list(self.timers.items()):
                    if timer in self.timers:
                        self.call(callback, timer)

        def add_native_event(self, a):
            assert not self.in_radio
            d = self.alloc(16)
            self.cpu.mem_write(d, struct.pack("<4I", a[1], a[3], a[2], 0))
            self.node_events.setdefault(a[0], []).append(d)
            return d

        def remove_native_event(self, a):
            assert not self.in_radio
            entries = self.node_events.get(a[0], [])
            matching = [d for d in entries if self.u32(d) == a[1]]
            self.node_events[a[0]] = [d for d in entries if d not in matching]
            return len(matching)

        def set_flag(self, a):
            assert not self.in_radio
            self.put32(a[0] + 0x2C, self.u32(a[0] + 0x2C) | a[1])
            return 0

        def clear_native_flag(self, a):
            assert not self.in_radio
            self.put32(a[0] + 0x2C, self.u32(a[0] + 0x2C) & ~a[1])
            return 0

        def register_layout(self, a):
            value = self.next_layout
            self.next_layout += 1
            self.layout_callbacks[value] = a[0]
            return value

        def set_layout(self, a):
            assert not self.in_radio
            self.layouts[a[0]] = a[1]
            return 0

        def create_grid(self):
            self.page, self.root, self.grid, self.button = [
                self.alloc(0x1000) for _ in range(4)
            ]
            self.children[self.page] = [self.root]
            self.children[self.root] = [self.grid, self.button]
            self.icons = [self.alloc(0x100) for _ in range(19)]
            self.children[self.grid] = self.icons
            for obj, parent in [
                (self.root, self.page),
                (self.grid, self.root),
                (self.button, self.root),
            ]:
                self.put32(obj + 4, parent)
                self.put32(obj + 0x2C, 0x8312)
            self.put32(self.grid, NATIVE_CLASS)
            self.put32(self.grid + 0x89C, 1)
            self.put32(self.grid + 0x5C, self.button)
            self.put32(0x201102EC, self.grid)
            self.put32(0x201102F4, self.root)
            self.add_native_event([self.root, POSITION_EVENT, 0, self.page])
            for i, icon in enumerate(self.icons):
                self.put32(icon + 4, self.grid)
                self.put32(icon + 0x18, self.alloc(32))
                self.put32(icon + 0x44, 112)
                self.put32(icon + 0x48, 112)
                self.put32(icon + 0x50, 256)
                self.put32(icon + 0x54, 256)
                self.add_native_event([icon, ICON_CLICK, 4, 100 + i])
            self.refresh_native([self.grid])

        def zoom(self, a):
            self.put32(a[0] + 0x50, a[1])
            self.put32(a[0] + 0x54, a[1])
            return 0

        def refresh_native(self, a):
            assert not self.in_radio
            self.refreshes += 1
            grid = a[0]
            for i, icon in enumerate(self.children[grid]):
                self.zoom([icon, 256])
                self.put32(icon + 0x2C, self.u32(icon + 0x2C) & ~1)
                ud = self.u32(icon + 0x18)
                x, y = 54 + i % 3 * 114 - 56, i // 3 * 112
                self.cpu.mem_write(ud, struct.pack("<iiII", x, y, 112, 112))
            self.commit_rectangles([grid])
            return 0

        def commit_rectangles(self, a):
            self.geometry_commits += 1
            for icon in self.children[a[0]]:
                ud = self.u32(icon + 0x18)
                x, y, w, h = struct.unpack("<iiII", self.cpu.mem_read(ud, 16))
                self.cpu.mem_write(
                    icon + 0x1C, struct.pack("<iiii", x, y, x + w - 1, y + h - 1)
                )
            return 0

        def select_native(self, a):
            assert not self.in_radio
            assert a[0] <= 2 and a[1] == 1
            self.native_pref = a[0]
            return 1

        def clock(self, a):
            self.cpu.mem_write(
                a[1],
                struct.pack(
                    "<qii", self.now_ms // 1000, self.now_ms % 1000 * 1_000_000, 0
                ),
            )
            return 0

        def write_package(self, a):
            assert not self.in_radio, "VFS write during row-event dispatch"
            path = self.fds[a[0]][0]
            if path == "/dev/cube":
                assert a[2] == 16
                magic, descriptor, zero1, zero2 = struct.unpack(
                    "<4I", self.cpu.mem_read(a[1], 16)
                )
                assert magic == 0x31524243 and zero1 == zero2 == 0
                assert self.u32(descriptor) == 40
                assert self.u32(descriptor + 4) == 0x31414243
                assert self.string(self.u32(descriptor + 12)) == "launcher-layout"
                self.descriptor = descriptor
                return 16
            if self.short_io and a[2] > self.short_io:
                a = a[:2] + [self.short_io, a[3]]
            return super().write(a)

        def read_package(self, a):
            if self.short_io and a[2] > self.short_io:
                a = a[:2] + [self.short_io, a[3]]
            return super().read(a)

        def saved_choice(self):
            records = [
                value
                for key, value in self.files.items()
                if key in SLOTS
                and len(value) == 20
                and value[:4] == b"LLD1"
                and zlib.crc32(value[:16]) == struct.unpack_from("<I", value, 16)[0]
            ]
            assert records
            latest = max(
                records, key=lambda value: struct.unpack_from("<I", value, 4)[0]
            )
            return latest[8:16]

        def settings_snapshot(self):
            return {key: value for key, value in self.files.items() if key in SLOTS}

        def public_row(self, a):
            flags = self.u32(self.cpu.reg_read(UC_ARM_REG_SP))
            assert a[2] == 0
            self.rows_seen.append((self.string(a[1]), a[3], flags))
            return len(self.rows_seen)

        def render_package(self):
            self.rows_seen = []
            assert self.call(self.callbacks[3], 0, self.ui) == 0
            assert [r[0] for r in self.rows_seen] == ["蜂窝列表", "RW列表", "原版列表"]
            assert [r[1] for r in self.rows_seen] == [1, 2, 3]
            assert all(flags in (16, 24) for _, _, flags in self.rows_seen)
            selected = [action for _, action, flags in self.rows_seen if flags & 8]
            assert len(selected) == 1
            return selected[0]

        def choose(self, action):
            self.in_radio = True
            try:
                result = self.call(self.callbacks[4], 0, action)
            finally:
                self.in_radio = False
            return result

        def stock_assertions(self):
            assert self.u32(self.grid) == NATIVE_CLASS
            assert self.layouts.get(self.grid, 3) == 3
            assert self.u32(self.button + 0x2C) & 1 == 0
            assert len(self.node_events[self.root]) == 1
            assert self.u32(self.node_events[self.root][0]) == POSITION_EVENT
            for icon in self.icons:
                assert len(self.node_events[icon]) == 1
                descriptor = self.node_events[icon][0]
                assert self.u32(descriptor) == ICON_CLICK
                assert self.u32(descriptor + 8) == 4
                assert self.u32(descriptor + 4) == 100 + self.icons.index(icon)

        def rw_assertions(self, k0=0x10, stock=False):
            for row in range(7):
                for col in range(3):
                    item = self.grid + (k0 + row * 3 + col) * 8
                    xa, xb = struct.unpack("<ff", self.cpu.mem_read(item, 8))
                    ya, yb = struct.unpack("<ff", self.cpu.mem_read(item + 0xA8, 8))
                    sa, sb = struct.unpack("<ff", self.cpu.mem_read(item + 0x150, 8))
                    if stock:
                        assert math.isclose(xa, 0, abs_tol=0.001)
                        assert math.isclose(xb, [54, 168, 282][col], abs_tol=0.001)
                        assert math.isclose(ya, 112 / 73, abs_tol=0.001)
                        assert math.isclose(yb, -46, abs_tol=0.001)
                        assert math.isclose(sa, 0, abs_tol=0.001)
                        assert math.isclose(sb, 256, abs_tol=0.001)
                    else:
                        y = (
                            [3, 42, 135, 240, 345, 438, 477]
                            if col == 1
                            else [3, 47, 135, 240, 345, 433, 472]
                        )[row]
                        x = (
                            [66, 168, 270][col]
                            if row in (0, 1, 5, 6)
                            else [54, 168, 282][col]
                        )
                        scale = [
                            0,
                            202.667 if col == 1 else 170.667,
                            256.667,
                            256.667,
                            256.667,
                            202.667 if col == 1 else 170.667,
                            0,
                        ][row]
                        assert math.isclose(xa * row * 73 + xb, x, abs_tol=0.01)
                        assert math.isclose(ya * row * 73 + yb, y, abs_tol=0.01)
                        assert math.isclose(sa * y + sb, scale, abs_tol=0.01)

    return PackageMachine


def check(cube, firmware, binary):
    machine = machine_type(adapter(cube))
    m = machine(firmware)
    symbols = m.load(binary, 0x21000000)
    assert m.call(symbols["module_main"]) == 0
    assert m.descriptor == symbols["cube_plugin"]
    assert m.u32(m.descriptor + 16) == 1
    m.callbacks = [m.u32(m.descriptor + 20 + 4 * i) for i in range(5)]
    m.host, m.ui = m.alloc(), m.alloc()
    owner = 0x23FFE10A  # Not a small slot: SDK owners must stay opaque.
    m.cpu.mem_write(m.host, struct.pack("<5I", 20, 1, owner, 0, REDRAW_CB))
    m.cpu.mem_write(m.ui, struct.pack("<5I", 20, 1, owner, m.alloc(), ROW_CB))
    assert m.call(m.callbacks[0], m.host) == 0
    assert len(m.timers) == 1
    assert m.render_package() == 3
    assert m.choose(0) != 0 and m.choose(4) != 0
    m.tick()
    m.stock_assertions()
    assert m.native_pref == 2

    assert m.choose(2) == 0
    assert m.render_package() == 2
    m.short_io = 2  # The real package must complete short file reads/writes.
    m.tick(4)
    m.rw_assertions()
    assert m.native_pref == 0
    assert m.u32(m.button + 0x2C) & 1
    assert len(m.timers) == 1
    assert m.saved_choice()[4:6] == bytes([1, 2])
    m.put32(m.grid + 0x89C, 0x10001)  # Native editor uses another affine bank.
    m.tick()
    m.rw_assertions(k0=0x4F)
    m.put32(m.grid + 0x89C, 1)
    assert m.choose(1) == 0
    m.tick(3)
    assert m.render_package() == 1
    assert m.u32(m.grid) != NATIVE_CLASS
    assert m.layouts[m.grid] in m.layout_callbacks
    assert len(m.timers) == 2
    assert m.u32(m.button + 0x2C) & 1
    m.rw_assertions(stock=True)
    m.rw_assertions(k0=0x4F, stock=True)
    assert all(len(m.node_events[icon]) == 2 for icon in m.icons)
    assert m.choose(1) == 0  # Selected radio cannot toggle itself off.
    m.tick()
    assert m.render_package() == 1
    old_root, old_grid, old_icons = m.root, m.grid, m.icons[:]
    subclass = m.u32(old_grid)
    destructor = m.u32(subclass + 8)
    m.call(destructor, subclass, old_grid)
    assert len(m.node_events[old_root]) == 1
    assert m.u32(m.node_events[old_root][0]) == POSITION_EVENT
    m.children[old_root].remove(old_grid)
    m.cpu.mem_write(old_grid, bytes(0x1000))
    for icon in old_icons:
        m.node_events.pop(icon, None)
    m.create_grid()
    m.tick(3)
    assert m.u32(m.grid) != NATIVE_CLASS
    assert len(m.timers) == 2
    print(
        "PASS real ARM descriptor/SDK, three exact radios, opaque owner, short I/O, RW 3/3 and honeycomb takeover"
    )

    for _ in range(12):
        for action in (2, 1, 3):
            assert m.choose(action) == 0
            m.tick(3)
            assert m.render_package() == action
            assert len(m.timers) == (2 if action == 1 else 1)
            if action == 3:
                m.stock_assertions()
                assert m.native_pref == 2
            elif action == 2:
                m.rw_assertions()
    m.choose(1)
    m.tick(3)
    assert m.call(m.callbacks[1]) == 0
    m.stock_assertions()
    assert not m.timers
    assert m.native_pref == 2
    assert m.saved_choice()[4:6] == bytes([0, 255])  # Choice survives disable.
    assert m.call(m.callbacks[1]) == 0
    assert m.call(m.callbacks[0], m.host) == 0
    m.tick(3)
    assert m.render_package() == 1 and len(m.timers) == 2
    assert m.call(m.callbacks[1]) == 0
    assert not m.timers
    print(
        "PASS 36 mode transitions, both RW banks restored, timer/hook cleanup, native preference restoration, re-enable"
    )

    old_callbacks = m.callbacks[:]
    new_symbols = m.load(binary, 0x21200000)
    assert m.call(new_symbols["module_main"]) == 0
    m.callbacks = [m.u32(m.descriptor + 20 + 4 * i) for i in range(5)]
    m.host = m.alloc()
    next_owner = owner + 0x100
    m.cpu.mem_write(m.host, struct.pack("<5I", 20, 1, next_owner, 0, REDRAW_CB))
    m.put32(m.ui + 8, next_owner)
    assert m.call(old_callbacks[3], 0, m.ui) != 0
    assert m.call(m.callbacks[0], m.host) == 0
    m.tick(3)
    assert m.render_package() == 1 and len(m.timers) == 2
    assert m.call(m.callbacks[1]) == 0
    m.stock_assertions()
    assert not m.timers and not m.fds
    print(
        "PASS live grid destruction/rebuild and old/new ARM generation handoff with zero surviving timers/hooks"
    )

    # Persistence failure keeps the old file intact and performs no takeover.
    for slot in SLOTS:
        m.files.pop(slot, None)
    m.files[SLOTS[1]] = setting_record(2)
    assert m.call(m.callbacks[0], m.host) == 0
    m.tick(2)
    m.choose(2)
    old = m.settings_snapshot()
    m.fail_fsync = True
    m.tick(2)
    assert m.settings_snapshot() == old
    m.stock_assertions()
    m.fail_fsync = False
    m.tick(4)
    m.rw_assertions()
    m.choose(3)
    m.tick(4)
    assert m.call(m.callbacks[1]) == 0
    assert not m.timers
    print(
        "PASS failed fsync preserves committed configuration, deferred retry and original-layout fallback"
    )

    # Reboot: a new module image reads saved state through actual ARM VFS calls.
    n = machine(firmware)
    n.files[SLOTS[1]] = setting_record(1)  # RW, no previous native override.
    corrupt_newer = bytearray(setting_record(0, generation=2))
    corrupt_newer[-1] ^= 1
    n.files[SLOTS[0]] = bytes(corrupt_newer)
    syms = n.load(binary, 0x21000000)
    n.call(syms["module_main"])
    n.callbacks = [n.u32(n.descriptor + 20 + 4 * i) for i in range(5)]
    n.host, n.ui = n.alloc(), n.alloc()
    n.cpu.mem_write(n.host, struct.pack("<5I", 20, 1, owner, 0, REDRAW_CB))
    n.cpu.mem_write(n.ui, struct.pack("<5I", 20, 1, owner, n.alloc(), ROW_CB))
    assert n.call(n.callbacks[0], n.host) == 0
    n.tick(4)
    assert n.render_package() == 2
    n.rw_assertions()
    assert n.call(n.callbacks[1]) == 0
    # Wrong firmware must fail before timer creation or any other firmware call.
    n.cpu.mem_write(0x0C514300, b"\x00\x00\x00\x00")
    calls = len(n.api_calls)
    assert n.call(n.callbacks[0], n.host) == -2
    assert not n.timers and len(n.api_calls) == calls
    print(
        "PASS ARM reboot restores saved RW mode; modified firmware rejected before all firmware calls"
    )
    print(
        "MODELED FIRMWARE API EVIDENCE ONLY: real display, touch, animations and device stability are untested."
    )
    return {
        "status": "passed",
        "mode_transitions": 36,
        "grid_rebuild": "passed",
        "generation_handoff": "passed",
        "settings_rollback": "passed",
        "device_validation": "not run",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cube-root", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    parser.add_argument("--module", type=Path, required=True)
    args = parser.parse_args()
    report = check(
        args.cube_root.resolve(), verify(args.firmware), args.module.read_bytes()
    )
    (ROOT / "work/arm-check.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
