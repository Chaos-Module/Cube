// SPDX-License-Identifier: AGPL-3.0-only
use crate::firmware as fw;
use core::slice;
use cube_core::Error;
use cube_sdk::{
    DirectoryEntryV1, DATA_RELATIVE_PATH_BYTES, DIRECTORY_FILE, DIRECTORY_FOLDER,
    DIRECTORY_NAME_BYTES, DIRECTORY_OTHER, DIRECTORY_PAGE_ROWS,
};

const RECORD_BYTES: usize = 1 + DIRECTORY_NAME_BYTES;
const OPEN_DIRECTORY_NOFOLLOW: u32 = 0x1c01;
const DATA_ROOT: &[u8] = b"/data";

pub unsafe fn read(
    path: *const u8,
    path_length: u32,
    offset: u32,
    rows: *mut DirectoryEntryV1,
    capacity: u32,
) -> i32 {
    if path_length as usize > DATA_RELATIVE_PATH_BYTES
        || (path.is_null() && path_length != 0)
        || rows.is_null()
        || !(1..=DIRECTORY_PAGE_ROWS).contains(&capacity)
    {
        return -(Error::Bounds as i32);
    }
    let path = if path_length == 0 {
        &[]
    } else {
        slice::from_raw_parts(path, path_length as usize)
    };
    let output = slice::from_raw_parts_mut(rows, capacity as usize);
    match read_page(path, offset, output) {
        Ok(count) => count as i32,
        Err(error) => -(error as i32),
    }
}

unsafe fn read_page(
    path: &[u8],
    offset: u32,
    rows: &mut [DirectoryEntryV1],
) -> Result<usize, Error> {
    let mut components = path.split(|&byte| byte == b'/');
    if !path.is_empty() && !components.clone().all(valid_component) {
        return Err(Error::UnsafeEntry);
    }
    let mut absolute = [0; DATA_ROOT.len() + 1 + DATA_RELATIVE_PATH_BYTES + 1];
    absolute[..DATA_ROOT.len()].copy_from_slice(DATA_ROOT);
    let mut end = DATA_ROOT.len();
    if !path.is_empty() {
        for component in &mut components {
            // Verify every parent component with the target's directory and
            // no-follow flags before opening the requested page.
            let parent = open(&absolute)?;
            close(parent)?;
            absolute[end] = b'/';
            end += 1;
            absolute[end..end + component.len()].copy_from_slice(component);
            end += component.len();
        }
    }
    let fd = open(&absolute)?;
    let result = read_records(fd, offset, rows);
    close(fd)?;
    result
}

fn valid_component(name: &[u8]) -> bool {
    !name.is_empty()
        && name.len() < DIRECTORY_NAME_BYTES
        && name != b"."
        && name != b".."
        && !name
            .iter()
            .any(|&byte| byte == b'/' || byte.is_ascii_control())
}

unsafe fn open(path: &[u8]) -> Result<i32, Error> {
    let fd = fw::open(path.as_ptr(), OPEN_DIRECTORY_NOFOLLOW, 0);
    if fd < 0 {
        Err(Error::Io)
    } else {
        Ok(fd)
    }
}

unsafe fn close(fd: i32) -> Result<(), Error> {
    if fw::close(fd) != 0 {
        return Err(Error::Io);
    }
    Ok(())
}

unsafe fn read_records(
    fd: i32,
    mut offset: u32,
    rows: &mut [DirectoryEntryV1],
) -> Result<usize, Error> {
    let mut count = 0;
    let mut record = [0; RECORD_BYTES];
    while count < rows.len() {
        match fw::read(fd, record.as_mut_ptr(), RECORD_BYTES as u32) {
            0 => break,
            size if size == RECORD_BYTES as i32 => {}
            _ => return Err(Error::Io),
        }
        let end = record[1..]
            .iter()
            .position(|&byte| byte == 0)
            .ok_or(Error::Io)?;
        let name = &record[1..1 + end];
        if name == b"." || name == b".." {
            continue;
        }
        if name.is_empty() || name.contains(&b'/') {
            return Err(Error::Io);
        }
        if offset != 0 {
            offset -= 1;
            continue;
        }
        let kind = match record[0] {
            4 => DIRECTORY_FOLDER,
            8 => DIRECTORY_FILE,
            _ => DIRECTORY_OTHER,
        };
        rows[count] = DirectoryEntryV1 {
            kind,
            name: [0; DIRECTORY_NAME_BYTES],
        };
        rows[count].name[..name.len()].copy_from_slice(name);
        count += 1;
    }
    Ok(count)
}
