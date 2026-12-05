// SPDX-License-Identifier: AGPL-3.0-only
pub use crate::bindings::*;
use crate::target_config::SIGNATURES;
use cube_core::Error;

pub unsafe fn memory_admit(needed: u32) -> Result<(), Error> {
    // Exact .043 mm_mallinfo returns seven 32-bit words through its first
    // argument: arena, free/used block counts, largest, used, free, peak used.
    // The wrapper selects the same heap cell (0x200f4c28) as heap_malloc.
    let mut info = [0u32; 7];
    if heap_mallinfo(info.as_mut_ptr()) != info.as_mut_ptr()
        || info[4].checked_add(info[5]) != Some(info[0])
    {
        return Err(Error::Memory);
    }
    cube_core::memory::admit_with_reserve(
        info[5],
        info[3],
        needed,
        crate::target_config::HEAP_RESERVE,
    )
}

pub unsafe fn top_root() -> u32 {
    // Match exact activitymanager_get_top_page_root; avoid its log-on-empty
    // path while Cube's UI timer is resident outside the application.
    let manager = PAGE_MANAGER as *const u16;
    if core::ptr::read_volatile(manager) == 0 || core::ptr::read_volatile(manager.add(1)) == 0 {
        return 0;
    }
    native_top_root()
}

pub unsafe fn identity_matches() -> bool {
    SIGNATURES.iter().all(|(address, bytes)| {
        bytes
            .iter()
            .enumerate()
            .all(|(i, b)| core::ptr::read_volatile((*address as *const u8).add(i)) == *b)
    })
}
