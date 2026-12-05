"""Shared ARM ELF32 relocation helpers for host execution tests.

A target driver supplies the CPU, memory map and firmware behavior.
"""

import struct


def signed(n, bits=32):
    return n - (1 << bits) if n & (1 << (bits - 1)) else n


class ArmElfLoader:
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
