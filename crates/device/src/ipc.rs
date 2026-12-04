// SPDX-License-Identifier: AGPL-3.0-only
// Application/page descriptor layout adapted from the sources in THIRD_PARTY_NOTICES.md.
use crate::{firmware as fw, plugins, ui};
use core::{mem, ptr};
pub const DEVICE: &[u8] = b"/dev/cube\0";
pub const APP_ID: u32 = 205;
const fn component(text: &str) -> u32 {
    let bytes = text.as_bytes();
    let mut value = 0;
    let mut i = 0;
    while i < bytes.len() {
        value = value * 10 + (bytes[i] - b'0') as u32;
        i += 1;
    }
    value
}
const BUILD_VERSION: u32 = (component(env!("CARGO_PKG_VERSION_MAJOR")) << 16)
    | (component(env!("CARGO_PKG_VERSION_MINOR")) << 8)
    | component(env!("CARGO_PKG_VERSION_PATCH"));
const PKG: &[u8] = b"com.cube.manager\0";
const ICON: &[u8] = b"/data/cube/icon.bin\0";
static mut OPS: [u32; 12] = [0; 12];
static mut META: [u32; 16] = [0; 16];
static mut DESCRIPTORS: [[u32; 29]; ui::PAGE_COUNT] = [[0; 29]; ui::PAGE_COUNT];
static mut INITIALIZED: bool = false;
static mut REGISTERED: bool = false;
static mut INJECT: bool = false;
static mut TIMER: u32 = 0;
pub static mut LAST_ERROR: i32 = 0;
static PAGE_NAMES: [&[u8]; ui::PAGE_COUNT] = [
    b"home\0",
    b"about\0",
    b"plugin0\0",
    b"plugin1\0",
    b"plugin2\0",
    b"plugin3\0",
    b"plugin4\0",
    b"plugin5\0",
    b"plugin6\0",
    b"plugin7\0",
    b"keyboard\0",
];

pub unsafe fn initialize() {
    if INITIALIZED {
        return;
    }
    if !fw::identity_matches() {
        return;
    }
    OPS[0] = device_open as *const () as u32;
    OPS[1] = device_close as *const () as u32;
    OPS[2] = device_read as *const () as u32;
    OPS[3] = device_write as *const () as u32;
    let result = fw::register_driver(DEVICE.as_ptr(), OPS.as_ptr(), 0o600, 0);
    if result != 0 {
        return;
    }
    INITIALIZED = true;
}
unsafe extern "C" fn device_open(_: u32) -> i32 {
    0
}
unsafe extern "C" fn device_close(_: u32) -> i32 {
    0
}
unsafe extern "C" fn device_read(_: u32, buffer: *mut u8, length: u32) -> i32 {
    if length < 32 || buffer.is_null() {
        return -22;
    }
    let words = [
        u32::from_le_bytes(*b"CBS1"),
        1,
        REGISTERED as u32,
        APP_ID,
        plugins::count() as u32,
        LAST_ERROR as u32,
        plugins::last_error() as u32,
        0x00010000,
        BUILD_VERSION,
    ];
    let size = if length >= 36 { 36 } else { 32 };
    ptr::copy_nonoverlapping(words.as_ptr() as *const u8, buffer, size);
    size as i32
}
unsafe extern "C" fn device_write(_: u32, buffer: *const u8, length: u32) -> i32 {
    if buffer.is_null() || length != 16 {
        return -22;
    }
    let mut words = [0u32; 4];
    ptr::copy_nonoverlapping(buffer, words.as_mut_ptr() as *mut u8, 16);
    if words[0] == u32::from_le_bytes(*b"CBK1") && words[1] == 1 && words[3] == 0 {
        return match crate::keyboard::request(words[2] as *const crate::keyboard::Request) {
            Ok(()) => 16,
            Err(e) => -(e as i32),
        };
    }
    if words[0] == u32::from_le_bytes(*b"CBR1") {
        return match plugins::register(words[1] as *const cube_sdk::PluginV1) {
            Ok(()) => 16,
            Err(e) => -(e as i32),
        };
    }
    if words[0] != u32::from_le_bytes(*b"CBH1") || words[1] != 1 {
        return -22;
    }
    if REGISTERED {
        return 16;
    }
    INJECT = true;
    if TIMER == 0 {
        TIMER = fw::timer_create(tick as *const () as u32, ui::PULSE_MS, 0);
    }
    if TIMER == 0 {
        INJECT = false;
        LAST_ERROR = -12;
        return -12;
    }
    16
}
unsafe extern "C" fn name() -> *const u8 {
    b"Cube\0".as_ptr()
}
unsafe extern "C" fn signal() -> i32 {
    0
}
unsafe extern "C" fn tick(_: u32) {
    if INJECT {
        INJECT = false;
        match inject() {
            Ok(()) => {
                REGISTERED = true;
                plugins::initialize();
            }
            Err(e) => LAST_ERROR = e,
        }
    }
    if REGISTERED {
        crate::keyboard::poll();
        ui::poll();
        if plugins::scan_pending() && ui::background_ready() {
            plugins::poll();
            // Import can change rows; commit once after the maintenance batch.
            ui::poll();
        }
    }
}
unsafe fn inject() -> Result<(), i32> {
    if fw::app_lookup(APP_ID) != 0 {
        return Err(-17);
    }
    for (i, descriptor) in DESCRIPTORS.iter_mut().enumerate() {
        descriptor[4] = PAGE_NAMES[i].as_ptr() as u32;
        descriptor[5] = (APP_ID << 16) | i as u32;
        descriptor[13] = signal as *const () as u32;
        descriptor[19] = ui::on_create as *const () as u32;
        descriptor[20] = ui::on_resume as *const () as u32;
        descriptor[21] = ui::on_foreground_data as *const () as u32; // +0x54
        descriptor[22] = signal as *const () as u32; // on_start, +0x58
        descriptor[23] = ui::on_pause as *const () as u32; // +0x5c
        descriptor[24] = ui::on_stop as *const () as u32; // +0x60
        descriptor[25] = ui::on_ui_destroy as *const () as u32; // +0x64
    }
    META[2] = PKG.as_ptr() as u32;
    META[3] = ICON.as_ptr() as u32;
    META[4] = APP_ID;
    META[7] = name as *const () as u32;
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
// Keep the fops layout explicit; NuttX registers this array by address and the
// module remains resident for the entire boot session.
const _: () = assert!(mem::size_of::<u32>() == 4);
