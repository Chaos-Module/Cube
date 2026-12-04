use crate::manifest::{Manifest, MANIFEST_SIZE};
use crate::{checked_range, crc32, u16le, u32le, Error, ReadAt, MAX_PACKAGE};
use sha2::{Digest, Sha256};

pub const NAMES: [&[u8]; 4] = [b"manifest.cbm", b"icon.bin", b"module.ko", b"manifest.json"];
#[derive(Clone, Copy, Debug, Default)]
pub struct Entry {
    pub offset: u32,
    pub size: u32,
    pub crc: u32,
}
#[derive(Clone, Copy, Debug)]
pub struct Package {
    pub manifest: Manifest,
    pub entries: [Entry; 4],
    pub count: usize,
}

fn read<R: ReadAt>(r: &mut R, offset: u32, out: &mut [u8]) -> Result<(), Error> {
    checked_range(offset, out.len() as u32, r.len())?;
    r.read_at(offset, out)
}

// A deliberately small ZIP profile: exact top-level names, STORED, no extras,
// comments, descriptors, encryption, ZIP64 or multi-disk archives. The same parser
// runs on the desktop and device; no input path becomes an extraction path.
pub fn inspect<R: ReadAt>(r: &mut R) -> Result<Package, Error> {
    let length = r.len();
    if !(22..=MAX_PACKAGE).contains(&length) {
        return Err(Error::Bounds);
    }
    let mut end = [0u8; 22];
    read(r, length - 22, &mut end)?;
    if u32le(&end, 0) != 0x06054b50
        || u16le(&end, 4) != 0
        || u16le(&end, 6) != 0
        || u16le(&end, 20) != 0
        || u16le(&end, 8) != u16le(&end, 10)
    {
        return Err(Error::ZipFormat);
    }
    let count = u16le(&end, 10) as usize;
    if !(3..=4).contains(&count) {
        return Err(Error::MissingEntry);
    }
    let cd_size = u32le(&end, 12);
    let cd_start = u32le(&end, 16);
    if cd_start.checked_add(cd_size) != Some(length - 22) {
        return Err(Error::ZipFormat);
    }
    let mut entries = [Entry::default(); 4];
    let mut present = 0u8;
    let mut cursor = cd_start;
    let mut next_local = 0u32;
    for _ in 0..count {
        let mut central = [0u8; 46];
        read(r, cursor, &mut central)?;
        if u32le(&central, 0) != 0x02014b50
            || u16le(&central, 8) & !0x0800 != 0
            || u16le(&central, 34) != 0
        {
            return Err(Error::ZipFormat);
        }
        if u16le(&central, 10) != 0 {
            return Err(Error::UnsupportedCompression);
        }
        let n = u16le(&central, 28) as usize;
        if n == 0 || n > 32 || u16le(&central, 30) != 0 || u16le(&central, 32) != 0 {
            return Err(Error::UnsafeEntry);
        }
        let mut name = [0u8; 32];
        read(r, cursor + 46, &mut name[..n])?;
        let index = NAMES
            .iter()
            .position(|allowed| *allowed == &name[..n])
            .ok_or(Error::UnsafeEntry)?;
        if present & (1 << index) != 0 {
            return Err(Error::DuplicateEntry);
        }
        let size = u32le(&central, 24);
        if size == 0 || size != u32le(&central, 20) || size > MAX_PACKAGE {
            return Err(Error::ZipFormat);
        }
        let local = u32le(&central, 42);
        if local != next_local {
            return Err(Error::ZipFormat);
        }
        let mut header = [0u8; 30];
        read(r, local, &mut header)?;
        if u32le(&header, 0) != 0x04034b50
            || u16le(&header, 6) != u16le(&central, 8)
            || u16le(&header, 8) != 0
            || u16le(&header, 26) as usize != n
            || u16le(&header, 28) != 0
            || u32le(&header, 14) != u32le(&central, 16)
            || u32le(&header, 18) != size
            || u32le(&header, 22) != size
        {
            return Err(Error::ZipFormat);
        }
        let mut local_name = [0u8; 32];
        read(r, local + 30, &mut local_name[..n])?;
        if local_name[..n] != name[..n] {
            return Err(Error::UnsafeEntry);
        }
        let data = local.checked_add(30 + n as u32).ok_or(Error::Bounds)?;
        checked_range(data, size, cd_start)?;
        entries[index] = Entry {
            offset: data,
            size,
            crc: u32le(&central, 16),
        };
        next_local = data + size;
        present |= 1 << index;
        cursor = cursor.checked_add(46 + n as u32).ok_or(Error::Bounds)?;
        checked_range(cursor, 0, length - 22)?;
    }
    if present & 7 != 7 || cursor != length - 22 || next_local != cd_start {
        return Err(Error::MissingEntry);
    }
    if entries[0].size != MANIFEST_SIZE as u32 {
        return Err(Error::Manifest);
    }
    if entries[1].size != 12 + 90 * 90 * 4 {
        return Err(Error::Icon);
    }
    if entries[2].size > 1024 * 1024 || entries[3].size > 4096 {
        return Err(Error::Bounds);
    }
    let mut raw = [0; MANIFEST_SIZE];
    read(r, entries[0].offset, &mut raw)?;
    let manifest = Manifest::parse(&raw)?;
    let mut buffer = [0u8; 512];
    for (i, entry) in entries.iter().enumerate() {
        if entry.size == 0 {
            continue;
        }
        let mut offset = 0;
        let mut crc = !0u32;
        let mut sha = Sha256::new();
        while offset < entry.size {
            let n = core::cmp::min(buffer.len() as u32, entry.size - offset) as usize;
            read(r, entry.offset + offset, &mut buffer[..n])?;
            crc = crc32(crc, &buffer[..n]);
            sha.update(&buffer[..n]);
            offset += n as u32;
        }
        if !crc != entry.crc {
            return Err(Error::Checksum);
        }
        let digest: [u8; 32] = sha.finalize().into();
        if (i == 1 && digest != manifest.icon_sha256)
            || (i == 2 && digest != manifest.module_sha256)
        {
            return Err(Error::Checksum);
        }
    }
    let mut icon = [0u8; 12];
    read(r, entries[1].offset, &mut icon)?;
    if icon[..4] != [0x19, 0x10, 0, 0]
        || u16le(&icon, 4) != 90
        || u16le(&icon, 6) != 90
        || u32le(&icon, 8) != 360
    {
        return Err(Error::Icon);
    }
    // Alpha outside the circle must be transparent. This enforces the 90x90
    // circular icon contract even for hand-built archives.
    for y in 0..90i32 {
        read(
            r,
            entries[1].offset + 12 + y as u32 * 360,
            &mut buffer[..360],
        )?;
        for x in 0..90i32 {
            let dx = 2 * x - 89;
            let dy = 2 * y - 89;
            if dx * dx + dy * dy > 90 * 90 && buffer[x as usize * 4 + 3] != 0 {
                return Err(Error::Icon);
            }
        }
    }
    crate::elf::verify(r, entries[2])?;
    Ok(Package {
        manifest,
        entries,
        count,
    })
}
