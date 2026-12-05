// SPDX-License-Identifier: AGPL-3.0-only
use crate::firmware as fw;
use core::ptr;
use cube_sdk::{ROW_MARQUEE, ROW_TEXT, ROW_WRAP};

pub unsafe fn text_label(parent: u32, text: *const u8, width: i32, color: u32) -> u32 {
    let label = fw::label_create(parent);
    if label != 0 {
        fw::style_apply(label, fw::FONT_STYLE, 255, 0);
        fw::local_style(label, 88, color, 0);
        fw::label_long(label, 0);
        fw::size(label, width, fw::SIZE_CONTENT);
        fw::label_text(label, text);
        fw::clear_flag(label, 0x12);
    }
    label
}
pub unsafe fn style_row(object: u32, flags: u32) {
    if flags & (ROW_WRAP | ROW_MARQUEE) == 0 || flags & ROW_TEXT != 0 {
        return;
    }
    // The exact native row updater loads primary at +0x3c and text box at
    // +0x38. Do not guess the label by child order (trailing widgets vary).
    let primary = ptr::read_volatile((object + fw::ROW_PRIMARY_OFFSET) as *const u32);
    let text_box = ptr::read_volatile((object + fw::ROW_TEXT_OFFSET) as *const u32);
    if primary == 0 || text_box == 0 {
        return;
    }
    fw::label_long(primary, if flags & ROW_MARQUEE != 0 { 3 } else { 0 });
    fw::height(
        primary,
        if flags & ROW_MARQUEE != 0 {
            48
        } else {
            fw::SIZE_CONTENT
        },
    );
    fw::row_layout(object);
    fw::layout(object);
    let mut area = [0i32; 4];
    fw::coords(text_box, area.as_mut_ptr());
    fw::height(object, (area[3] - area[1] + 1 + 32).max(112));
    fw::row_layout(object);
}

pub unsafe fn page_number(desc: u32) -> Option<usize> {
    if desc == 0 {
        return None;
    }
    let key = ptr::read_volatile((desc + fw::PAGE_KEY_OFFSET) as *const u32);
    let page = (key & 65535) as usize;
    if key >> 16 == crate::ipc::APP_ID && page < crate::ui::PAGE_COUNT {
        Some(page)
    } else {
        None
    }
}
pub unsafe fn page_root(desc: u32) -> u32 {
    ptr::read_volatile((desc + fw::PAGE_ROOT_OFFSET) as *const u32)
}
pub fn page_key(page: usize) -> u32 {
    (crate::ipc::APP_ID << 16) | page as u32
}

pub unsafe fn create_header(parent: u32) -> u32 {
    let header = fw::object_create(parent, 0);
    if header != 0 {
        for property in [0x10, 0x11, 0x12, 0x13, 0x30] {
            fw::local_style(header, property, 0, 0);
        }
        fw::local_style(header, 29, 0, 0);
        fw::clear_flag(header, 0x12);
        fw::size(header, fw::SCREEN_WIDTH, fw::SIZE_CONTENT);
        fw::align(header, 2, 0, 8);
    }
    header
}

pub unsafe fn create_icon(parent: u32, path: *const u8) -> u32 {
    let image = fw::image_create(parent, 0);
    if image != 0 {
        fw::image_source(image, path);
        fw::size(image, 90, 90);
        fw::align(image, 2, 0, 0);
    }
    image
}

pub unsafe fn create_version(parent: u32, text: *const u8) -> u32 {
    let version = text_label(parent, text, fw::TEXT_WIDTH, 0x888888);
    if version != 0 {
        fw::local_style(version, 94, 2, 0);
        fw::align(version, 2, 0, 96);
    }
    version
}

pub unsafe fn create_content(root: u32, keyboard: bool) -> u32 {
    let content = fw::content_create(root);
    if content != 0 {
        fw::size(content, fw::SCREEN_WIDTH, fw::CONTENT_HEIGHT);
        fw::align(content, 2, 0, 56);
        fw::content_pad(content, if keyboard { 0 } else { 32 }, 0);
        if keyboard {
            fw::clear_flag(content, 0x10);
        }
    }
    content
}
