// SPDX-License-Identifier: AGPL-3.0-only
// Common file I/O over the selected device port.
pub use crate::port::firmware::*;
use cube_core::{Error, ReadAt};

pub struct File {
    pub fd: i32,
    pub length: u32,
}
impl File {
    pub unsafe fn open(path: &[u8]) -> Result<Self, Error> {
        let fd = open(path.as_ptr(), 1, 0);
        if fd < 0 {
            return Err(Error::Io);
        }
        let size = seek(fd, 0, 2);
        if size < 0 || size > u32::MAX as i64 {
            close(fd);
            return Err(Error::Io);
        }
        Ok(Self {
            fd,
            length: size as u32,
        })
    }
}
impl ReadAt for File {
    fn len(&self) -> u32 {
        self.length
    }
    fn read_at(&mut self, offset: u32, output: &mut [u8]) -> Result<(), Error> {
        unsafe {
            cube_core::checked_range(offset, output.len() as u32, self.length)?;
            if seek(self.fd, offset as i64, 0) != offset as i64 {
                return Err(Error::Io);
            }
            let mut done = 0;
            while done < output.len() {
                let n = read(
                    self.fd,
                    output.as_mut_ptr().add(done),
                    (output.len() - done) as u32,
                );
                if n <= 0 {
                    return Err(Error::Io);
                }
                done += n as usize;
            }
            Ok(())
        }
    }
}
impl Drop for File {
    fn drop(&mut self) {
        unsafe {
            close(self.fd);
        }
    }
}

pub unsafe fn write_all(fd: i32, bytes: &[u8]) -> Result<(), Error> {
    let mut done = 0;
    while done < bytes.len() {
        let n = write(fd, bytes.as_ptr().add(done), (bytes.len() - done) as u32);
        if n <= 0 {
            return Err(Error::Io);
        }
        done += n as usize;
    }
    Ok(())
}
