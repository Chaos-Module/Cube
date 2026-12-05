use crate::manifest::{Manifest, MANIFEST_SIZE, RESOURCE_MANIFEST_SIZE};
use crate::{checked_range, crc32, u16le, u32le, Error, ReadAt, MAX_PACKAGE};
use sha2::{Digest, Sha256};

pub const NAMES: [&[u8]; 4] = [b"manifest.cbm", b"icon.bin", b"module.ko", b"manifest.json"];
pub const MAX_RESOURCE_PATH: usize = 128;
pub const MAX_RESOURCE_DEPTH: usize = 8;
#[derive(Clone, Copy, Debug, Default)]
pub struct Entry {
    pub offset: u32,
    pub size: u32,
    pub crc: u32,
}
#[derive(Clone, Copy, Debug, Default)]
pub struct Resources {
    offset: u32,
    pub count: usize,
}
#[derive(Clone, Copy, Debug)]
pub struct Package {
    pub manifest: Manifest,
    pub entries: [Entry; 4],
    pub resources: Resources,
    pub count: usize,
}
pub struct Resource {
    name: [u8; MAX_RESOURCE_PATH],
    length: usize,
    pub entry: Entry,
}
impl Resource {
    pub fn name(&self) -> &[u8] {
        &self.name[..self.length]
    }
    pub fn is_dir(&self) -> bool {
        self.name().ends_with(b"/")
    }
}
fn read<R: ReadAt>(r: &mut R, offset: u32, out: &mut [u8]) -> Result<(), Error> {
    checked_range(offset, out.len() as u32, r.len())?;
    r.read_at(offset, out)
}

/// Only this bounded, relative UTF-8 namespace may become an extraction path.
pub fn valid_resource_path(name: &[u8]) -> bool {
    if name.len() > MAX_RESOURCE_PATH || !name.starts_with(b"resources/") {
        return false;
    }
    let path = name.strip_suffix(b"/").unwrap_or(name);
    core::str::from_utf8(path).is_ok_and(|text| {
        text.chars()
            .all(|c| !c.is_control() && !c.is_whitespace() && c != '\\' && c != ':')
    }) && path.split(|b| *b == b'/').count() <= MAX_RESOURCE_DEPTH + 1
        && path
            .split(|b| *b == b'/')
            .all(|part| !part.is_empty() && part != b"." && part != b"..")
}
fn central<R: ReadAt>(r: &mut R, cursor: u32) -> Result<(Resource, [u8; 46]), Error> {
    let mut header = [0; 46];
    read(r, cursor, &mut header)?;
    let length = u16le(&header, 28) as usize;
    if length == 0 || length > MAX_RESOURCE_PATH {
        return Err(Error::UnsafeEntry);
    }
    let mut item = Resource {
        name: [0; MAX_RESOURCE_PATH],
        length,
        entry: Entry {
            offset: u32le(&header, 42)
                .checked_add(30 + length as u32)
                .ok_or(Error::Bounds)?,
            size: u32le(&header, 24),
            crc: u32le(&header, 16),
        },
    };
    read(r, cursor + 46, &mut item.name[..length])?;
    Ok((item, header))
}
impl Resources {
    /// Stream a validated catalog without a file table on the UI task stack.
    pub fn for_each<R: ReadAt>(
        &self,
        r: &mut R,
        mut visit: impl FnMut(&mut R, &Resource) -> Result<(), Error>,
    ) -> Result<(), Error> {
        let mut cursor = self.offset;
        for _ in 0..self.count {
            let (item, _) = central(r, cursor)?;
            if !valid_resource_path(item.name()) {
                return Err(Error::UnsafeEntry);
            }
            cursor += 46 + item.length as u32;
            visit(r, &item)?;
        }
        Ok(())
    }
}

// STORED, no extras, comments, descriptors, encryption, ZIP64 or multi-disk.
// Resources follow root files in component-wise sorted order, allowing duplicate
// and file/directory conflict detection using only the previous resource name.
pub fn inspect<R: ReadAt>(r: &mut R, target: &crate::Target<'_>) -> Result<Package, Error> {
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
    if count < 3 {
        return Err(Error::MissingEntry);
    }
    let cd_start = u32le(&end, 16);
    if cd_start.checked_add(u32le(&end, 12)) != Some(length - 22) {
        return Err(Error::ZipFormat);
    }
    let mut entries = [Entry::default(); 4];
    let mut digests = [[0u8; 32]; 2];
    let mut resources = Resources::default();
    let mut resource_hash = Sha256::new();
    let mut previous = [0u8; MAX_RESOURCE_PATH];
    let mut previous_len = 0;
    let mut previous_dir = false;
    let mut present = 0u8;
    let mut cursor = cd_start;
    let mut next_local = 0u32;
    let mut buffer = [0u8; 512];
    for _ in 0..count {
        let (item, header) = central(r, cursor)?;
        let name = item.name();
        let entry = item.entry;
        if u32le(&header, 0) != 0x02014b50
            || u16le(&header, 8) & !0x0800 != 0
            || u16le(&header, 34) != 0
            || u16le(&header, 30) != 0
            || u16le(&header, 32) != 0
        {
            return Err(Error::ZipFormat);
        }
        if u16le(&header, 10) != 0 {
            return Err(Error::UnsupportedCompression);
        }
        let index = NAMES.iter().position(|allowed| *allowed == name);
        if let Some(i) = index {
            if present & (1 << i) != 0 {
                return Err(Error::DuplicateEntry);
            }
            if resources.count != 0 || entry.size == 0 {
                return Err(Error::ZipFormat);
            }
            entries[i] = entry;
            present |= 1 << i;
        } else {
            if !valid_resource_path(name) || (item.is_dir() && entry.size != 0) {
                return Err(Error::UnsafeEntry);
            }
            let canonical = name.strip_suffix(b"/").unwrap_or(name);
            if previous_len != 0 {
                let prior = &previous[..previous_len];
                match prior
                    .split(|b| *b == b'/')
                    .cmp(canonical.split(|b| *b == b'/'))
                {
                    core::cmp::Ordering::Equal => return Err(Error::DuplicateEntry),
                    core::cmp::Ordering::Greater => return Err(Error::ZipFormat),
                    _ => {}
                }
                if !previous_dir
                    && canonical.starts_with(prior)
                    && canonical.get(prior.len()) == Some(&b'/')
                {
                    return Err(Error::UnsafeEntry);
                }
            }
            previous[..canonical.len()].copy_from_slice(canonical);
            previous_len = canonical.len();
            previous_dir = item.is_dir();
            if resources.count == 0 {
                resources.offset = cursor;
            }
            resources.count += 1;
            resource_hash.update((name.len() as u16).to_le_bytes());
            resource_hash.update(name);
            resource_hash.update(entry.size.to_le_bytes());
        }
        // Reject symlinks and special files, including empty symlinks.
        let kind = (u32le(&header, 38) >> 16) & 0xf000;
        if (kind != 0 && kind != if item.is_dir() { 0x4000 } else { 0x8000 })
            || (u32le(&header, 38) & 0x10 != 0 && !item.is_dir())
        {
            return Err(Error::UnsafeEntry);
        }
        let local = u32le(&header, 42);
        if local != next_local || entry.size != u32le(&header, 20) {
            return Err(Error::ZipFormat);
        }
        let mut local_header = [0u8; 30];
        read(r, local, &mut local_header)?;
        if u32le(&local_header, 0) != 0x04034b50
            || u16le(&local_header, 6) != u16le(&header, 8)
            || u16le(&local_header, 8) != 0
            || u16le(&local_header, 26) as usize != name.len()
            || u16le(&local_header, 28) != 0
            || u32le(&local_header, 14) != entry.crc
            || u32le(&local_header, 18) != entry.size
            || u32le(&local_header, 22) != entry.size
        {
            return Err(Error::ZipFormat);
        }
        let mut local_name = [0u8; MAX_RESOURCE_PATH];
        read(r, local + 30, &mut local_name[..name.len()])?;
        if local_name[..name.len()] != *name {
            return Err(Error::UnsafeEntry);
        }
        checked_range(entry.offset, entry.size, cd_start)?;
        let mut offset = 0;
        let mut crc = !0u32;
        let mut sha = Sha256::new();
        while offset < entry.size {
            let n = core::cmp::min(buffer.len() as u32, entry.size - offset) as usize;
            read(r, entry.offset + offset, &mut buffer[..n])?;
            crc = crc32(crc, &buffer[..n]);
            sha.update(&buffer[..n]);
            if index.is_none() {
                resource_hash.update(&buffer[..n]);
            }
            offset += n as u32;
        }
        if !crc != entry.crc {
            return Err(Error::Checksum);
        }
        if let Some(i @ 1..=2) = index {
            digests[i - 1] = sha.finalize().into();
        }
        next_local = entry.offset + entry.size;
        cursor = cursor
            .checked_add(46 + name.len() as u32)
            .ok_or(Error::Bounds)?;
        checked_range(cursor, 0, length - 22)?;
    }
    if present & 7 != 7 || cursor != length - 22 || next_local != cd_start {
        return Err(Error::MissingEntry);
    }
    if ![MANIFEST_SIZE as u32, RESOURCE_MANIFEST_SIZE as u32].contains(&entries[0].size) {
        return Err(Error::Manifest);
    }
    if entries[1].size != 12 + 90 * 90 * 4 {
        return Err(Error::Icon);
    }
    if entries[3].size > 4096 {
        return Err(Error::Bounds);
    }
    let mut raw = [0; RESOURCE_MANIFEST_SIZE];
    read(r, entries[0].offset, &mut raw[..entries[0].size as usize])?;
    let manifest = Manifest::parse(&raw[..entries[0].size as usize], target)?;
    let resources_digest: [u8; 32] = if resources.count == 0 {
        [0; 32]
    } else {
        resource_hash.finalize().into()
    };
    if digests[0] != manifest.icon_sha256
        || digests[1] != manifest.module_sha256
        || resources_digest != manifest.resources_sha256
    {
        return Err(Error::Checksum);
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
        resources,
        count,
    })
}
