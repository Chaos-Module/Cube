// SPDX-License-Identifier: AGPL-3.0-only
// Exact .043 ABI, adapted from Chaos b2dcd6b and Cube f575159.
pub mod fwaddr;
pub mod honeycomb;
mod signatures;

use crate::mem::{rd32, safe_ptr};
use core::mem::transmute;

pub const LV_OBJ_FLAG_CLICKABLE: u32 = 0x2;
pub const LV_OBJ_FLAG_SCROLLABLE: u32 = 0x10;
pub const LV_OBJ_FLAG_SCROLL_CHAIN: u32 = 0x300;
pub const LV_OBJ_FLAG_GESTURE_BUBBLE: u32 = 0x8000;

macro_rules! call {
    ($name:ident,$address:expr,($($arg:ident:$ty:ty),*)->$ret:ty) => {
        pub unsafe fn $name($($arg:$ty),*) -> $ret {
            let f: unsafe extern "C" fn($($ty),*) -> $ret = transmute($address as usize);
            f($($arg),*)
        }
    }
}
call!(timer_create,0x0c587ed1,(cb:u32,period:u32,data:u32)->u32);
call!(timer_set_period,0x0c16d545,(timer:u32,period:u32)->());
// Reviewed .043 lv_timer_del symbol and Chaos bridge/bridge.c L2_TIMER_DELETE.
// The exact thunk is fingerprinted; the scheduler itself is modeled in tests.
call!(timer_delete,0x0c588129,(timer:u32)->());
call!(obj_add_event,0x0c5883f1,(object:u32,cb:u32,filter:u32,data:u32)->u32);
call!(obj_delete,0x0c588de9,(object:u32)->());
call!(event_get_code,0x0c588211,(event:u32)->u32);
call!(obj_invalidate,0x0c10cbb5,(object:u32)->u32);
call!(obj_child_count,0x0c5881d9,(object:u32)->i32);
call!(obj_get_child,0x0c5886e1,(object:u32,index:u32)->u32);
call!(obj_clear_flag,0x0c5891b1,(object:u32,flags:u32)->u32);
call!(obj_add_flag,0x0c588961,(object:u32,flags:u32)->u32);
call!(native_preference,0x0c514361,()->u32);
call!(native_select,0x0c514301,(preference:u32,notify:u32)->u32);
call!(open,0x0c1d0a29,(path:*const u8,flags:u32,mode:u32)->i32);
call!(read,0x0c1d129d,(fd:i32,buffer:*mut u8,count:u32)->i32);
call!(write,0x0c1d2641,(fd:i32,buffer:*const u8,count:u32)->i32);
call!(close,0x0c1b9e49,(fd:i32)->i32);
call!(fsync,0x0c1d2a7d,(fd:i32)->i32);
call!(rename,0x0c1d12e9,(source:*const u8,target:*const u8)->i32);
call!(remove,0x0c1eabe1,(path:*const u8)->i32);

pub unsafe fn identity_matches() -> bool {
    signatures::SIGNATURES.iter().all(|(address, bytes)| {
        bytes.iter().enumerate().all(|(i, expected)| {
            core::ptr::read_volatile((*address as *const u8).add(i)) == *expected
        })
    })
}

pub unsafe fn timer_period_of(timer: u32) -> u32 {
    if safe_ptr(timer) {
        rd32(timer as *const u32)
    } else {
        0
    }
}

pub unsafe fn timer_is_owned(timer: u32, callback: u32) -> bool {
    safe_ptr(timer) && rd32((timer + 8) as *const u32) == callback
}

pub unsafe fn timer_delete_owned(timer: u32, callback: u32) -> bool {
    if !timer_is_owned(timer, callback) {
        return false;
    }
    timer_delete(timer);
    true
}

pub unsafe fn screen_is_on() -> bool {
    core::ptr::read_volatile((0x2013f368u32 + 0x86a) as *const u8) == 2
}

pub unsafe fn obj_is_child_of(parent: u32, object: u32) -> bool {
    if !safe_ptr(parent) || !safe_ptr(object) {
        return false;
    }
    let n = obj_child_count(parent);
    (1..=24).contains(&n) && (0..n as u32).any(|i| obj_get_child(parent, i) == object)
}

pub fn capture_now_ms() -> u32 {
    #[repr(C, align(8))]
    struct Timespec {
        sec: i64,
        nsec: i32,
        pad: i32,
    }
    let mut ts = Timespec {
        sec: 0,
        nsec: 0,
        pad: 0,
    };
    unsafe {
        let get: unsafe extern "C" fn(i32, *mut Timespec) -> i32 = transmute(0x0c201fe1usize);
        if get(1, &mut ts) != 0 {
            return 0;
        }
    }
    (ts.sec as u32)
        .wrapping_mul(1000)
        .wrapping_add(ts.nsec as u32 / 1_000_000)
}
