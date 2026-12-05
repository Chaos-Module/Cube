#![no_std]
#![allow(static_mut_refs)]
mod about;
mod directory;
mod firmware;
mod ipc;
mod keyboard;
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
