#![no_std]

pub mod archive;
pub mod elf;
pub mod manifest;
pub mod memory;

pub const TARGET: &str = "band10pro-3.101.043";
pub const AP_SHA256: [u8; 32] = [
    0x51, 0x93, 0x07, 0x67, 0x56, 0x65, 0xe4, 0x86, 0x6d, 0x72, 0x2a, 0x81, 0x19, 0xa9, 0x85, 0x89,
    0xc3, 0x97, 0xb6, 0x14, 0xac, 0x32, 0x94, 0xcb, 0x87, 0xbf, 0xc8, 0x6d, 0xe4, 0x57, 0x56, 0xec,
];
pub const MAX_PLUGINS: usize = 64;
pub const MAX_DEPTH: usize = 8;
pub const MAX_PACKAGE: u32 = 4 * 1024 * 1024;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(i32)]
pub enum Error {
    Io = 1,
    Bounds,
    ZipFormat,
    UnsupportedCompression,
    UnsafeEntry,
    DuplicateEntry,
    MissingEntry,
    Checksum,
    Manifest,
    Target,
    Abi,
    Icon,
    Elf,
    UndefinedSymbol,
    Relocation,
    Exists,
    Capacity,
    Registration,
    Activation,
    Busy,
    NotFound,
    Version,
    Memory,
}

pub trait ReadAt {
    fn len(&self) -> u32;
    fn read_at(&mut self, offset: u32, output: &mut [u8]) -> Result<(), Error>;
    fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

pub fn u16le(b: &[u8], p: usize) -> u16 {
    u16::from_le_bytes([b[p], b[p + 1]])
}
pub fn u32le(b: &[u8], p: usize) -> u32 {
    u32::from_le_bytes([b[p], b[p + 1], b[p + 2], b[p + 3]])
}
pub fn checked_range(offset: u32, length: u32, end: u32) -> Result<(), Error> {
    match offset.checked_add(length) {
        Some(n) if n <= end => Ok(()),
        _ => Err(Error::Bounds),
    }
}

pub fn crc32(mut state: u32, bytes: &[u8]) -> u32 {
    for &byte in bytes {
        state ^= byte as u32;
        for _ in 0..8 {
            state = (state >> 1) ^ (0xedb88320 & (0u32.wrapping_sub(state & 1)));
        }
    }
    state
}

pub fn valid_id(id: &[u8]) -> bool {
    !id.is_empty()
        && id.len() <= 31
        && ![b"modules".as_slice(), b"plugin", b"archive"].contains(&id)
        && id[0].is_ascii_lowercase()
        && id
            .iter()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_' || *c == b'-')
}

pub fn cstr(bytes: &[u8]) -> &[u8] {
    &bytes[..bytes.iter().position(|b| *b == 0).unwrap_or(bytes.len())]
}

pub mod input;
mod pinyin_data;
