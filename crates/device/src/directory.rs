// SPDX-License-Identifier: AGPL-3.0-only
use crate::firmware as fw;
use core::slice;
use cube_core::Error;
use cube_sdk::{
    DirectoryEntryV1, DATA_RELATIVE_PATH_BYTES, DIRECTORY_FILE, DIRECTORY_FOLDER,
    DIRECTORY_NAME_BYTES, DIRECTORY_OTHER, DIRECTORY_PAGE_ROWS, FILE_PREVIEW_BYTES,
};

const RECORD_BYTES: usize = 1 + DIRECTORY_NAME_BYTES;
const OPEN_DIRECTORY_NOFOLLOW: u32 = 0x1c01;
const OPEN_PREVIEW: u32 = 0x1041; // read-only, no-follow, nonblocking
const DATA_ROOT: &[u8] = b"/data";
type AbsolutePath = [u8; DATA_ROOT.len() + 1 + DATA_RELATIVE_PATH_BYTES + 1];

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
    let (absolute, _) = directory_path(path)?;
    let fd = open(&absolute, OPEN_DIRECTORY_NOFOLLOW)?;
    let result = read_records(fd, offset, rows);
    close(fd)?;
    result
}

pub unsafe fn read_preview(
    path: *const u8,
    path_length: u32,
    output: *mut u8,
    capacity: u32,
) -> i32 {
    if path_length == 0
        || path_length as usize > DATA_RELATIVE_PATH_BYTES
        || path.is_null()
        || output.is_null()
        || !(1..=FILE_PREVIEW_BYTES).contains(&capacity)
    {
        return -(Error::Bounds as i32);
    }
    let file = open_regular_file(slice::from_raw_parts(path, path_length as usize));
    match file.and_then(|fd| {
        let result = read_bytes(fd, slice::from_raw_parts_mut(output, capacity as usize));
        close(fd)?;
        result
    }) {
        Ok(count) => count as i32,
        Err(error) => -(error as i32),
    }
}

unsafe fn open_regular_file(path: &[u8]) -> Result<i32, Error> {
    let (parent, name) = match path.iter().rposition(|&byte| byte == b'/') {
        Some(0) => return Err(Error::UnsafeEntry),
        Some(index) => (&path[..index], &path[index + 1..]),
        None => (b"".as_slice(), path),
    };
    if !valid_component(name) {
        return Err(Error::UnsafeEntry);
    }
    let (mut absolute, mut end) = directory_path(parent)?;
    let directory = open(&absolute, OPEN_DIRECTORY_NOFOLLOW)?;
    let kind = find_kind(directory, name);
    close(directory)?;
    if kind? != DIRECTORY_FILE {
        return Err(Error::UnsafeEntry);
    }
    append_component(&mut absolute, &mut end, name);
    open(&absolute, OPEN_PREVIEW)
}

unsafe fn find_kind(fd: i32, name: &[u8]) -> Result<u8, Error> {
    let mut record = [0; RECORD_BYTES];
    while let Some((entry_name, kind)) = read_record(fd, &mut record)? {
        if name == entry_name {
            return Ok(kind);
        }
    }
    Err(Error::NotFound)
}

unsafe fn directory_path(path: &[u8]) -> Result<(AbsolutePath, usize), Error> {
    let components = path.split(|&byte| byte == b'/');
    if !path.is_empty() && !components.clone().all(valid_component) {
        return Err(Error::UnsafeEntry);
    }
    let mut absolute: AbsolutePath = [0; DATA_ROOT.len() + DATA_RELATIVE_PATH_BYTES + 2];
    absolute[..DATA_ROOT.len()].copy_from_slice(DATA_ROOT);
    let mut end = DATA_ROOT.len();
    if !path.is_empty() {
        for component in components {
            close(open(&absolute, OPEN_DIRECTORY_NOFOLLOW)?)?;
            append_component(&mut absolute, &mut end, component);
        }
    }
    Ok((absolute, end))
}

fn append_component(path: &mut AbsolutePath, end: &mut usize, component: &[u8]) {
    path[*end] = b'/';
    let start = *end + 1;
    *end = start + component.len();
    path[start..*end].copy_from_slice(component);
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

unsafe fn open(path: &[u8], flags: u32) -> Result<i32, Error> {
    let fd = fw::open(path.as_ptr(), flags, 0);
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
        let Some((name, kind)) = read_record(fd, &mut record)? else {
            break;
        };
        if name == b"." || name == b".." {
            continue;
        }
        if offset != 0 {
            offset -= 1;
            continue;
        }
        rows[count] = DirectoryEntryV1 {
            kind,
            name: [0; DIRECTORY_NAME_BYTES],
        };
        rows[count].name[..name.len()].copy_from_slice(name);
        count += 1;
    }
    Ok(count)
}

unsafe fn read_record(
    fd: i32,
    record: &mut [u8; RECORD_BYTES],
) -> Result<Option<(&[u8], u8)>, Error> {
    match fw::read(fd, record.as_mut_ptr(), RECORD_BYTES as u32) {
        0 => return Ok(None),
        size if size == RECORD_BYTES as i32 => {}
        _ => return Err(Error::Io),
    }
    let end = record[1..]
        .iter()
        .position(|&byte| byte == 0)
        .ok_or(Error::Io)?;
    let name = &record[1..1 + end];
    if name.is_empty() || name.contains(&b'/') {
        return Err(Error::Io);
    }
    let kind = match record[0] {
        4 => DIRECTORY_FOLDER,
        8 => DIRECTORY_FILE,
        _ => DIRECTORY_OTHER,
    };
    Ok(Some((name, kind)))
}

unsafe fn read_bytes(fd: i32, output: &mut [u8]) -> Result<usize, Error> {
    let mut filled = 0;
    while filled < output.len() {
        let tail = &mut output[filled..];
        let count = fw::read(fd, tail.as_mut_ptr(), tail.len() as u32);
        if count == 0 {
            break;
        }
        if count < 0 || count as usize > tail.len() {
            return Err(Error::Io);
        }
        filled += count as usize;
    }
    Ok(filled)
}
