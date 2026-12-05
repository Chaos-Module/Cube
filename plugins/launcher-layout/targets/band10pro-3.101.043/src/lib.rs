// SPDX-License-Identifier: AGPL-3.0-only
#![cfg_attr(not(test), no_std)]
#![allow(static_mut_refs)]

mod backend;
mod desktop_scale;
mod fw_api;
#[cfg(test)]
#[path = "../tests/geometry.rs"]
mod geometry_tests;
mod honeycomb;
#[allow(dead_code)]
mod honeycomb_layout;
mod mem;
mod mode;
mod settings;

use core::{mem::size_of, ptr};
use cube_sdk::{HostV1, PluginV1, UiV1, ABI_V1, DESCRIPTOR_MAGIC, ROW_CHECKED, ROW_RADIO};
use mode::{Choice, Mode};

#[macro_export]
macro_rules! st_rd {
    ($s:ident) => {
        core::ptr::read_volatile(core::ptr::addr_of!($s))
    };
}
#[macro_export]
macro_rules! st_wr {
    ($s:ident,$v:expr) => {
        core::ptr::write_volatile(core::ptr::addr_of_mut!($s), $v)
    };
}

static mut HOST: *const HostV1 = ptr::null();
static mut ACTIVE: bool = false;
static mut TIMER: u32 = 0;
static mut CHOICE: Choice = Choice {
    mode: Mode::Original,
    native: None,
};
static mut DIRTY: bool = false;
static mut REGISTERED: bool = false;

unsafe fn redraw() {
    if ACTIVE && !HOST.is_null() {
        ((*HOST).redraw)((*HOST).owner);
    }
}

unsafe extern "C" fn activate(host: *const HostV1) -> i32 {
    if host.is_null() || (*host).size != size_of::<HostV1>() as u32 || (*host).abi != ABI_V1 {
        return -1;
    }
    if ACTIVE {
        return if HOST == host { 0 } else { -1 };
    }
    // Check firmware bytes before any firmware call, allocation or RAM access.
    if !fw_api::identity_matches() {
        return -2;
    }
    let timer = fw_api::timer_create(poll as *const () as u32, 50, 0);
    if timer == 0 {
        return -3;
    }
    if !fw_api::timer_is_owned(timer, poll as *const () as u32)
        || fw_api::timer_period_of(timer) != 50
    {
        fw_api::timer_delete_owned(timer, poll as *const () as u32);
        return -3;
    }
    CHOICE = settings::load();
    DIRTY = false;
    HOST = host;
    TIMER = timer;
    ACTIVE = true;
    0
}

unsafe extern "C" fn deactivate() -> i32 {
    if !ACTIVE {
        return 0;
    }
    // A failure keeps the host/timer alive; the following owner turn can retry
    // a transition, and Cube must not treat the generation as deactivated.
    if !backend::restore(CHOICE.native) {
        return -1;
    }
    CHOICE.native = None;
    // Keep the desired mode for the next enable/reboot, but never lose a recent
    // radio choice if Cube is disabled before the persistence timer runs.
    if !settings::save(CHOICE) {
        DIRTY = true;
        return -2;
    }
    if !fw_api::timer_delete_owned(TIMER, poll as *const () as u32) {
        return -3;
    }
    TIMER = 0;
    ACTIVE = false;
    HOST = ptr::null();
    DIRTY = false;
    0
}

unsafe extern "C" fn title(page: u32) -> *const u8 {
    if page == 0 {
        "应用列表\0".as_ptr()
    } else {
        b"\0".as_ptr()
    }
}

unsafe extern "C" fn render(page: u32, ui: *const UiV1) -> i32 {
    if !ACTIVE
        || page != 0
        || ui.is_null()
        || (*ui).size != size_of::<UiV1>() as u32
        || (*ui).abi != ABI_V1
        || HOST.is_null()
        || (*ui).owner != (*HOST).owner
    {
        return -1;
    }
    let rows: [(Mode, &[u8]); 3] = [
        (Mode::Honeycomb, "蜂窝列表\0".as_bytes()),
        (Mode::Rw, "RW列表\0".as_bytes()),
        (Mode::Original, "原版列表\0".as_bytes()),
    ];
    for (i, (mode, text)) in rows.iter().enumerate() {
        let flags = ROW_RADIO | if CHOICE.mode == *mode { ROW_CHECKED } else { 0 };
        if ((*ui).row)(
            (*ui).parent,
            text.as_ptr(),
            ptr::null(),
            i as u32 + 1,
            flags,
        ) == 0
        {
            return -2;
        }
    }
    0
}

unsafe extern "C" fn event(page: u32, action: u32) -> i32 {
    if !ACTIVE || page != 0 {
        return -1;
    }
    let Some(mode) = Mode::action(action) else {
        return -1;
    };
    if CHOICE.mode != mode {
        CHOICE.mode = mode;
        DIRTY = true;
        if TIMER != 0 {
            fw_api::timer_set_period(TIMER, 50);
        }
        redraw();
    }
    // Clicking the selected radio never unchecks it. Object mutation, disk
    // writes, native selection and hook takeover are deferred to poll().
    0
}

unsafe extern "C" fn poll(_timer: u32) {
    if !ACTIVE || HOST.is_null() {
        return;
    }
    if CHOICE.mode != Mode::Original && CHOICE.native.is_none() {
        let Some(native) = backend::preference() else {
            return;
        };
        CHOICE.native = Some(native);
        DIRTY = true;
    }
    // Save the original native preference before overriding it. Failed writes
    // are retried without changing the user's current launcher.
    if DIRTY {
        if !settings::save(CHOICE) {
            return;
        }
        DIRTY = false;
    }
    if CHOICE.mode == Mode::Original {
        if !backend::restore(CHOICE.native) {
            return;
        }
        if CHOICE.native.take().is_some() {
            DIRTY = true;
        }
    } else if backend::apply(CHOICE.mode) && !backend::poll() {
        // A geometry/capacity fault must leave the radio and launcher agreeing.
        CHOICE.mode = Mode::Original;
        DIRTY = true;
        redraw();
    }
    if TIMER != 0 {
        fw_api::timer_set_period(
            TIMER,
            if CHOICE.mode == Mode::Original && !DIRTY {
                1000
            } else {
                50
            },
        );
    }
}

#[export_name = "cube_plugin"]
static DESCRIPTOR: PluginV1 = PluginV1 {
    size: size_of::<PluginV1>() as u32,
    magic: DESCRIPTOR_MAGIC,
    abi: ABI_V1,
    id: b"launcher-layout\0".as_ptr(),
    page_count: 1,
    activate: Some(activate),
    deactivate: Some(deactivate),
    title: Some(title),
    render: Some(render),
    event: Some(event),
};

#[no_mangle]
pub unsafe extern "C" fn cube_module_ctor() {
    #[cfg(target_arch = "arm")]
    if !REGISTERED && cube_sdk::register_043(&DESCRIPTOR) == 0 {
        REGISTERED = true;
    }
}
#[used]
#[link_section = ".init_array"]
static CTOR: unsafe extern "C" fn() = cube_module_ctor;
#[no_mangle]
pub unsafe extern "C" fn module_main() -> i32 {
    cube_module_ctor();
    if REGISTERED {
        0
    } else {
        -1
    }
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {
        core::hint::spin_loop();
    }
}
