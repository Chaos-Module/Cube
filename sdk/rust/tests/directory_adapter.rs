use std::cell::RefCell;

use cube_sdk::{DirectoryEntryV1, DIRECTORY_FILE, DIRECTORY_FOLDER, DIRECTORY_NAME_BYTES};

#[path = "../../../crates/device/src/directory.rs"]
mod directory;

thread_local! {
    static FILES: RefCell<Fixture> = RefCell::new(Fixture::default());
}

#[derive(Default)]
struct Fixture {
    opened: Vec<Vec<u8>>,
    closed: usize,
    position: usize,
    short_read: bool,
}

mod firmware {
    use std::ffi::CStr;

    use super::FILES;

    pub unsafe fn open(path: *const u8, flags: u32, mode: u32) -> i32 {
        assert_eq!((flags, mode), (0x1c01, 0));
        let path = CStr::from_ptr(path.cast()).to_bytes();
        FILES.with(|files| {
            let mut files = files.borrow_mut();
            files.opened.push(path.to_vec());
            files.position = 0;
        });
        match path {
            b"/data" => 3,
            b"/data/photos" => 4,
            _ => -1,
        }
    }

    pub unsafe fn close(fd: i32) -> i32 {
        assert!((3..=4).contains(&fd));
        FILES.with(|files| files.borrow_mut().closed += 1);
        0
    }

    pub unsafe fn read(fd: i32, bytes: *mut u8, length: u32) -> i32 {
        assert_eq!(fd, 4);
        assert_eq!(length, 98);
        FILES.with(|files| {
            let mut files = files.borrow_mut();
            if files.short_read {
                return 1;
            }
            let records: [(u8, &[u8]); 3] = [(4, b"."), (4, b"events"), (8, b"\xff.txt")];
            let Some(&(kind, name)) = records.get(files.position) else {
                return 0;
            };
            let out = std::slice::from_raw_parts_mut(bytes, length as usize);
            out.fill(0);
            out[0] = kind;
            out[1..1 + name.len()].copy_from_slice(name);
            files.position += 1;
            length as i32
        })
    }
}

#[test]
fn pages_raw_entries_and_closes_every_open_directory() {
    let mut rows = std::array::from_fn::<_, 2, _>(|_| DirectoryEntryV1 {
        kind: 0,
        name: [0; DIRECTORY_NAME_BYTES],
    });
    let read = |path: &[u8], offset, rows: &mut [DirectoryEntryV1]| unsafe {
        directory::read(
            path.as_ptr(),
            path.len() as u32,
            offset,
            rows.as_mut_ptr(),
            rows.len() as u32,
        )
    };
    assert_eq!(read(b"photos", 0, &mut rows), 2);
    assert_eq!(rows[0].kind, DIRECTORY_FOLDER);
    assert_eq!(&rows[0].name[..7], b"events\0");
    assert_eq!(read(b"photos", 1, &mut rows), 1);
    assert_eq!(rows[0].kind, DIRECTORY_FILE);
    assert_eq!(&rows[0].name[..6], b"\xff.txt\0");
    assert_eq!(read(b"photos", 2, &mut rows), 0);
    assert_eq!(
        read(b"photos/../system", 0, &mut rows),
        -(cube_core::Error::UnsafeEntry as i32)
    );
    FILES.with(|files| {
        let mut files = files.borrow_mut();
        assert_eq!(files.opened.len(), 6);
        assert_eq!(files.closed, 6);
        files.short_read = true;
    });
    assert_eq!(read(b"photos", 0, &mut rows), -1);
    FILES.with(|files| assert_eq!(files.borrow().closed, 8));
}
