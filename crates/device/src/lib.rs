#![no_std]
#![allow(static_mut_refs)]
include!(concat!(env!("OUT_DIR"), "/target.rs"));
mod about;
mod firmware;
mod ipc;
use port::keyboard;
mod plugins;
mod storage;
mod ui;

#[no_mangle]
pub unsafe extern "C" fn cube_module_ctor() {
    ipc::initialize();
}
#[used]
#[link_section = ".init_array"]
static CTOR: unsafe extern "C" fn() = cube_module_ctor;
#[no_mangle]
pub unsafe extern "C" fn module_main() -> i32 {
    cube_module_ctor();
    0
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {
        core::hint::spin_loop();
    }
}
