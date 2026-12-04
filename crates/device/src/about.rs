// SPDX-License-Identifier: AGPL-3.0-only
use crate::firmware as fw;

// Edit the content here. Adding a value or section needs no coordinates or rows.
pub const NAME: &[u8] = b"Cube\0";
pub struct Section {
    pub heading: &'static [u8],
    pub values: &'static [&'static [u8]],
}
pub const SECTIONS: &[Section] = &[
    Section {
        heading: b"developers\0",
        values: &[b"@Lhy\0"],
    },
    Section {
        heading: b"License\0",
        values: &[concat!(env!("CARGO_PKG_LICENSE"), "\0").as_bytes()],
    },
];
pub const VERSION: &[u8] = concat!("v", env!("CARGO_PKG_VERSION"), "\0").as_bytes();

const WIDTH: i32 = 336;
const TEXT_WIDTH: i32 = 304;
const ICON_SIZE: i32 = 96;
const HEADING_COLOR: u32 = 0x909098;
const VALUE_COLOR: u32 = 0xffffff;
const NAME_GAP: i32 = 12;
const VERSION_GAP: i32 = 6;
const SECTION_GAP: i32 = 28;
const VALUE_GAP: i32 = 6;

unsafe fn label(parent: u32, text: &[u8], color: u32, previous: u32, gap: i32) -> u32 {
    let label = fw::label_create(parent);
    if label == 0 {
        return previous;
    }
    fw::style_apply(label, 0x2010ce5c, 255, 0);
    fw::local_style(label, 88, color, 0);
    fw::local_style(label, 94, 2, 0);
    fw::label_long(label, 0);
    fw::size(label, TEXT_WIDTH, fw::SIZE_CONTENT);
    fw::label_text(label, text.as_ptr());
    fw::clear_flag(label, 0x12);
    fw::layout(label);
    if previous != 0 {
        fw::layout(previous);
        fw::align_to(label, previous, 14, 0, gap);
    } else {
        fw::align(label, 2, 0, gap);
    }
    fw::layout(label);
    label
}

pub unsafe fn create(parent: u32) -> u32 {
    let body = fw::object_create(parent, 0);
    if body == 0 {
        return 0;
    }
    for prop in [0x10, 0x11, 0x12, 0x13, 0x30] {
        fw::local_style(body, prop, 0, 0);
    }
    fw::local_style(body, 29, 0, 0);
    fw::clear_flag(body, 0x12);
    fw::size(body, WIDTH, fw::SIZE_CONTENT);
    fw::align(body, 2, 0, 8);
    let image = fw::image_create(body, 0);
    if image != 0 {
        fw::image_source(image, b"/data/cube/icon.bin\0".as_ptr());
        fw::size(image, ICON_SIZE, ICON_SIZE);
        fw::align(image, 2, 0, 8);
        fw::layout(image);
    }
    let name = label(body, NAME, VALUE_COLOR, image, NAME_GAP);
    let mut previous = label(body, VERSION, HEADING_COLOR, name, VERSION_GAP);
    for section in SECTIONS {
        previous = label(body, section.heading, HEADING_COLOR, previous, SECTION_GAP);
        for value in section.values {
            previous = label(body, value, VALUE_COLOR, previous, VALUE_GAP);
        }
    }
    fw::layout(body);
    body
}
