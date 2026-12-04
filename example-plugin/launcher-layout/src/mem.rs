// SPDX-License-Identifier: AGPL-3.0-only
// Pointer gates adapted from Chaos-Module b2dcd6b / supervisor/src/mem.rs.
pub unsafe fn rd32(p: *const u32) -> u32 {
    core::ptr::read_volatile(p)
}

pub fn safe_ptr(v: u32) -> bool {
    v & 3 == 0
        && ((0x2000_0000..=0x2400_ffff).contains(&v) || (0x3000_0000..=0x3fff_ffff).contains(&v))
}
