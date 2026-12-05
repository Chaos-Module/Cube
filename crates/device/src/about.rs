// SPDX-License-Identifier: AGPL-3.0-only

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
