use crate::{firmware as fw, storage, ui};
use core::{mem, ptr};
use cube_core::{archive, archive::NAMES, cstr, manifest::Manifest, Error, ReadAt, MAX_PLUGINS};
use cube_sdk::{HostV1, PluginV1, DESCRIPTOR_MAGIC};

pub const IMPORT_ROOT: &[u8] = b"/data/cube/plugin/\0";
const MODULE_ROOT: &[u8] = b"/data/cube/modules/\0";
const ARCHIVE_ROOT: &[u8] = b"/data/cube/archive/\0";
#[derive(Clone, Copy)]
pub struct Slot {
    pub manifest: Manifest,
    pub descriptor: *const PluginV1,
    pub enabled: bool,
    pub active: bool,
    pub removed: bool,
    pub error: i32,
    pub generation: u32,
    pub host: *const HostV1,
    pub blocked: bool,
}
impl Slot {
    const EMPTY: Self = Self {
        manifest: Manifest::EMPTY,
        descriptor: ptr::null(),
        enabled: false,
        active: false,
        removed: false,
        error: 0,
        generation: 0,
        host: ptr::null(),
        blocked: false,
    };
}
static mut RESIDENT_COUNT: u32 = 0;
static mut SLOTS: [Slot; MAX_PLUGINS] = [Slot::EMPTY; MAX_PLUGINS];
static mut USED: usize = 0;
static mut EXPECTED: usize = MAX_PLUGINS;
static mut REGISTERED: *const PluginV1 = ptr::null();
static mut SCAN: bool = false;
static mut READY: bool = false;
static mut LAST_ERROR: i32 = 0;
pub const NOTICE_MEMORY: u8 = 1;
pub const NOTICE_FORMAT: u8 = 2;
static mut NOTICES: u8 = 0;

fn notice_for(code: i32) -> u8 {
    match code {
        x if x == Error::Memory as i32 => NOTICE_MEMORY,
        x if (Error::Bounds as i32..=Error::Relocation as i32).contains(&x)
            || x == Error::Registration as i32 =>
        {
            NOTICE_FORMAT
        }
        _ => 0,
    }
}
unsafe fn record_error(error: Error) {
    LAST_ERROR = error as i32;
    NOTICES |= notice_for(error as i32);
}
pub unsafe fn notices() -> u8 {
    SLOTS[..USED]
        .iter()
        .filter(|s| !s.removed)
        .fold(NOTICES, |flags, s| flags | notice_for(s.error))
}

pub unsafe fn count() -> usize {
    SLOTS[..USED].iter().filter(|s| !s.removed).count()
}
pub unsafe fn slots() -> &'static [Slot] {
    &SLOTS[..USED]
}
pub unsafe fn slot(index: usize) -> Option<&'static Slot> {
    if index < USED && !SLOTS[index].removed {
        Some(&SLOTS[index])
    } else {
        None
    }
}
pub unsafe fn owner(index: usize) -> u32 {
    (SLOTS[index].generation << 8) | index as u32
}
pub unsafe fn owner_slot(value: u32) -> Option<usize> {
    let index = (value & 255) as usize;
    slot(index)
        .filter(|s| s.active && owner(index) == value)
        .map(|_| index)
}
pub unsafe fn last_error() -> i32 {
    LAST_ERROR
}
pub unsafe fn request_scan() {
    SCAN = true;
}
pub unsafe fn scan_pending() -> bool {
    SCAN
}
pub unsafe fn initialize() {
    if READY {
        return;
    }
    READY = true;
    for path in [
        b"/data/cube\0".as_slice(),
        b"/data/cube/modules\0",
        b"/data/cube/plugin\0",
        b"/data/cube/archive\0",
    ] {
        fw::mkdir(path.as_ptr(), 0o700);
    }
    recover_updates();
    load_catalog();
    for i in 0..USED {
        if SLOTS[i].enabled {
            if let Err(e) = activate(i) {
                SLOTS[i].error = e as i32;
            }
        }
    }
}
pub unsafe fn poll() {
    if !SCAN {
        return;
    }
    SCAN = false;
    LAST_ERROR = 0;
    NOTICES = 0;
    let mut dir = fw::opendir(IMPORT_ROOT.as_ptr());
    if dir == 0 {
        LAST_ERROR = Error::Io as i32;
        ui::invalidate_all();
        return;
    }
    loop {
        let entry = fw::readdir(dir);
        if entry == 0 {
            break;
        }
        let name = bounded_name((entry + 1) as *const u8, 64);
        if !name.ends_with(b".cube") {
            continue;
        }
        let mut path = [0u8; 160];
        if !join(&mut path, cstr(IMPORT_ROOT), name, b"") {
            record_error(Error::Bounds);
            continue;
        }
        match import(&path) {
            Ok(manifest) => {
                // Reserve the slot immediately so a single scan cannot install
                // more packages than the session catalog can represent.
                load_catalog();
                if let Err(e) = archive_source(&path, &manifest) {
                    LAST_ERROR = e as i32;
                } else {
                    // Moving a directory entry can invalidate a filesystem's
                    // enumeration cursor. Restart after each consumed source.
                    fw::closedir(dir);
                    dir = fw::opendir(IMPORT_ROOT.as_ptr());
                    if dir == 0 {
                        LAST_ERROR = Error::Io as i32;
                        break;
                    }
                }
            }
            Err(e) => record_error(e),
        }
    }
    if dir != 0 {
        fw::closedir(dir);
    }
    load_catalog();
    for i in 0..USED {
        if SLOTS[i].enabled && !SLOTS[i].active && SLOTS[i].error == 0 {
            if let Err(e) = activate(i) {
                SLOTS[i].error = e as i32;
            }
        }
    }
    ui::invalidate_all();
}
unsafe fn bounded_name<'a>(p: *const u8, limit: usize) -> &'a [u8] {
    let mut n = 0;
    while n < limit && ptr::read(p.add(n)) != 0 {
        n += 1;
    }
    core::slice::from_raw_parts(p, n)
}
fn join(out: &mut [u8], prefix: &[u8], name: &[u8], suffix: &[u8]) -> bool {
    let n = prefix.len() + name.len() + suffix.len();
    if n >= out.len() {
        return false;
    }
    out.fill(0);
    out[..prefix.len()].copy_from_slice(prefix);
    out[prefix.len()..prefix.len() + name.len()].copy_from_slice(name);
    out[prefix.len() + name.len()..n].copy_from_slice(suffix);
    true
}
pub fn module_path(id: &[u8], file: &[u8]) -> [u8; 160] {
    let mut out = [0; 160];
    let mut suffix = [0u8; 40];
    suffix[0] = b'/';
    suffix[1..1 + file.len()].copy_from_slice(file);
    join(&mut out, cstr(MODULE_ROOT), id, &suffix[..1 + file.len()]);
    out
}
pub unsafe fn icon_path(index: usize) -> [u8; 160] {
    module_path(cstr(&SLOTS[index].manifest.id), b"icon.bin")
}

unsafe fn load_catalog() {
    let dir = fw::opendir(MODULE_ROOT.as_ptr());
    if dir == 0 {
        return;
    }
    loop {
        let entry = fw::readdir(dir);
        if entry == 0 {
            break;
        }
        let id = bounded_name((entry + 1) as *const u8, 32);
        if !cube_core::valid_id(id) || SLOTS[..USED].iter().any(|s| cstr(&s.manifest.id) == id) {
            continue;
        }
        if USED == MAX_PLUGINS {
            LAST_ERROR = Error::Capacity as i32;
            break;
        }
        let path = module_path(id, b"manifest.cbm");
        let Ok(mut file) = fw::File::open(&path) else {
            continue;
        };
        let mut data = [0; cube_core::manifest::RESOURCE_MANIFEST_SIZE];
        let length = file.length as usize;
        if ![cube_core::manifest::MANIFEST_SIZE, data.len()].contains(&length)
            || file.read_at(0, &mut data[..length]).is_err()
        {
            continue;
        }
        let Ok(manifest) = Manifest::parse(&data[..length], &crate::TARGET) else {
            continue;
        };
        if cstr(&manifest.id) != id {
            continue;
        }
        if fw::File::open(&module_path(id, b"trial")).is_ok() {
            continue;
        }
        let marker = module_path(id, b"disabled");
        let enabled = fw::File::open(&marker).is_err();
        let index = USED;
        USED += 1;
        SLOTS[index] = Slot {
            manifest,
            enabled,
            ..Slot::EMPTY
        };
    }
    fw::closedir(dir);
}
unsafe fn clean_stage(root: &[u8]) {
    let mut resources = [0; 256];
    if join(&mut resources, cstr(root), b"/resources", b"") {
        let _ = storage::remove_tree(&resources);
    }
    for name in NAMES.into_iter().chain([b"disabled".as_slice(), b"trial"]) {
        let mut file = [0u8; 160];
        let mut suffix = [0; 40];
        suffix[0] = b'/';
        suffix[1..1 + name.len()].copy_from_slice(name);
        if join(&mut file, cstr(root), &suffix[..1 + name.len()], b"") {
            fw::remove(file.as_ptr());
        }
    }
    fw::remove(root.as_ptr());
}
unsafe fn retire_install(id: &[u8], dest: &[u8]) -> Result<[u8; 160], Error> {
    // Move an uncommitted generation out of the catalog before deleting any
    // files. A failed cleanup must never erase trial and expose a partial dir.
    let mut stage = [0; 160];
    join(&mut stage, b"/data/cube/modules/.pending-", id, b"");
    clean_stage(&stage);
    if exists_dir(dest) && fw::rename(dest.as_ptr(), stage.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    Ok(stage)
}
unsafe fn import(path: &[u8]) -> Result<Manifest, Error> {
    let mut input = fw::File::open(path)?;
    let package = archive::inspect(&mut input, &crate::TARGET)?;
    let id = cstr(&package.manifest.id);
    let existing = SLOTS[..USED]
        .iter()
        .position(|s| cstr(&s.manifest.id) == id);
    if let Some(index) = existing {
        if SLOTS[index].removed {
            return Err(Error::Exists);
        }
        if SLOTS[index].blocked {
            return Err(Error::Busy);
        }
        if SLOTS[index].manifest == package.manifest {
            return Ok(package.manifest);
        }
        // Numeric monotonic versions avoid scan-order-dependent downgrades and
        // forbid silently replacing an immutable released version.
        if package.manifest.version_code <= SLOTS[index].manifest.version_code {
            return Err(Error::Version);
        }
    } else if USED == MAX_PLUGINS {
        return Err(Error::Capacity);
    }
    let mut dest = [0; 160];
    join(&mut dest, cstr(MODULE_ROOT), id, b"");
    if existing.is_none() && exists_dir(&dest) {
        return Err(Error::Exists);
    }
    // A prior successful generation may have left only cleanup work. Finish
    // that before creating a new resource journal for this id.
    storage::commit(id)?;
    let mut stage = [0; 160];
    join(&mut stage, b"/data/cube/modules/.pending-", id, b"");
    clean_stage(&stage);
    if fw::mkdir(stage.as_ptr(), 0o700) != 0 {
        return Err(Error::Io);
    }
    let result = (|| {
        let mut buffer = [0u8; 512];
        for (i, name) in NAMES.iter().enumerate() {
            let entry = package.entries[i];
            if entry.size == 0 {
                continue;
            }
            let mut target = [0u8; 160];
            let mut suffix = [0u8; 40];
            suffix[0] = b'/';
            suffix[1..1 + name.len()].copy_from_slice(name);
            if !join(&mut target, cstr(&stage), &suffix[..1 + name.len()], b"") {
                return Err(Error::Bounds);
            }
            let fd = fw::open(target.as_ptr(), 6, 0o600);
            if fd < 0 {
                return Err(Error::Io);
            }
            let write_result = (|| {
                let mut offset = 0;
                while offset < entry.size {
                    let n = core::cmp::min(512, entry.size - offset) as usize;
                    input.read_at(entry.offset + offset, &mut buffer[..n])?;
                    fw::write_all(fd, &buffer[..n])?;
                    offset += n as u32;
                }
                if fw::fsync(fd) != 0 {
                    return Err(Error::Io);
                }
                Ok(())
            })();
            let closed = fw::close(fd);
            write_result?;
            if closed != 0 {
                return Err(Error::Io);
            }
        }
        storage::extract(&mut input, package.resources, &stage)?;
        if let Some(index) = existing {
            update(index, package.manifest, &stage, &dest)
        } else {
            marker(&stage, b"trial")?;
            if fw::rename(stage.as_ptr(), dest.as_ptr()) != 0 {
                return Err(Error::Io);
            }
            let trial = storage::begin(id, &dest).and_then(|()| {
                if fw::remove(module_path(id, b"trial").as_ptr()) == 0 {
                    Ok(())
                } else {
                    Err(Error::Io)
                }
            });
            if let Err(error) = trial {
                if storage::rollback(id).is_ok() {
                    if let Ok(retired) = retire_install(id, &dest) {
                        clean_stage(&retired);
                    }
                }
                return Err(error);
            }
            if let Err(e) = storage::commit(id) {
                LAST_ERROR = e as i32;
            }
            Ok(())
        }
    })();
    if result.is_err() {
        clean_stage(&stage);
    }
    result.map(|()| package.manifest)
}

unsafe fn archive_source(source: &[u8], manifest: &Manifest) -> Result<(), Error> {
    fw::mkdir(b"/data/cube/archive\0".as_ptr(), 0o700);
    let mut directory = [0u8; 160];
    join(&mut directory, cstr(ARCHIVE_ROOT), cstr(&manifest.id), b"");
    fw::mkdir(directory.as_ptr(), 0o700);
    let mut suffix = [0u8; 16];
    suffix[0] = b'/';
    let mut digits = [0u8; 10];
    let mut value = manifest.version_code;
    let mut count = 0;
    while value != 0 {
        digits[count] = b'0' + (value % 10) as u8;
        value /= 10;
        count += 1;
    }
    for i in 0..count {
        suffix[1 + i] = digits[count - i - 1];
    }
    suffix[1 + count..6 + count].copy_from_slice(b".cube");
    let mut dest = [0u8; 160];
    join(&mut dest, cstr(&directory), &suffix[..6 + count], b"");
    if let Ok(mut previous) = fw::File::open(&dest) {
        let archived = archive::inspect(&mut previous, &crate::TARGET)?;
        if archived.manifest != *manifest {
            return Err(Error::Version);
        }
        drop(previous);
        if fw::remove(source.as_ptr()) != 0 {
            return Err(Error::Io);
        }
    } else if fw::rename(source.as_ptr(), dest.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    Ok(())
}

unsafe fn archive_matching_sources(index: usize) -> Result<(), Error> {
    // A failed move must not allow an already installed source to resurrect a
    // deleted feature on the next boot. Finish consuming matching sources
    // before making deletion visible. Unrelated or invalid packages stay put.
    loop {
        let dir = fw::opendir(IMPORT_ROOT.as_ptr());
        if dir == 0 {
            return Err(Error::Io);
        }
        let mut source = [0u8; 160];
        let mut found = false;
        loop {
            let entry = fw::readdir(dir);
            if entry == 0 {
                break;
            }
            let name = bounded_name((entry + 1) as *const u8, 64);
            if !name.ends_with(b".cube") || !join(&mut source, cstr(IMPORT_ROOT), name, b"") {
                continue;
            }
            let Ok(mut input) = fw::File::open(&source) else {
                continue;
            };
            if let Ok(package) = archive::inspect(&mut input, &crate::TARGET) {
                if package.manifest == SLOTS[index].manifest {
                    found = true;
                    break;
                }
            }
        }
        fw::closedir(dir);
        if !found {
            return Ok(());
        }
        archive_source(&source, &SLOTS[index].manifest)?;
    }
}

pub unsafe fn register(descriptor: *const PluginV1) -> Result<(), Error> {
    if EXPECTED >= USED || descriptor.is_null() || (descriptor as usize) & 3 != 0 {
        return Err(Error::Registration);
    }
    let d = &*descriptor;
    if d.size != mem::size_of::<PluginV1>() as u32
        || d.magic != DESCRIPTOR_MAGIC
        || d.abi != 1
        || d.page_count == 0
        || d.page_count > 256
        || d.id.is_null()
        || d.activate.is_none()
        || d.deactivate.is_none()
        || d.title.is_none()
        || d.render.is_none()
        || d.event.is_none()
    {
        return Err(Error::Abi);
    }
    let id = bounded_name(d.id, 32);
    if id != cstr(&SLOTS[EXPECTED].manifest.id) || !REGISTERED.is_null() {
        return Err(Error::Registration);
    }
    REGISTERED = descriptor;
    Ok(())
}
unsafe fn load_image(index: usize) -> Result<(), Error> {
    if !SLOTS[index].descriptor.is_null() {
        return Ok(());
    }
    verify_installed(index)?;
    let path = module_path(cstr(&SLOTS[index].manifest.id), b"module.ko");
    admit_image(&path)?;
    // Owner tokens have a 24-bit generation and an 8-bit catalog index.
    let generation = RESIDENT_COUNT
        .checked_add(1)
        .filter(|n| *n <= 0x00ff_ffff)
        .ok_or(Error::Memory)?;
    let host = fw::heap_malloc(mem::size_of::<HostV1>() as u32) as *mut [u32; 5];
    if host.is_null() {
        return Err(Error::Memory);
    }
    // Failed constructors can also publish callbacks; never reuse their name
    // or host storage and never attempt rmmod in this boot session.
    RESIDENT_COUNT = generation;
    let mut module_name = *b"cube_generation_00000000\0";
    const HEX: &[u8] = b"0123456789abcdef";
    let tail = module_name.len() - 9;
    for i in 0..8 {
        module_name[tail + i] = HEX[((generation >> ((7 - i) * 4)) & 15) as usize];
    }
    EXPECTED = index;
    REGISTERED = ptr::null();
    let handle = fw::insmod(path.as_ptr(), module_name.as_ptr());
    EXPECTED = MAX_PLUGINS;
    if handle == 0 || REGISTERED.is_null() {
        fw::memory_admit(0)?;
        return Err(Error::Registration);
    }
    SLOTS[index].descriptor = REGISTERED;
    SLOTS[index].host = host as *const HostV1;
    SLOTS[index].generation = generation;
    ptr::write(
        host,
        [
            mem::size_of::<HostV1>() as u32,
            1,
            owner(index),
            ui::open_plugin_page as *const () as u32,
            ui::redraw_owner as *const () as u32,
        ],
    );
    fw::memory_admit(0)
}
pub unsafe fn activate(index: usize) -> Result<(), Error> {
    let result = activate_inner(index);
    if let Err(error) = result {
        if index < USED {
            SLOTS[index].error = error as i32;
        }
        record_error(error);
    }
    result
}
unsafe fn activate_inner(index: usize) -> Result<(), Error> {
    if index >= USED || SLOTS[index].removed {
        return Err(Error::NotFound);
    }
    if SLOTS[index].blocked {
        return Err(Error::Busy);
    }
    if SLOTS[index].active {
        return Ok(());
    }
    fw::memory_admit(0)?;
    storage::ensure(cstr(&SLOTS[index].manifest.id))?;
    load_image(index)?;
    fw::memory_admit(0)?;
    if ((*SLOTS[index].descriptor).activate.unwrap())(SLOTS[index].host) != 0 {
        fw::memory_admit(0)?;
        return Err(Error::Activation);
    }
    SLOTS[index].active = true;
    if let Err(error) = fw::memory_admit(0) {
        if ((*SLOTS[index].descriptor).deactivate.unwrap())() == 0 {
            SLOTS[index].active = false;
        } else {
            SLOTS[index].blocked = true;
        }
        return Err(error);
    }
    SLOTS[index].error = 0;
    Ok(())
}
unsafe fn exists_dir(path: &[u8]) -> bool {
    let dir = fw::opendir(path.as_ptr());
    if dir == 0 {
        return false;
    }
    fw::closedir(dir);
    true
}
unsafe fn marker(root: &[u8], name: &[u8]) -> Result<(), Error> {
    let mut path = [0; 160];
    join(&mut path, cstr(root), b"/", name);
    let fd = fw::open(path.as_ptr(), 6, 0o600);
    if fd < 0 {
        return Err(Error::Io);
    }
    let wrote = fw::write_all(fd, b"1");
    let synced = fw::fsync(fd);
    let closed = fw::close(fd);
    wrote?;
    if synced != 0 || closed != 0 {
        return Err(Error::Io);
    }
    Ok(())
}
unsafe fn backup_path(id: &[u8]) -> [u8; 160] {
    let mut path = [0; 160];
    join(&mut path, b"/data/cube/modules/.previous-", id, b"");
    path
}
unsafe fn recover_updates() {
    // The trial marker is the commit record. An interrupted trial restores the
    // previous files before any constructor executes after a reboot.
    let mut dir = fw::opendir(MODULE_ROOT.as_ptr());
    if dir == 0 {
        return;
    }
    loop {
        let entry = fw::readdir(dir);
        if entry == 0 {
            break;
        }
        let name = bounded_name((entry + 1) as *const u8, 64);
        let Some(id) = name.strip_prefix(b".previous-") else {
            continue;
        };
        if !cube_core::valid_id(id) {
            continue;
        }
        let mut identity = [0; 32];
        identity[..id.len()].copy_from_slice(id);
        let id = &identity[..id.len()];
        let previous = backup_path(id);
        let mut dest = [0; 160];
        join(&mut dest, cstr(MODULE_ROOT), id, b"");
        let trial = module_path(id, b"trial");
        let had_dest = exists_dir(&dest);
        let mut changed = false;
        if !had_dest || fw::File::open(&trial).is_ok() {
            if storage::rollback(id).is_err() {
                LAST_ERROR = Error::Io as i32;
                continue;
            }
            let Ok(retired) = retire_install(id, &dest) else {
                LAST_ERROR = Error::Io as i32;
                continue;
            };
            changed = had_dest;
            if fw::rename(previous.as_ptr(), dest.as_ptr()) != 0 {
                LAST_ERROR = Error::Io as i32;
            } else {
                changed = true;
                clean_stage(&retired);
            }
        } else {
            if storage::commit(id).is_ok() {
                clean_stage(&previous);
                changed = !exists_dir(&previous);
            } else {
                LAST_ERROR = Error::Io as i32;
            }
        }
        if changed {
            // Renaming/removing an entry can invalidate a real filesystem's
            // cursor. Restart only after progress, so I/O failures cannot spin.
            fw::closedir(dir);
            dir = fw::opendir(MODULE_ROOT.as_ptr());
            if dir == 0 {
                break;
            }
        }
    }
    if dir != 0 {
        fw::closedir(dir);
    }
    // Initial installs also carry a trial marker, but have no previous module
    // directory. Remove interrupted installs before cataloging any code.
    let mut dir = fw::opendir(MODULE_ROOT.as_ptr());
    if dir == 0 {
        return;
    }
    loop {
        let entry = fw::readdir(dir);
        if entry == 0 {
            break;
        }
        let id = bounded_name((entry + 1) as *const u8, 32);
        if !cube_core::valid_id(id) {
            continue;
        }
        let mut identity = [0; 32];
        identity[..id.len()].copy_from_slice(id);
        let id = &identity[..id.len()];
        if fw::File::open(&module_path(id, b"trial")).is_ok() {
            // A failed previous-generation recovery must keep both copies.
            if exists_dir(&backup_path(id)) {
                continue;
            }
            if storage::rollback(id).is_ok() {
                let mut dest = [0; 160];
                join(&mut dest, cstr(MODULE_ROOT), id, b"");
                if let Ok(retired) = retire_install(id, &dest) {
                    clean_stage(&retired);
                    fw::closedir(dir);
                    dir = fw::opendir(MODULE_ROOT.as_ptr());
                    if dir == 0 {
                        break;
                    }
                } else {
                    LAST_ERROR = Error::Io as i32;
                }
            } else {
                LAST_ERROR = Error::Io as i32;
            }
        } else if storage::commit(id).is_err() {
            LAST_ERROR = Error::Io as i32;
        }
    }
    if dir != 0 {
        fw::closedir(dir);
    }
}
unsafe fn update(index: usize, manifest: Manifest, stage: &[u8], dest: &[u8]) -> Result<(), Error> {
    // Admit before touching the old module or its resource tree. Both native
    // generations remain resident until reboot, including failed trials.
    let mut candidate = [0; 160];
    if !join(&mut candidate, cstr(stage), b"/module.ko", b"") {
        return Err(Error::Bounds);
    }
    admit_image(&candidate)?;
    let old = SLOTS[index];
    if !old.enabled {
        marker(stage, b"disabled")?;
    }
    marker(stage, b"trial")?;
    let previous = backup_path(cstr(&old.manifest.id));
    clean_stage(&previous);
    crate::keyboard::retire(owner(index));
    if old.active && ((*old.descriptor).deactivate.unwrap())() != 0 {
        return Err(Error::Busy);
    }
    SLOTS[index].active = false;
    ui::retire_owner(index as u32);
    let moved_old = fw::rename(dest.as_ptr(), previous.as_ptr()) == 0;
    if !moved_old || fw::rename(stage.as_ptr(), dest.as_ptr()) != 0 {
        let restored = !moved_old || fw::rename(previous.as_ptr(), dest.as_ptr()) == 0;
        SLOTS[index] = Slot {
            active: false,
            blocked: !restored,
            ..old
        };
        if !restored {
            SLOTS[index].error = Error::Busy as i32;
        } else if old.active {
            if let Err(e) = activate(index) {
                SLOTS[index].error = e as i32;
            }
        }
        return Err(Error::Io);
    }
    SLOTS[index] = Slot {
        manifest,
        enabled: old.enabled,
        ..Slot::EMPTY
    };
    // Disabled packages are still linked/registered now, so ABI or constructor
    // failure rolls back immediately rather than failing at next enable.
    let trial = storage::begin(cstr(&manifest.id), dest)
        .and_then(|()| load_image(index))
        .and_then(|()| if old.enabled { activate(index) } else { Ok(()) });
    let marker_path = module_path(cstr(&manifest.id), b"trial");
    let result = trial.and_then(|()| {
        if fw::remove(marker_path.as_ptr()) == 0 {
            Ok(())
        } else {
            Err(Error::Io)
        }
    });
    if let Err(error) = result {
        // activate() must clean up on failure; deactivate is additionally called
        // for rollback and must release every native callback/subscription.
        let candidate = SLOTS[index].descriptor;
        let cleanup = candidate.is_null() || ((*candidate).deactivate.unwrap())() == 0;
        let restored = if storage::rollback(cstr(&manifest.id)).is_ok() {
            match retire_install(cstr(&manifest.id), dest) {
                Ok(retired) if fw::rename(previous.as_ptr(), dest.as_ptr()) == 0 => {
                    clean_stage(&retired);
                    true
                }
                _ => false,
            }
        } else {
            false
        };
        SLOTS[index] = Slot {
            active: false,
            ..old
        };
        if cleanup && restored && old.active {
            if let Err(e) = activate(index) {
                SLOTS[index].error = e as i32;
            }
        } else if !cleanup || !restored {
            SLOTS[index].error = Error::Busy as i32;
            SLOTS[index].blocked = true;
        }
        ui::invalidate_all();
        return Err(error);
    }
    if let Err(e) = storage::commit(cstr(&manifest.id)) {
        LAST_ERROR = e as i32;
    } else {
        clean_stage(&previous);
    }
    ui::invalidate_all();
    Ok(())
}
unsafe fn admit_image(path: &[u8]) -> Result<(), Error> {
    let mut file = fw::File::open(path)?;
    let budget = cube_core::elf::load_budget(&mut file)?;
    fw::memory_admit(budget)
}
unsafe fn verify_installed(index: usize) -> Result<(), Error> {
    use sha2::{Digest, Sha256};
    let manifest = SLOTS[index].manifest;
    for (name, expected) in [
        (b"module.ko".as_slice(), manifest.module_sha256),
        (b"icon.bin".as_slice(), manifest.icon_sha256),
    ] {
        let path = module_path(cstr(&manifest.id), name);
        let mut file = fw::File::open(&path)?;
        let mut buffer = [0u8; 512];
        let mut offset = 0;
        let mut sha = Sha256::new();
        while offset < file.length {
            let n = core::cmp::min(512, file.length - offset) as usize;
            file.read_at(offset, &mut buffer[..n])?;
            sha.update(&buffer[..n]);
            offset += n as u32;
        }
        let digest: [u8; 32] = sha.finalize().into();
        if digest != expected {
            return Err(Error::Checksum);
        }
        if name == b"module.ko" {
            let size = file.length;
            cube_core::elf::verify(
                &mut file,
                archive::Entry {
                    offset: 0,
                    size,
                    crc: 0,
                },
            )?;
        }
    }
    Ok(())
}
pub unsafe fn set_enabled(index: usize, enable: bool) -> Result<(), Error> {
    if index >= USED || SLOTS[index].removed {
        return Err(Error::NotFound);
    }
    let path = module_path(cstr(&SLOTS[index].manifest.id), b"disabled");
    if enable {
        activate(index)?;
        if fw::File::open(&path).is_ok() && fw::remove(path.as_ptr()) != 0 {
            let d = &*SLOTS[index].descriptor;
            if (d.deactivate.unwrap())() == 0 {
                SLOTS[index].active = false;
            }
            return Err(Error::Io);
        }
    } else {
        // Persist the desired state before stopping any live code. A failed
        // write therefore leaves the previously active plugin running.
        let fd = fw::open(path.as_ptr(), 6, 0o600);
        if fd < 0 {
            return Err(Error::Io);
        }
        let written = fw::write_all(fd, b"1");
        let synced = fw::fsync(fd);
        let closed = fw::close(fd);
        written?;
        if synced != 0 || closed != 0 {
            return Err(Error::Io);
        }
        if SLOTS[index].active {
            let d = &*SLOTS[index].descriptor;
            if (d.deactivate.unwrap())() != 0 {
                fw::remove(path.as_ptr());
                return Err(Error::Busy);
            }
            SLOTS[index].active = false;
        }
    }
    SLOTS[index].enabled = enable;
    SLOTS[index].error = 0;
    ui::invalidate_all();
    Ok(())
}
pub unsafe fn uninstall(index: usize) -> Result<(), Error> {
    if index >= USED || SLOTS[index].removed {
        return Err(Error::NotFound);
    }
    archive_matching_sources(index)?;
    set_enabled(index, false)?;
    let id = SLOTS[index].manifest.id;
    let mut path = [0u8; 160];
    join(&mut path, cstr(MODULE_ROOT), cstr(&id), b"");
    let mut removed = [0u8; 160];
    join(
        &mut removed,
        b"/data/cube/modules/.removed-",
        cstr(&id),
        b"",
    );
    // An atomic rename removes the complete generation from the catalog. Code
    // stays resident until reboot; its callbacks are never freed under the UI.
    clean_stage(&removed);
    if fw::rename(path.as_ptr(), removed.as_ptr()) != 0 {
        return Err(Error::Io);
    }
    SLOTS[index].removed = true;
    let mut disabled = [0u8; 160];
    join(&mut disabled, cstr(&removed), b"/disabled", b"");
    fw::remove(disabled.as_ptr());
    clean_stage(&removed);
    ui::invalidate_all();
    Ok(())
}
