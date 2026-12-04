// SPDX-License-Identifier: AGPL-3.0-only
// Bundled resources are transactional; settings are never part of that swap.
use crate::firmware as fw;
use cube_core::{archive, cstr, Error, ReadAt};

const PATH_SIZE: usize = 256;

pub fn path(id: &[u8], name: &[u8]) -> [u8; PATH_SIZE] {
    let mut out = [0; PATH_SIZE];
    let prefix = b"/data/cube/";
    out[..prefix.len()].copy_from_slice(prefix);
    out[prefix.len()..prefix.len() + id.len()].copy_from_slice(id);
    let offset = prefix.len() + id.len();
    out[offset] = b'/';
    out[offset + 1..offset + 1 + name.len()].copy_from_slice(name);
    out
}
unsafe fn exists_dir(path: &[u8]) -> bool {
    let dir = fw::opendir(path.as_ptr());
    if dir == 0 {
        false
    } else {
        fw::closedir(dir);
        true
    }
}
unsafe fn mkdir(path: &[u8]) -> Result<(), Error> {
    if fw::mkdir(path.as_ptr(), 0o700) == 0 || exists_dir(path) {
        Ok(())
    } else {
        Err(Error::Io)
    }
}
pub unsafe fn ensure(id: &[u8]) -> Result<(), Error> {
    let mut root = path(id, b"");
    let n = cstr(&root).len();
    root[n - 1] = 0;
    mkdir(&root)?;
    mkdir(&path(id, b"settings"))
}

/// Uses one shared path buffer across bounded recursion, rather than allocating
/// a full filename table or a new large buffer at each resource depth.
pub unsafe fn remove_tree(root: &[u8]) -> Result<(), Error> {
    unsafe fn remove(path: &mut [u8; PATH_SIZE], n: usize, depth: usize) -> Result<(), Error> {
        if depth > archive::MAX_RESOURCE_DEPTH + 2 {
            return Err(Error::Bounds);
        }
        loop {
            let dir = fw::opendir(path.as_ptr());
            if dir == 0 {
                return if fw::remove(path.as_ptr()) == 0 || fw::File::open(path).is_err() {
                    Ok(())
                } else {
                    Err(Error::Io)
                };
            }
            let mut child = 0;
            loop {
                let item = fw::readdir(dir);
                if item == 0 {
                    break;
                }
                let pointer = (item + 1) as *const u8;
                let mut length = 0;
                while length < 128 && core::ptr::read(pointer.add(length)) != 0 {
                    length += 1;
                }
                let name = core::slice::from_raw_parts(pointer, length);
                if name == b"." || name == b".." {
                    continue;
                }
                if name.is_empty() || name.contains(&b'/') || n + 1 + name.len() >= PATH_SIZE {
                    fw::closedir(dir);
                    return Err(Error::Bounds);
                }
                path[n] = b'/';
                path[n + 1..n + 1 + name.len()].copy_from_slice(name);
                child = n + 1 + name.len();
                path[child] = 0;
                break;
            }
            fw::closedir(dir);
            if child == 0 {
                return if fw::remove(path.as_ptr()) == 0 {
                    Ok(())
                } else {
                    Err(Error::Io)
                };
            }
            let result = remove(path, child, depth + 1);
            path[n..].fill(0);
            result?;
            // Reopen after each removal: filesystem enumeration cursors may
            // otherwise skip an entry after the directory changes.
        }
    }
    let n = cstr(root).len();
    if n >= PATH_SIZE {
        return Err(Error::Bounds);
    }
    let mut buffer = [0; PATH_SIZE];
    buffer[..n].copy_from_slice(&root[..n]);
    remove(&mut buffer, n, 0)
}

pub unsafe fn extract<R: ReadAt>(
    input: &mut R,
    resources: archive::Resources,
    stage: &[u8],
) -> Result<(), Error> {
    resources.for_each(input, |input, resource| {
        let name = resource.name();
        let base = cstr(stage).len();
        let n = base + 1 + name.len();
        if n >= PATH_SIZE {
            return Err(Error::Bounds);
        }
        let mut target = [0; PATH_SIZE];
        target[..base].copy_from_slice(&stage[..base]);
        target[base] = b'/';
        target[base + 1..n].copy_from_slice(name);
        for i in base + 1..n {
            if target[i] == b'/' {
                target[i] = 0;
                let result = mkdir(&target);
                target[i] = b'/';
                result?;
            }
        }
        if resource.is_dir() {
            return Ok(());
        }
        let fd = fw::open(target.as_ptr(), 6, 0o600);
        if fd < 0 {
            return Err(Error::Io);
        }
        let result = (|| {
            let mut buffer = [0; 512];
            let mut offset = 0;
            while offset < resource.entry.size {
                let n = core::cmp::min(512, resource.entry.size - offset) as usize;
                input.read_at(resource.entry.offset + offset, &mut buffer[..n])?;
                fw::write_all(fd, &buffer[..n])?;
                offset += n as u32;
            }
            if fw::fsync(fd) != 0 {
                Err(Error::Io)
            } else {
                Ok(())
            }
        })();
        let closed = fw::close(fd);
        result?;
        if closed != 0 {
            Err(Error::Io)
        } else {
            Ok(())
        }
    })
}

pub unsafe fn begin(id: &[u8], installed: &[u8]) -> Result<(), Error> {
    ensure(id)?;
    let journal = path(id, b".resources-trial");
    if fw::File::open(&journal).is_ok() {
        return Err(Error::Busy);
    }
    let live = path(id, b"resources");
    let previous = path(id, b".previous-resources");
    remove_tree(&previous)?;
    let had_old = exists_dir(&live);
    let fd = fw::open(journal.as_ptr(), 6, 0o600);
    if fd < 0 {
        return Err(Error::Io);
    }
    let written = fw::write_all(fd, if had_old { b"1" } else { b"0" });
    let synced = fw::fsync(fd);
    let closed = fw::close(fd);
    if written.is_err() || synced != 0 || closed != 0 {
        fw::remove(journal.as_ptr());
        return Err(Error::Io);
    }
    if had_old && fw::rename(live.as_ptr(), previous.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    let mut source = [0; PATH_SIZE];
    let n = cstr(installed).len();
    source[..n].copy_from_slice(&installed[..n]);
    source[n..n + 10].copy_from_slice(b"/resources");
    if exists_dir(&source) && fw::rename(source.as_ptr(), live.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    Ok(())
}

pub unsafe fn rollback(id: &[u8]) -> Result<(), Error> {
    let journal = path(id, b".resources-trial");
    let Ok(mut file) = fw::File::open(&journal) else {
        return Ok(());
    };
    let mut old = [0];
    if file.length != 1 {
        return Err(Error::Io);
    }
    file.read_at(0, &mut old)?;
    if old != *b"0" && old != *b"1" {
        return Err(Error::Io);
    }
    drop(file);
    let live = path(id, b"resources");
    let previous = path(id, b".previous-resources");
    if exists_dir(&previous) {
        remove_tree(&live)?;
        if fw::rename(previous.as_ptr(), live.as_ptr()) != 0 {
            return Err(Error::Io);
        }
    } else if old == *b"0" {
        remove_tree(&live)?;
    }
    if fw::remove(journal.as_ptr()) == 0 {
        Ok(())
    } else {
        Err(Error::Io)
    }
}
pub unsafe fn commit(id: &[u8]) -> Result<(), Error> {
    remove_tree(&path(id, b".previous-resources"))?;
    let journal = path(id, b".resources-trial");
    if fw::File::open(&journal).is_ok() && fw::remove(journal.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    Ok(())
}
