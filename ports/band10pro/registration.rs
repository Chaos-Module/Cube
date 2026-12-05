// SPDX-License-Identifier: AGPL-3.0-only
// The current native descriptor/fops layout belongs to this device implementation.
pub use crate::bindings::APP_ID;
use crate::bindings::*;
use crate::{firmware as fw, ui};
const PKG: &[u8] = b"com.cube.manager\0";
const ICON: &[u8] = b"/data/cube/icon.bin\0";
static mut OPS: [u32; CONTROL_WORDS] = [0; CONTROL_WORDS];
static mut META: [u32; APP_WORDS] = [0; APP_WORDS];
static mut DESCRIPTORS: [[u32; PAGE_WORDS]; ui::PAGE_COUNT] = [[0; PAGE_WORDS]; ui::PAGE_COUNT];
pub unsafe fn register_control(path: *const u8, callbacks: [u32; 4]) -> i32 {
    OPS[..4].copy_from_slice(&callbacks);
    fw::register_driver(path, OPS.as_ptr(), 0o600, 0)
}
unsafe extern "C" fn name() -> *const u8 {
    b"Cube\0".as_ptr()
}
unsafe extern "C" fn signal() -> i32 {
    0
}
pub unsafe fn register_app(
    names: &[&[u8]; ui::PAGE_COUNT],
    callbacks: [u32; 6],
) -> Result<(), i32> {
    if fw::app_lookup(APP_ID) != 0 {
        return Err(-17);
    }
    for (i, descriptor) in DESCRIPTORS.iter_mut().enumerate() {
        descriptor[PAGE_NAME_SLOT] = names[i].as_ptr() as u32;
        descriptor[PAGE_KEY_SLOT] = (APP_ID << 16) | i as u32;
        descriptor[PAGE_SIGNAL_SLOT] = signal as *const () as u32;
        descriptor[PAGE_CREATE_SLOT] = callbacks[0];
        descriptor[PAGE_RESUME_SLOT] = callbacks[1];
        descriptor[PAGE_DATA_SLOT] = callbacks[2]; // +0x54
        descriptor[PAGE_START_SLOT] = signal as *const () as u32; // on_start, +0x58
        descriptor[PAGE_PAUSE_SLOT] = callbacks[3]; // +0x5c
        descriptor[PAGE_STOP_SLOT] = callbacks[4]; // +0x60
        descriptor[PAGE_DESTROY_SLOT] = callbacks[5]; // +0x64
    }
    META[APP_PACKAGE_SLOT] = PKG.as_ptr() as u32;
    META[APP_ICON_SLOT] = ICON.as_ptr() as u32;
    META[APP_ID_SLOT] = APP_ID;
    META[APP_NAME_SLOT] = name as *const () as u32;
    let mut pointers = [0u32; ui::PAGE_COUNT];
    for (i, pointer) in pointers.iter_mut().enumerate() {
        *pointer = DESCRIPTORS[i].as_ptr() as u32;
    }
    let _ = fw::app_install(META.as_ptr(), pointers.as_ptr(), ui::PAGE_COUNT as u32);
    if fw::app_lookup(APP_ID) == 0 {
        return Err(-5);
    }
    fw::launcher_add(APP_ID);
    Ok(())
}
