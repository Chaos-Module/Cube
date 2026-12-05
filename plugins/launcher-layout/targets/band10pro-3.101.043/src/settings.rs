// SPDX-License-Identifier: AGPL-3.0-only
use crate::{fw_api as fw, mode::Choice};

const SLOTS: [&[u8]; 2] = [
    b"/data/cube/launcher-layout/settings/layout-0.bin\0",
    b"/data/cube/launcher-layout/settings/layout-1.bin\0",
];
const TEMP: &[u8] = b"/data/cube/launcher-layout/settings/layout.tmp\0";
static mut GENERATION: u32 = 0;

fn crc32(bytes: &[u8]) -> u32 {
    let mut crc = !0u32;
    for &byte in bytes {
        crc ^= byte as u32;
        for _ in 0..8 {
            crc = (crc >> 1) ^ (0xedb88320 & 0u32.wrapping_sub(crc & 1));
        }
    }
    !crc
}

fn record(choice: Choice, generation: u32) -> [u8; 20] {
    let mut bytes = [0u8; 20];
    bytes[..4].copy_from_slice(b"LLD1");
    bytes[4..8].copy_from_slice(&generation.to_le_bytes());
    bytes[8..16].copy_from_slice(&choice.encode());
    let crc = crc32(&bytes[..16]);
    bytes[16..20].copy_from_slice(&crc.to_le_bytes());
    bytes
}

fn decode(bytes: &[u8]) -> Option<(u32, Choice)> {
    if bytes.len() != 20 || &bytes[..4] != b"LLD1" {
        return None;
    }
    if crc32(&bytes[..16]) != u32::from_le_bytes(bytes[16..20].try_into().ok()?) {
        return None;
    }
    Some((
        u32::from_le_bytes(bytes[4..8].try_into().ok()?),
        Choice::decode(&bytes[8..16])?,
    ))
}

fn newer(candidate: u32, previous: u32) -> bool {
    candidate.wrapping_sub(previous) as i32 > 0
}

unsafe fn read_slot(path: &[u8]) -> Option<(u32, Choice)> {
    let fd = fw::open(path.as_ptr(), 1, 0);
    if fd < 0 {
        return None;
    }
    let mut bytes = [0u8; 21];
    let mut count = 0;
    while count < bytes.len() {
        let n = fw::read(
            fd,
            bytes.as_mut_ptr().add(count),
            (bytes.len() - count) as u32,
        );
        if n < 0 || n as usize > bytes.len() - count {
            fw::close(fd);
            return None;
        }
        if n == 0 {
            break;
        }
        count += n as usize;
    }
    let closed = fw::close(fd);
    if closed != 0 {
        return None;
    }
    decode(&bytes[..count])
}

pub unsafe fn load() -> Choice {
    let mut latest: Option<(u32, Choice)> = None;
    for (index, path) in SLOTS.into_iter().enumerate() {
        if let Some(next) = read_slot(path) {
            if next.0 & 1 != index as u32 {
                continue;
            }
            if latest.is_none_or(|old| newer(next.0, old.0)) {
                latest = Some(next);
            }
        }
    }
    GENERATION = latest.map_or(0, |value| value.0);
    latest.map_or_else(Choice::default, |value| value.1)
}

pub unsafe fn save(choice: Choice) -> bool {
    // The target VFS may reject rename onto an existing file. Two alternating
    // CRC-protected records avoid that operation: the current committed slot
    // remains intact while the older slot is replaced. Interrupted writes
    // leave at least one complete generation, including across u32 rollover.
    let generation = GENERATION.wrapping_add(1);
    let target = SLOTS[(generation & 1) as usize];
    fw::remove(TEMP.as_ptr());
    let fd = fw::open(TEMP.as_ptr(), 6, 0o600);
    if fd < 0 {
        return false;
    }
    let bytes = record(choice, generation);
    let mut done = 0;
    let mut ok = true;
    while done < bytes.len() {
        let n = fw::write(fd, bytes.as_ptr().add(done), (bytes.len() - done) as u32);
        if n <= 0 || n as usize > bytes.len() - done {
            ok = false;
            break;
        }
        done += n as usize;
    }
    if ok {
        ok = fw::fsync(fd) == 0;
    }
    ok &= fw::close(fd) == 0;
    if ok {
        fw::remove(target.as_ptr()); // Only the older slot; never current.
        ok = fw::rename(TEMP.as_ptr(), target.as_ptr()) == 0;
    }
    if !ok {
        fw::remove(TEMP.as_ptr());
    } else {
        GENERATION = generation;
    }
    ok
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::mode::Mode;

    #[test]
    fn records_protect_every_byte_and_order_across_generation_wrap() {
        let choice = Choice {
            mode: Mode::Honeycomb,
            native: Some(2),
        };
        let bytes = record(choice, u32::MAX);
        assert_eq!(decode(&bytes), Some((u32::MAX, choice)));
        for i in 0..bytes.len() {
            let mut bad = bytes;
            bad[i] ^= 1;
            assert_eq!(decode(&bad), None);
        }
        for length in 0..20 {
            assert_eq!(decode(&bytes[..length]), None);
        }
        assert!(newer(0, u32::MAX));
        assert!(!newer(u32::MAX, 0));
        assert!(!newer(0, 0));
    }
}
