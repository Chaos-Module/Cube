// SPDX-License-Identifier: AGPL-3.0-only
use crate::{directory, firmware as fw, ipc, plugins};
use core::{mem, ptr};
use cube_core::Error;
use cube_sdk::{
    DirectoryEntryV1, DirectoryUiV1, FileUiV1, UiV1, ROW_CHECKED, ROW_INFO, ROW_LINK, ROW_MARQUEE,
    ROW_RADIO, ROW_SWITCH, ROW_TEXT, ROW_WRAP,
};
pub const PAGE_COUNT: usize = 11;
pub const KEYBOARD: usize = 10;
pub const PULSE_MS: u32 = 16;
const SETTLE_FRAMES: u32 = 20;
const FRAME_COUNT: usize = 24;
const HOME: usize = 0;
const MAX_ROWS: usize = cube_core::MAX_PLUGINS + 3;
const ABOUT: usize = 1;
const FIRST_PLUGIN: usize = 2;
const LAST_PLUGIN: usize = 9;
const SWITCH_EVENT: u32 = 1 << 31;
#[derive(Clone, Copy)]
struct CachedRow {
    object: u32,
    action: u32,
    callback: u32,
    kind: u32,
    flags: u32,
    event_epoch: u32,
    title_hash: u64,
    sub_hash: u64,
}
impl CachedRow {
    const EMPTY: Self = Self {
        object: 0,
        action: 0,
        callback: 0,
        kind: 0,
        flags: 0,
        event_epoch: 0,
        title_hash: 0,
        sub_hash: 0,
    };
}
#[derive(Clone, Copy)]
struct Page {
    desc: u32,
    root: u32,
    page: usize,
    token: u32,
    header: u32,
    version: u32,
    generation: u32,
    content: u32,
    title: u32,
    data: u32,
    dirty: bool,
    resumed: bool,
    entry: bool,
    icon_path: [u8; 160],
    image: u32,
    epoch: u32,
    rebuild: bool,
    count: usize,
    rows: [CachedRow; MAX_ROWS],
}
impl Page {
    const EMPTY: Self = Self {
        desc: 0,
        root: 0,
        page: HOME,
        token: 0,
        header: 0,
        version: 0,
        generation: 0,
        content: 0,
        title: 0,
        data: 0,
        dirty: false,
        resumed: false,
        entry: false,
        icon_path: [0; 160],
        image: 0,
        epoch: 0,
        rebuild: false,
        count: 0,
        rows: [CachedRow::EMPTY; MAX_ROWS],
    };
}
static mut PAGES: [Page; FRAME_COUNT] = [Page::EMPTY; FRAME_COUNT];
static mut FRONT: bool = false;
static mut CURRENT: usize = 0;
static mut LAST_ACTIVE_PAGE: usize = HOME;
static mut BUILD_PID: usize = 0;
static mut PREVIOUS: u32 = 0;
static mut ROWS: usize = 0;
static mut PLUGIN_ROWS: usize = 0;
static mut PLUGIN_RENDERING: bool = false;
static mut UPDATING: bool = false;
static mut LAYOUT_DIRTY: bool = false;
static mut NEXT_EPOCH: u32 = 0;
#[derive(Clone, Copy)]
struct Route {
    data: u32,
    token: u32,
}
impl Route {
    const EMPTY: Self = Self { data: 0, token: 0 };
}
// Native activity roots may be released while covered. Route ownership belongs
// to the logical stack depth, and must survive destruction of the LVGL tree.
static mut ROUTES: [Route; PAGE_COUNT] = [Route::EMPTY; PAGE_COUNT];
#[derive(Clone, Copy)]
struct Navigation {
    target: usize,
    data: u32,
    age: u32,
    token: u32,
    sent: bool,
    source_desc: u32,
    source_root: u32,
    source_token: u32,
}
static mut NAVIGATION: Option<Navigation> = None;
static mut NEXT_TOKEN: u32 = 0;
unsafe fn epoch() -> u32 {
    NEXT_EPOCH = NEXT_EPOCH % 32767 + 1;
    NEXT_EPOCH
}
static mut ARMED_DELETE: usize = usize::MAX;
static mut REMOVE_REQUEST: usize = usize::MAX;
static mut TOGGLE_REQUEST: usize = usize::MAX;
static mut NOTE: i32 = 0;
static mut NOTE_OWNER: usize = usize::MAX;
static mut SETTLE: u32 = 0;

unsafe fn pid(desc: u32) -> Option<usize> {
    if desc == 0 {
        return None;
    }
    let key = ptr::read_volatile((desc + 0x14) as *const u32);
    let n = (key & 65535) as usize;
    if key >> 16 == ipc::APP_ID && n < PAGE_COUNT {
        Some(n)
    } else {
        None
    }
}
unsafe fn live(page: usize) -> bool {
    page < FRAME_COUNT
        && PAGES[page].desc != 0
        && PAGES[page].root != 0
        && ptr::read_volatile((PAGES[page].desc + 0x30) as *const u32) == PAGES[page].root
}
unsafe fn instance(desc: u32) -> Option<usize> {
    (0..FRAME_COUNT).find(|&n| desc != 0 && PAGES[n].desc == desc && live(n))
}
unsafe fn hide(n: usize) {
    if live(n) {
        for object in [PAGES[n].content, PAGES[n].title] {
            if object != 0 {
                fw::add_flag(object, 1);
            }
        }
    }
}
unsafe fn bind(n: usize, route: Route) {
    if PAGES[n].data != route.data || (PAGES[n].page == KEYBOARD && PAGES[n].token != route.token) {
        PAGES[n].data = route.data;
        PAGES[n].rebuild = true;
        hide(n);
    }
    PAGES[n].token = route.token;
    PAGES[n].dirty = true;
}
unsafe fn route_matches(n: usize) -> bool {
    let page = PAGES[n].page;
    page < FIRST_PLUGIN
        || (ROUTES[page].token != 0
            && PAGES[n].token == ROUTES[page].token
            && PAGES[n].data == ROUTES[page].data)
}
unsafe fn forget_descendants(page: usize) {
    if page < KEYBOARD {
        for route in &mut ROUTES[(page + 1).max(FIRST_PLUGIN)..KEYBOARD] {
            *route = Route::EMPTY;
        }
        ROUTES[KEYBOARD] = Route::EMPTY;
    }
}
unsafe fn cancel_navigation(nav: Navigation) {
    if NAVIGATION.map(|pending| pending.token) != Some(nav.token) {
        return;
    }
    NAVIGATION = None;
    if nav.target == KEYBOARD {
        crate::keyboard::closed(nav.token);
    }
    if FRONT && live(CURRENT) && PAGES[CURRENT].root == fw::top_root() {
        forget_descendants(PAGES[CURRENT].page);
    }
}
unsafe fn prepare_route(n: usize, token: u32) -> bool {
    let page = PAGES[n].page;
    if let Some(nav) = NAVIGATION.filter(|nav| nav.target == page) {
        if !nav.sent || nav.token != token {
            return false;
        }
        let route = Route {
            data: nav.data,
            token: nav.token,
        };
        ROUTES[page] = route;
        forget_descendants(page);
        bind(n, route);
        return true;
    }
    // .043 passes shared request data, not a saved per-activity token, during
    // recreation/return. Only our retained route may restore an existing depth.
    if page >= FIRST_PLUGIN && ROUTES[page].token != 0 {
        let changed = !route_matches(n) || PAGES[n].content == 0;
        bind(n, ROUTES[page]);
        return changed;
    }
    false
}
unsafe fn leave(desc: u32) {
    // A retiring instance of the same registered page is still a different
    // frame. Never let its late pause/stop mutate the current frame.
    if let Some(n) = instance(desc) {
        PAGES[n].resumed = false;
        // The firmware animates this root out. Keep its rendered tree visible;
        // resumed/FRONT/top_root already prevent background input dispatch.
        if n == CURRENT {
            FRONT = false;
            ARMED_DELETE = usize::MAX;
        }
    }
}
pub unsafe extern "C" fn on_create(desc: u32, root: u32, token: u32) -> i32 {
    let Some(page) = pid(desc).filter(|_| root != 0) else {
        return 0;
    };
    let n = (0..FRAME_COUNT)
        .find(|&n| PAGES[n].desc == desc && PAGES[n].root == root)
        .or_else(|| (0..FRAME_COUNT).find(|&n| !live(n)));
    let Some(n) = n else {
        return -(Error::Capacity as i32);
    };
    if PAGES[n].desc != desc || PAGES[n].root != root {
        PAGES[n] = Page {
            desc,
            root,
            page,
            dirty: true,
            entry: page == HOME,
            epoch: epoch(),
            ..Page::EMPTY
        };
    }
    // Route parameters are owned by a unique request, never inferred from
    // CURRENT, a reused depth, or a parent's intermediate resume.
    prepare_route(n, token);
    // Native pages construct their destination before the compositor starts.
    // This is a new root, never the object tree dispatching the originating tap.
    render(n);
    0
}
pub unsafe extern "C" fn on_foreground_data(desc: u32, token: u32) -> i32 {
    if let Some(n) = instance(desc) {
        if prepare_route(n, token) {
            // A cached destination belongs to a different root than the source.
            // Resolve its fresh route before the first native transition frame.
            render(n);
        }
    }
    0
}
pub unsafe extern "C" fn on_resume(desc: u32) -> i32 {
    let resumed = if desc == 0 && live(CURRENT) {
        Some(CURRENT)
    } else {
        instance(desc)
    };
    let Some(n) = resumed else { return 0 };
    PAGES[n].resumed = true;
    if fw::top_root() == PAGES[n].root {
        foreground(n);
    }
    0
}
unsafe fn foreground(n: usize) {
    if let Some(nav) = NAVIGATION {
        if nav.target == PAGES[n].page {
            // A cached frame may resume before receiving fresh data. Keep it
            // hidden until the token-specific foreground callback binds it.
            if PAGES[n].token != nav.token {
                return;
            }
        }
        // An intermediate parent resume must not consume another page's data.
    }
    let page = PAGES[n].page;
    if !route_matches(n) {
        if ROUTES[page].token == 0 {
            return;
        }
        bind(n, ROUTES[page]);
        render(n);
    }
    if NAVIGATION.map(|nav| nav.target == page).unwrap_or(false) {
        NAVIGATION = None;
    }
    if NAVIGATION.is_none() {
        forget_descendants(page);
    }
    if page == HOME && (PAGES[n].entry || (!FRONT && LAST_ACTIVE_PAGE == HOME)) {
        PAGES[n].entry = false;
        plugins::request_scan();
    }
    CURRENT = n;
    LAST_ACTIVE_PAGE = page;
    FRONT = true;
    PAGES[n].dirty = true;
    SETTLE = SETTLE_FRAMES;
    // Business refresh/import waits until the native transition has settled.
}
pub unsafe extern "C" fn on_pause(desc: u32) -> i32 {
    leave(desc);
    0
}
pub unsafe extern "C" fn on_stop(desc: u32) -> i32 {
    if let Some(n) = instance(desc) {
        // A cached keyboard has left the stack but its tree may survive. End
        // only that session; screen-off retains the same native top root.
        if PAGES[n].page == KEYBOARD && fw::top_root() != PAGES[n].root {
            crate::keyboard::closed(PAGES[n].token);
        }
    }
    leave(desc);
    0
}
pub unsafe extern "C" fn on_ui_destroy(desc: u32) -> i32 {
    if let Some(n) = instance(desc) {
        if PAGES[n].page == KEYBOARD {
            crate::keyboard::closed(PAGES[n].token);
        }
        PAGES[n] = Page::EMPTY;
        if CURRENT == n {
            FRONT = false;
        }
    }
    0
}
pub unsafe fn retire_owner(owner: u32) {
    for n in 0..FRAME_COUNT {
        if (FIRST_PLUGIN..=LAST_PLUGIN).contains(&PAGES[n].page) && PAGES[n].data & 255 == owner {
            hide(n);
            PAGES[n].rebuild = true;
            PAGES[n].dirty = true;
            // All event identities from the retired generation become invalid.
            for row in &mut PAGES[n].rows {
                row.event_epoch = 0;
            }
        }
    }
}
pub unsafe fn invalidate_all() {
    for p in PAGES.iter_mut() {
        p.dirty = true;
    }
}
pub unsafe extern "C" fn redraw_owner(owner: u32) {
    let Some(index) = plugins::owner_slot(owner) else {
        return;
    };
    for p in &mut PAGES {
        if (FIRST_PLUGIN..=LAST_PLUGIN).contains(&p.page) && p.data & 255 == index as u32 {
            p.dirty = true;
        }
    }
}
pub unsafe extern "C" fn open_plugin_page(owner: u32, page: u32) -> i32 {
    let Some(index) = plugins::owner_slot(owner) else {
        return -(Error::NotFound as i32);
    };
    let Some(slot) = plugins::slot(index) else {
        return -(Error::NotFound as i32);
    };
    if !slot.active || slot.descriptor.is_null() || page >= (*slot.descriptor).pages() {
        return -(Error::NotFound as i32);
    }
    if !FRONT
        || !live(CURRENT)
        || !(FIRST_PLUGIN..=LAST_PLUGIN).contains(&PAGES[CURRENT].page)
        || PAGES[CURRENT].data & 255 != (owner & 255)
    {
        return -(Error::Busy as i32);
    }
    if PAGES[CURRENT].page == LAST_PLUGIN {
        return -(Error::Capacity as i32);
    }
    navigate(PAGES[CURRENT].page + 1, (owner & 255) | (page << 8))
}
unsafe fn navigate(page: usize, data: u32) -> i32 {
    if NAVIGATION.is_some()
        || !FRONT
        || !live(CURRENT)
        || !route_matches(CURRENT)
        || PAGES[CURRENT].root != fw::top_root()
    {
        return -(Error::Busy as i32);
    }
    NEXT_TOKEN = NEXT_TOKEN.wrapping_add(1).max(1);
    NAVIGATION = Some(Navigation {
        target: page,
        data,
        age: 0,
        token: NEXT_TOKEN,
        sent: false,
        source_desc: PAGES[CURRENT].desc,
        source_root: PAGES[CURRENT].root,
        source_token: PAGES[CURRENT].token,
    });
    0
}
pub unsafe fn open_keyboard(owner: u32) -> i32 {
    if plugins::owner_slot(owner).is_none()
        || !FRONT
        || !live(CURRENT)
        || !(FIRST_PLUGIN..=LAST_PLUGIN).contains(&PAGES[CURRENT].page)
        || PAGES[CURRENT].data & 255 != (owner & 255)
    {
        return -(Error::Busy as i32);
    }
    let result = navigate(KEYBOARD, owner & 255);
    if result == 0 {
        crate::keyboard::bind_token(NEXT_TOKEN);
    }
    result
}
pub unsafe fn keyboard_front() -> bool {
    FRONT
        && PAGES[CURRENT].page == KEYBOARD
        && live(CURRENT)
        && route_matches(CURRENT)
        && PAGES[CURRENT].root == fw::top_root()
}
pub unsafe fn keyboard_dirty() {
    for p in &mut PAGES {
        if p.page == KEYBOARD {
            p.dirty = true;
        }
    }
}
pub unsafe fn keyboard_back() {
    if keyboard_front() {
        fw::page_back();
    }
}

unsafe fn open_root(index: usize) {
    if plugins::slot(index).is_some() {
        NOTE = 0;
        NOTE_OWNER = index;
        ARMED_DELETE = usize::MAX;
        navigate(FIRST_PLUGIN, index as u32);
    }
}
pub unsafe fn poll() {
    if !FRONT
        && NAVIGATION.is_none()
        && REMOVE_REQUEST == usize::MAX
        && TOGGLE_REQUEST == usize::MAX
    {
        return;
    }
    let top = fw::top_root();
    if let Some(n) = (0..FRAME_COUNT).find(|&n| live(n) && PAGES[n].root == top && PAGES[n].resumed)
    {
        if !FRONT
            || CURRENT != n
            || NAVIGATION
                .map(|v| v.target == PAGES[n].page && v.token == PAGES[n].token)
                .unwrap_or(false)
        {
            foreground(n);
        }
    } else if FRONT && (!live(CURRENT) || PAGES[CURRENT].root != top) {
        FRONT = false;
    }
    SETTLE = SETTLE.saturating_sub(1);
    if let Some(mut nav) = NAVIGATION {
        if !nav.sent {
            let source = instance(nav.source_desc).filter(|&n| {
                PAGES[n].root == nav.source_root
                    && PAGES[n].token == nav.source_token
                    && PAGES[n].resumed
                    && route_matches(n)
                    && PAGES[n].root == top
            });
            if source.is_none() {
                cancel_navigation(nav);
                return;
            }
            nav.sent = true;
            NAVIGATION = Some(nav);
            let result = fw::page_goto((ipc::APP_ID << 16) | nav.target as u32, nav.token, 0, 0);
            if result < 0 {
                cancel_navigation(nav);
            }
        } else {
            nav.age += 1;
            if nav.age >= 3000 / PULSE_MS {
                cancel_navigation(nav);
            } else {
                NAVIGATION = Some(nav);
            }
        }
    }
    if REMOVE_REQUEST != usize::MAX {
        let index = REMOVE_REQUEST;
        REMOVE_REQUEST = usize::MAX;
        let result = plugins::uninstall(index);
        NOTE_OWNER = index;
        NOTE = result.err().map(|e| e as i32).unwrap_or(0);
        invalidate_all();
        if result.is_ok()
            && FRONT
            && PAGES[CURRENT].page == FIRST_PLUGIN
            && PAGES[CURRENT].data & 255 == index as u32
        {
            fw::page_back();
        }
    }
    if TOGGLE_REQUEST != usize::MAX {
        let index = TOGGLE_REQUEST;
        TOGGLE_REQUEST = usize::MAX;
        if let Some(slot) = plugins::slot(index) {
            let enable = !slot.active;
            NOTE_OWNER = index;
            NOTE = plugins::set_enabled(index, enable)
                .err()
                .map(|e| e as i32)
                .unwrap_or(0);
        }
        invalidate_all();
    }
    if FRONT && SETTLE == 0 && PAGES[CURRENT].dirty {
        render(CURRENT);
    }
}
pub unsafe fn background_ready() -> bool {
    FRONT && SETTLE == 0 && NAVIGATION.is_none() && PAGES[CURRENT].page == HOME
}
unsafe fn text_label(parent: u32, text: *const u8, width: i32, color: u32) -> u32 {
    let label = fw::label_create(parent);
    if label != 0 {
        fw::style_apply(label, 0x2010ce5c, 255, 0);
        fw::local_style(label, 88, color, 0);
        fw::label_long(label, 0);
        fw::size(label, width, fw::SIZE_CONTENT);
        fw::label_text(label, text);
        fw::clear_flag(label, 0x12);
    }
    label
}
unsafe fn header_icon(index: usize) {
    let mut changed = false;
    if PAGES[BUILD_PID].header == 0 {
        let header = fw::object_create(PAGES[BUILD_PID].content, 0);
        if header == 0 {
            return;
        }
        for prop in [0x10, 0x11, 0x12, 0x13, 0x30] {
            fw::local_style(header, prop, 0, 0);
        }
        fw::local_style(header, 29, 0, 0);
        fw::clear_flag(header, 0x12);
        fw::size(header, 336, fw::SIZE_CONTENT);
        fw::align(header, 2, 0, 8);
        PAGES[BUILD_PID].header = header;
        changed = true;
    }
    let header = PAGES[BUILD_PID].header;
    if PAGES[BUILD_PID].image == 0 {
        PAGES[BUILD_PID].icon_path = plugins::icon_path(index);
        let image = fw::image_create(header, 0);
        if image == 0 {
            return;
        }
        fw::image_source(image, PAGES[BUILD_PID].icon_path.as_ptr());
        fw::size(image, 90, 90);
        fw::align(image, 2, 0, 0);
        PAGES[BUILD_PID].image = image;
        changed = true;
    }
    if PAGES[BUILD_PID].version == 0 {
        let text = plugins::slot(index).unwrap().manifest.version.as_ptr();
        let version = text_label(header, text, 304, 0x888888);
        if version != 0 {
            // LV_TEXT_ALIGN_CENTER is 2; 1 left-aligns within the wide label.
            fw::local_style(version, 94, 2, 0);
            fw::align(version, 2, 0, 96);
        }
        PAGES[BUILD_PID].version = version;
        changed = true;
    }
    // Resolve the wrapped label and content-sized header before placing rows.
    // The first option follows the whole block, never an unresolved label.
    if changed {
        fw::layout(header);
    }
    PREVIOUS = header;
}
unsafe fn style_row(object: u32, flags: u32) {
    if flags & (ROW_WRAP | ROW_MARQUEE) == 0 || flags & ROW_TEXT != 0 {
        return;
    }
    // The exact native row updater loads primary at +0x3c and text box at
    // +0x38. Do not guess the label by child order (trailing widgets vary).
    let primary = ptr::read_volatile((object + 0x3c) as *const u32);
    let text_box = ptr::read_volatile((object + 0x38) as *const u32);
    if primary == 0 || text_box == 0 {
        return;
    }
    fw::label_long(primary, if flags & ROW_MARQUEE != 0 { 3 } else { 0 });
    fw::height(
        primary,
        if flags & ROW_MARQUEE != 0 {
            48
        } else {
            fw::SIZE_CONTENT
        },
    );
    fw::row_layout(object);
    fw::layout(object);
    let mut area = [0i32; 4];
    fw::coords(text_box, area.as_mut_ptr());
    fw::height(object, (area[3] - area[1] + 1 + 32).max(112));
    fw::row_layout(object);
}
unsafe fn hash_text(text: *const u8) -> u64 {
    if text.is_null() {
        return 0;
    }
    let mut hash = 0xcbf29ce484222325u64;
    for i in 0..4096 {
        let byte = *text.add(i);
        if byte == 0 {
            break;
        }
        hash = (hash ^ byte as u64).wrapping_mul(0x100000001b3);
    }
    hash
}
unsafe fn truncate_rows(count: usize) {
    let page = &mut PAGES[BUILD_PID];
    for row in &mut page.rows[count..page.count] {
        if row.object != 0 {
            fw::delete(row.object);
        }
        *row = CachedRow::EMPTY;
    }
    page.count = count;
    LAYOUT_DIRTY = true;
}
unsafe fn create_row(
    parent: u32,
    title: *const u8,
    subtitle: *const u8,
    action: u32,
    flags: u32,
    callback: u32,
) -> u32 {
    let limit = if PAGES[BUILD_PID].page == HOME {
        MAX_ROWS
    } else {
        40
    };
    if ROWS >= limit
        || action > 65535
        || title.is_null()
        || flags & !255 != 0
        || flags & (ROW_WRAP | ROW_MARQUEE) == (ROW_WRAP | ROW_MARQUEE)
        || (flags & ROW_TEXT != 0
            && (flags & (ROW_LINK | ROW_SWITCH | ROW_RADIO | ROW_MARQUEE) != 0
                || !subtitle.is_null()))
    {
        return 0;
    }
    let modes = flags & (ROW_LINK | ROW_SWITCH | ROW_RADIO);
    if modes.count_ones() > 1 {
        return 0;
    }
    let kind =
        flags & (ROW_INFO | ROW_LINK | ROW_SWITCH | ROW_RADIO | ROW_TEXT | ROW_WRAP | ROW_MARQUEE);
    let title_hash = hash_text(title);
    let sub_hash = hash_text(subtitle);
    let old = PAGES[BUILD_PID].rows[ROWS];
    let existing = ROWS < PAGES[BUILD_PID].count
        && old.action == action
        && old.callback == callback
        && old.kind == kind;
    let trailing = if flags & ROW_SWITCH != 0 {
        1
    } else if flags & ROW_RADIO != 0 {
        6
    } else if flags & ROW_LINK != 0 {
        3
    } else {
        0
    };
    let object;
    let event_epoch = if existing { old.event_epoch } else { epoch() };
    if existing {
        object = old.object;
        if old.title_hash != title_hash || old.sub_hash != sub_hash || old.flags != flags {
            if flags & ROW_TEXT != 0 {
                fw::label_text(object, title);
            } else {
                UPDATING = true;
                fw::row_update(
                    object,
                    ptr::null(),
                    if old.title_hash != title_hash {
                        title
                    } else {
                        ptr::null()
                    },
                    subtitle,
                    0,
                    (flags & ROW_CHECKED != 0) as u8,
                );
                UPDATING = false;
                style_row(object, flags);
            }
            if old.title_hash != title_hash || old.sub_hash != sub_hash {
                LAYOUT_DIRTY = true;
            }
        }
    } else {
        if ROWS < PAGES[BUILD_PID].count {
            truncate_rows(ROWS);
        }
        object = if flags & ROW_TEXT != 0 {
            text_label(parent, title, 304, 0xffffff)
        } else {
            fw::row_create(parent, title, subtitle, trailing)
        };
        if object == 0 {
            return 0;
        }
        if flags & (ROW_SWITCH | ROW_RADIO) != 0 {
            UPDATING = true;
            fw::row_update(
                object,
                ptr::null(),
                ptr::null(),
                subtitle,
                0,
                (flags & ROW_CHECKED != 0) as u8,
            );
            UPDATING = false;
        }
        style_row(object, flags);
        if flags & (ROW_INFO | ROW_TEXT) == 0 {
            let tag = (event_epoch << 16) | action;
            let control = if trailing == 1 || trailing == 6 {
                fw::row_trailing(object)
            } else {
                0
            };
            if trailing == 1 && control != 0 {
                fw::add_event(control, callback, 30, tag | SWITCH_EVENT);
            } else {
                fw::add_event(object, callback, 7, tag);
                if trailing == 6 && control != 0 {
                    fw::add_event(control, callback, 7, tag);
                }
            }
        }
        PAGES[BUILD_PID].count = ROWS + 1;
        LAYOUT_DIRTY = true;
    }
    if LAYOUT_DIRTY {
        if PREVIOUS == 0 {
            fw::align(object, 2, 0, 8);
        } else {
            fw::align_to(object, PREVIOUS, 14, 0, 8);
        }
    }
    PAGES[BUILD_PID].rows[ROWS] = CachedRow {
        object,
        action,
        callback,
        kind,
        flags,
        title_hash,
        sub_hash,
        event_epoch,
    };
    PREVIOUS = object;
    ROWS += 1;
    object
}
unsafe extern "C" fn row(
    parent: u32,
    title: *const u8,
    subtitle: *const u8,
    action: u32,
    flags: u32,
) -> u32 {
    if !PLUGIN_RENDERING || PLUGIN_ROWS >= 32 || parent != PAGES[BUILD_PID].content {
        return 0;
    }
    let object = create_row(
        parent,
        title,
        subtitle,
        action,
        flags,
        click as *const () as u32,
    );
    if object != 0 {
        PLUGIN_ROWS += 1;
    }
    object
}

unsafe extern "C" fn read_directory(
    owner: u32,
    path: *const u8,
    length: u32,
    offset: u32,
    rows: *mut DirectoryEntryV1,
    capacity: u32,
) -> i32 {
    if !is_rendering_owner(owner) {
        return -(Error::Busy as i32);
    }
    directory::read(path, length, offset, rows, capacity)
}

unsafe extern "C" fn read_preview(
    owner: u32,
    path: *const u8,
    length: u32,
    output: *mut u8,
    capacity: u32,
) -> i32 {
    if !is_rendering_owner(owner) {
        return -(Error::Busy as i32);
    }
    directory::read_preview(path, length, output, capacity)
}

unsafe fn is_rendering_owner(owner: u32) -> bool {
    PLUGIN_RENDERING && plugins::owner_slot(owner) == Some((PAGES[BUILD_PID].data & 255) as usize)
}
unsafe fn add(title: &[u8], subtitle: Option<&[u8]>, action: u32, flags: u32) {
    create_row(
        PAGES[BUILD_PID].content,
        title.as_ptr(),
        subtitle.map(|s| s.as_ptr()).unwrap_or(ptr::null()),
        action,
        flags,
        host_click as *const () as u32,
    );
}
unsafe fn error_text(code: i32) -> &'static [u8] {
    match code {
        0 => b"\0",
        x if x == Error::Checksum as i32 => "完整性校验失败\0".as_bytes(),
        x if x == Error::Target as i32 => "功能包不适配当前固件\0".as_bytes(),
        x if x == Error::Capacity as i32 => "最多可导入 64 个功能\0".as_bytes(),
        x if x == Error::Memory as i32 => "请停用部分功能并重启\0".as_bytes(),
        x if x == Error::Exists as i32 => "该功能本次启动已删除，请重启后导入\0".as_bytes(),
        x if x == Error::Version as i32 => "版本编号需高于已装版本\0".as_bytes(),
        x if x == Error::Registration as i32 => "模块注册失败\0".as_bytes(),
        x if x == Error::Busy as i32 => "功能正在使用，无法停用\0".as_bytes(),
        x if x == Error::Io as i32 => "文件读写失败\0".as_bytes(),
        x if x == Error::MissingEntry as i32 || x == Error::Manifest as i32 => {
            "不是有效的 Cube 功能包\0".as_bytes()
        }
        x if x == Error::ZipFormat as i32 || x == Error::Bounds as i32 => {
            "功能包格式错误或不完整\0".as_bytes()
        }
        x if x == Error::UnsupportedCompression as i32 => "请用 Cube 工具重新打包\0".as_bytes(),
        x if x == Error::Abi as i32 => "功能包接口版本不兼容\0".as_bytes(),
        x if x == Error::Icon as i32 => "功能图标格式不符合要求\0".as_bytes(),
        x if x == Error::Elf as i32
            || x == Error::UndefinedSymbol as i32
            || x == Error::Relocation as i32 =>
        {
            "功能模块需要重新构建\0".as_bytes()
        }
        x if x == Error::Activation as i32 => "功能初始化失败\0".as_bytes(),
        _ => "功能包无法加载\0".as_bytes(),
    }
}
unsafe fn title(frame: usize) -> *const u8 {
    let page = PAGES[frame].page;
    match page {
        HOME => b"Cube\0".as_ptr(),
        ABOUT => "关于\0".as_ptr(),
        KEYBOARD => crate::keyboard::title(),
        _ => {
            let index = (PAGES[frame].data & 255) as usize;
            if let Some(slot) = plugins::slot(index) {
                if page == FIRST_PLUGIN {
                    return slot.manifest.name.as_ptr();
                }
                if slot.active
                    && !slot.descriptor.is_null()
                    && PAGES[frame].data >> 8 < (*slot.descriptor).pages()
                {
                    return ((*slot.descriptor).title.unwrap())(PAGES[frame].data >> 8);
                }
            }
            "功能\0".as_ptr()
        }
    }
}
unsafe fn render(page: usize) {
    if !live(page) || !route_matches(page) {
        return;
    }
    let kind = PAGES[page].page;
    if (FIRST_PLUGIN..=LAST_PLUGIN).contains(&kind) {
        if let Some(slot) = plugins::slot((PAGES[page].data & 255) as usize) {
            if PAGES[page].generation != slot.generation {
                PAGES[page].generation = slot.generation;
                PAGES[page].rebuild = true;
            }
        }
    }
    if PAGES[page].rebuild {
        if PAGES[page].content != 0 {
            fw::delete(PAGES[page].content);
        }
        if PAGES[page].title != 0 {
            fw::delete(PAGES[page].title);
        }
        PAGES[page].content = 0;
        PAGES[page].title = 0;
        PAGES[page].image = 0;
        PAGES[page].header = 0;
        PAGES[page].version = 0;
        PAGES[page].count = 0;
        PAGES[page].rows = [CachedRow::EMPTY; MAX_ROWS];
        PAGES[page].rebuild = false;
    }
    if PAGES[page].content == 0 {
        PAGES[page].content = fw::content_create(PAGES[page].root);
        if PAGES[page].content == 0 {
            return;
        }
        fw::size(PAGES[page].content, 336, 424);
        fw::align(PAGES[page].content, 2, 0, 56);
        fw::content_pad(
            PAGES[page].content,
            if kind == KEYBOARD { 0 } else { 32 },
            0,
        );
        if kind == KEYBOARD {
            fw::clear_flag(PAGES[page].content, 0x10);
        }
    }
    if PAGES[page].title == 0 {
        PAGES[page].title = fw::title_create(PAGES[page].root, title(page), 1, 0, 0);
    }
    let content = PAGES[page].content;
    BUILD_PID = page;
    PREVIOUS = 0;
    ROWS = 0;
    PLUGIN_ROWS = 0;
    LAYOUT_DIRTY = false;
    match kind {
        HOME => {
            add("关于\0".as_bytes(), None, 1, ROW_LINK);
            let notices = plugins::notices();
            if notices & plugins::NOTICE_MEMORY != 0 {
                add(
                    "内存不足\0".as_bytes(),
                    Some("请停用部分功能并重启\0".as_bytes()),
                    0,
                    ROW_INFO,
                );
            }
            if notices & plugins::NOTICE_FORMAT != 0 {
                add(
                    "格式错误\0".as_bytes(),
                    Some("功能包格式错误或不完整\0".as_bytes()),
                    0,
                    ROW_INFO,
                );
            }
            for (i, slot) in plugins::slots().iter().enumerate() {
                if !slot.removed {
                    let sub = if slot.error != 0 {
                        Some(error_text(slot.error))
                    } else if !slot.enabled {
                        Some("已停用\0".as_bytes())
                    } else {
                        None
                    };
                    add(&slot.manifest.name, sub, 0x100 + i as u32, ROW_LINK);
                }
            }
        }
        ABOUT => {
            if PAGES[page].header == 0 {
                PAGES[page].header = crate::about::create(content);
            }
        }
        KEYBOARD => {
            crate::keyboard::render(content);
        }
        FIRST_PLUGIN..=LAST_PLUGIN => {
            let index = (PAGES[page].data & 255) as usize;
            let number = PAGES[page].data >> 8;
            if let Some(slot) = plugins::slot(index) {
                if kind == FIRST_PLUGIN {
                    header_icon(index);
                }
                if slot.active && !slot.descriptor.is_null() && number >= (*slot.descriptor).pages()
                {
                    add(
                        "此页面已更新，请返回功能首页\0".as_bytes(),
                        None,
                        0,
                        ROW_INFO,
                    );
                } else if slot.active && !slot.descriptor.is_null() {
                    let descriptor = &*slot.descriptor;
                    let mut api = UiV1 {
                        size: mem::size_of::<UiV1>() as u32,
                        abi: 1,
                        owner: plugins::owner(index),
                        parent: content,
                        row,
                    };
                    PLUGIN_RENDERING = true;
                    let render = descriptor.render.unwrap();
                    let result = if descriptor.has_directory_ui() {
                        api.size = mem::size_of::<FileUiV1>() as u32;
                        let file_ui = FileUiV1 {
                            directory: DirectoryUiV1 {
                                ui: api,
                                read_directory,
                            },
                            read_preview,
                        };
                        render(number, ptr::addr_of!(file_ui).cast::<UiV1>())
                    } else {
                        render(number, &api)
                    };
                    PLUGIN_RENDERING = false;
                    if result != 0 {
                        add("功能页面暂不可用\0".as_bytes(), None, 0, ROW_INFO);
                    }
                } else {
                    add(
                        "状态\0".as_bytes(),
                        Some(if slot.error != 0 {
                            error_text(slot.error)
                        } else {
                            "已停用\0".as_bytes()
                        }),
                        0,
                        ROW_INFO,
                    );
                }
                if kind == FIRST_PLUGIN {
                    if NOTE_OWNER == index && NOTE != 0 {
                        add("操作结果\0".as_bytes(), Some(error_text(NOTE)), 0, ROW_INFO);
                    }
                    add(
                        "启用功能\0".as_bytes(),
                        None,
                        31,
                        ROW_SWITCH | if slot.active { ROW_CHECKED } else { 0 },
                    );
                    add(
                        if ARMED_DELETE == index {
                            "再次点击确认删除\0".as_bytes()
                        } else {
                            "删除功能\0".as_bytes()
                        },
                        None,
                        32,
                        0,
                    );
                }
            } else {
                add("功能已删除\0".as_bytes(), None, 0, ROW_INFO);
            }
        }
        _ => {}
    }
    if ROWS < PAGES[page].count {
        truncate_rows(ROWS);
    }
    PAGES[page].dirty = false;
    // Presentation belongs to the native root; no full-screen overlay is added.
    for object in [PAGES[page].content, PAGES[page].title] {
        if object != 0 {
            fw::clear_flag(object, 1);
        }
    }
}
unsafe fn event_action(event: u32) -> Option<(usize, u32)> {
    if event == 0
        || UPDATING
        || NAVIGATION.is_some()
        || REMOVE_REQUEST != usize::MAX
        || TOGGLE_REQUEST != usize::MAX
    {
        return None;
    }
    let tag = fw::event_data(event);
    let expected = if tag & SWITCH_EVENT != 0 { 30 } else { 7 };
    if fw::event_code(event) != expected {
        return None;
    }
    let page = CURRENT;
    let epoch = (tag >> 16) & 32767;
    if !FRONT
        || page != CURRENT
        || !live(page)
        || !route_matches(page)
        || PAGES[page].rebuild
        || PAGES[page].root != fw::top_root()
        || !PAGES[page].rows[..PAGES[page].count]
            .iter()
            .any(|row| row.event_epoch == epoch && row.action == (tag & 65535))
    {
        return None;
    }
    Some((page, tag & 65535))
}
unsafe extern "C" fn host_click(event: u32) -> u32 {
    let Some((page, action)) = event_action(event) else {
        return 0;
    };
    if PAGES[page].page == HOME {
        match action {
            1 => {
                navigate(ABOUT, 0);
            }
            a if (0x100..0x110).contains(&a) => open_root((a - 0x100) as usize),
            _ => {}
        }
    } else if PAGES[page].page == FIRST_PLUGIN {
        let index = (PAGES[page].data & 255) as usize;
        match action {
            31 => {
                ARMED_DELETE = usize::MAX;
                TOGGLE_REQUEST = index;
            }
            32 => {
                if ARMED_DELETE == index {
                    REMOVE_REQUEST = index;
                    ARMED_DELETE = usize::MAX;
                } else {
                    ARMED_DELETE = index;
                    PAGES[page].dirty = true;
                }
            }
            _ => {}
        }
    }
    0
}
unsafe extern "C" fn click(event: u32) -> u32 {
    let Some((page, action)) = event_action(event) else {
        return 0;
    };
    if (FIRST_PLUGIN..=LAST_PLUGIN).contains(&PAGES[page].page) {
        let index = (PAGES[page].data & 255) as usize;
        if let Some(slot) = plugins::slot(index) {
            if slot.active
                && !slot.descriptor.is_null()
                && PAGES[page].data >> 8 < (*slot.descriptor).pages()
            {
                ARMED_DELETE = usize::MAX;
                ((*slot.descriptor).event.unwrap())(PAGES[page].data >> 8, action);
            }
        }
    }
    0
}
