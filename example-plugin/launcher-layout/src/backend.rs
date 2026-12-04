// SPDX-License-Identifier: AGPL-3.0-only
use crate::{desktop_scale as rw, fw_api as fw, honeycomb, mode::Mode};

static mut APPLIED: Mode = Mode::Original;
static mut RESTORING: bool = false;

pub unsafe fn preference() -> Option<u8> {
    let value = fw::native_preference();
    if value <= 2 {
        Some(value as u8)
    } else {
        None
    }
}

pub unsafe fn apply(mode: Mode) -> bool {
    if APPLIED == mode && !RESTORING {
        return true;
    }
    // Always give the previous controller its objects before another writer
    // takes over. This runs on a timer, never inside a radio event dispatch.
    if !honeycomb::shutdown() {
        return false;
    }
    fw::honeycomb::rw_button_restore();
    rw::set_all(false);
    rw::reapply_now();
    if !rw::restored() {
        RESTORING = true;
        return false;
    }
    RESTORING = false;
    APPLIED = Mode::Original;
    if mode == Mode::Original {
        return true;
    }

    // RW's affine tables require native grid 0. Select it for both layouts so
    // installing while the firmware is in its vertical list also works.
    if fw::native_preference() != 0 {
        fw::native_select(0, 1);
        return false; // Setter can rebuild the grid; re-resolve next UI turn.
    }
    match mode {
        Mode::Honeycomb => {
            honeycomb::set_enabled(true);
            honeycomb::reapply_now();
        }
        Mode::Rw => {
            rw::set_all(true); // Scaling, pitch and inset are inseparable.
            rw::reapply_now();
            fw::honeycomb::rw_button_hide();
        }
        Mode::Original => {}
    }
    APPLIED = mode;
    true
}

pub unsafe fn poll() -> bool {
    match APPLIED {
        Mode::Honeycomb => {
            honeycomb::tick();
            !honeycomb::failed()
        }
        Mode::Rw => {
            rw::tick();
            fw::honeycomb::rw_button_hide();
            true
        }
        Mode::Original => true,
    }
}

pub unsafe fn restore(native: Option<u8>) -> bool {
    if !apply(Mode::Original) {
        return false;
    }
    // Once geometry and callbacks are stock again, give the user back their
    // original native layout preference as well.
    if let Some(saved) = native {
        if preference() != Some(saved) {
            fw::native_select(saved as u32, 1);
            return preference() == Some(saved);
        }
    }
    true
}
