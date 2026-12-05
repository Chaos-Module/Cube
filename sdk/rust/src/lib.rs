#![no_std]

pub const ABI_V1: u32 = 1;
pub const DATA_ROOT: &str = "/data/cube/";
pub const RESOURCES_DIR: &str = "resources";
pub const SETTINGS_DIR: &str = "settings";
pub const DESCRIPTOR_MAGIC: u32 = u32::from_le_bytes(*b"CBA1");
pub const ROW_INFO: u32 = 1;
pub const ROW_LINK: u32 = 2;
pub const ROW_SWITCH: u32 = 4;
pub const ROW_CHECKED: u32 = 8;
pub const ROW_RADIO: u32 = 16;
pub const ROW_TEXT: u32 = 32;
pub const ROW_WRAP: u32 = 64;
pub const ROW_MARQUEE: u32 = 128;
/// Optional flag on PluginV1.page_count; the low bits remain the page count.
pub const PLUGIN_DIRECTORY: u32 = 1 << 31;
pub const DIRECTORY_NAME_BYTES: usize = 97;
pub const DIRECTORY_PAGE_ROWS: u32 = 9;
pub const DATA_RELATIVE_PATH_BYTES: usize = 249;
pub const FILE_PREVIEW_BYTES: u32 = 2049;
pub const DIRECTORY_OTHER: u8 = 0;
pub const DIRECTORY_FOLDER: u8 = 1;
pub const DIRECTORY_FILE: u8 = 2;

#[repr(C)]
pub struct HostV1 {
    pub size: u32,
    pub abi: u32,
    pub owner: u32,
    pub open_page: unsafe extern "C" fn(owner: u32, page: u32) -> i32,
    pub redraw: unsafe extern "C" fn(owner: u32),
}
#[repr(C)]
pub struct UiV1 {
    pub size: u32,
    pub abi: u32,
    pub owner: u32,
    pub parent: u32,
    pub row: unsafe extern "C" fn(
        parent: u32,
        title: *const u8,
        subtitle: *const u8,
        action: u32,
        flags: u32,
    ) -> u32,
}

#[repr(C)]
pub struct DirectoryEntryV1 {
    pub kind: u8,
    pub name: [u8; DIRECTORY_NAME_BYTES],
}

/// Available to plug-ins declaring PLUGIN_DIRECTORY. The path is relative to
/// /data and may be empty for the root. The return is a row count or error.
#[repr(C)]
pub struct DirectoryUiV1 {
    pub ui: UiV1,
    pub read_directory: unsafe extern "C" fn(
        owner: u32,
        path: *const u8,
        path_length: u32,
        offset: u32,
        rows: *mut DirectoryEntryV1,
        capacity: u32,
    ) -> i32,
}

#[repr(C)]
pub struct FileUiV1 {
    pub directory: DirectoryUiV1,
    pub read_preview: unsafe extern "C" fn(
        owner: u32,
        path: *const u8,
        path_length: u32,
        output: *mut u8,
        capacity: u32,
    ) -> i32,
}
#[repr(C)]
pub struct PluginV1 {
    pub size: u32,
    pub magic: u32,
    pub abi: u32,
    pub id: *const u8,
    pub page_count: u32,
    pub activate: Option<unsafe extern "C" fn(host: *const HostV1) -> i32>,
    pub deactivate: Option<unsafe extern "C" fn() -> i32>,
    pub title: Option<unsafe extern "C" fn(page: u32) -> *const u8>,
    pub render: Option<unsafe extern "C" fn(page: u32, ui: *const UiV1) -> i32>,
    pub event: Option<unsafe extern "C" fn(page: u32, action: u32) -> i32>,
}
// Descriptors and their strings are immutable after publication. Function calls
// and mutable plugin state stay on the firmware UI owner thread.
unsafe impl Sync for PluginV1 {}

impl PluginV1 {
    pub fn pages(&self) -> u32 {
        self.page_count & !PLUGIN_DIRECTORY
    }

    pub fn has_directory_ui(&self) -> bool {
        self.page_count & PLUGIN_DIRECTORY != 0
    }
}

/// Publish an immutable descriptor from the stock modlib constructor. Only the
/// hash-pinned 10 Pro .043 entry ABI is available in this initial SDK.
#[cfg(target_arch = "arm")]
pub unsafe fn register_043(descriptor: &'static PluginV1) -> i32 {
    let open: unsafe extern "C" fn(*const u8, u32, u32) -> i32 =
        core::mem::transmute(0x0c1d0a29usize);
    let write: unsafe extern "C" fn(i32, *const u8, u32) -> i32 =
        core::mem::transmute(0x0c1d2641usize);
    let close: unsafe extern "C" fn(i32) -> i32 = core::mem::transmute(0x0c1b9e49usize);
    let frame = [
        u32::from_le_bytes(*b"CBR1"),
        descriptor as *const PluginV1 as u32,
        0,
        0,
    ];
    let fd = open(b"/dev/cube\0".as_ptr(), 2, 0);
    if fd < 0 {
        return -1;
    }
    let n = write(fd, frame.as_ptr() as *const u8, 16);
    close(fd);
    if n == 16 {
        0
    } else {
        -1
    }
}

pub const INPUT_STANDARD: u32 = 0;
pub const INPUT_NUMBER: u32 = 1;
pub const INPUT_DECIMAL: u32 = 256;
pub const INPUT_SIGNED: u32 = 512;
#[repr(C)]
pub struct InputV1 {
    pub size: u32,
    pub abi: u32,
    pub owner: u32,
    pub mode: u32,
    pub title: *const u8,
    pub initial: *const u8,
    pub capacity: u32,
    pub complete: Option<unsafe extern "C" fn(u32, u32, u32, *const u8) -> i32>,
    pub user_data: u32,
}
/// Copy a keyboard request on the active owner's UI event. The callback and
/// userdata remain valid until completion; UTF-8 result is borrowed per call.
#[cfg(target_arch = "arm")]
pub unsafe fn keyboard_open_043(request: &InputV1) -> i32 {
    let open: unsafe extern "C" fn(*const u8, u32, u32) -> i32 =
        core::mem::transmute(0x0c1d0a29usize);
    let write: unsafe extern "C" fn(i32, *const u8, u32) -> i32 =
        core::mem::transmute(0x0c1d2641usize);
    let close: unsafe extern "C" fn(i32) -> i32 = core::mem::transmute(0x0c1b9e49usize);
    let frame = [
        u32::from_le_bytes(*b"CBK1"),
        1,
        request as *const InputV1 as u32,
        0,
    ];
    let fd = open(b"/dev/cube\0".as_ptr(), 2, 0);
    if fd < 0 {
        return -1;
    }
    let result = write(fd, frame.as_ptr() as *const u8, 16);
    close(fd);
    if result == 16 {
        0
    } else {
        result
    }
}
