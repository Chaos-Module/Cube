// SPDX-License-Identifier: AGPL-3.0-only
//! Shared native keyboard. Business data stays with the requesting module.
use crate::{firmware as fw, plugins, ui};
use core::mem;
use cube_core::{
    input::{Input, Layer, DECIMAL, MAX_CAPACITY, SIGNED},
    Error,
};
type Complete = unsafe extern "C" fn(u32, u32, u32, *const u8) -> i32;
#[repr(C)]
#[derive(Clone, Copy)]
pub struct Request {
    size: u32,
    abi: u32,
    owner: u32,
    mode: u32,
    title: *const u8,
    initial: *const u8,
    capacity: u32,
    complete: Option<Complete>,
    user_data: u32,
}
const SHIFT: u32 = 0x100;
const BACK: u32 = 0x101;
const CLEAR: u32 = 0x102;
const DONE: u32 = 0x103;
const SYMBOLS: u32 = 0x104;
const CHINESE: u32 = 0x105;
const MORE: u32 = 0x106;
const CANCEL: u32 = 0x107;
const LEFT: u32 = 0x108;
const RIGHT: u32 = 0x109;
const NEWLINE: u32 = 0x10a;
const CAND: u32 = 0x200;
const CJK: u32 = 0x400;
const CJK_SYMBOLS: &str = "，。！？：；（）【】《》、\"“”‘’￥…—";
static mut INPUT: Input = Input::EMPTY;
static mut ACTIVE: bool = false;
static mut SESSION_TOKEN: u32 = 0;
static mut HANDLED: bool = false;
static mut DISMISSED: bool = false;
static mut FINISH: Option<bool> = None;
static mut OWNER: u32 = 0;
static mut USER_DATA: u32 = 0;
static mut CALLBACK: Option<Complete> = None;
static mut TITLE: [u8; 64] = [0; 64];
static mut ERROR: bool = false;
static mut BROWSING: bool = false;
static mut VIEW: u32 = 0;
static mut VIEW_PARENT: u32 = 0;
static mut VIEW_MODE: u32 = u32::MAX;
static mut LAYOUT_EPOCH: u32 = 0;
static mut LABEL: u32 = 0;
static mut KEYS: u32 = 0;
static mut EDITOR: u32 = 0;
static mut SHOWN: [u8; MAX_CAPACITY] = [0; MAX_CAPACITY];
static mut SHOWN_LEN: usize = usize::MAX;
static mut LETTERS: [u32; 26] = [0; 26];
static mut CANDIDATES: [u32; 128] = [0; 128];
static mut DISPLAY: [u8; 64] = [0; 64];
unsafe fn copy<const N: usize>(source: *const u8, out: &mut [u8; N]) -> Result<usize, Error> {
    if source.is_null() {
        return Err(Error::Bounds);
    }
    out.fill(0);
    for i in 0..N {
        let value = *source.add(i);
        if value == 0 {
            core::str::from_utf8(&out[..i]).map_err(|_| Error::Manifest)?;
            return Ok(i);
        }
        out[i] = value;
    }
    Err(Error::Bounds)
}
pub unsafe fn request(source: *const Request) -> Result<(), Error> {
    if ACTIVE {
        return Err(Error::Busy);
    }
    if source.is_null() || source as usize & 3 != 0 {
        return Err(Error::Bounds);
    }
    let request = *source;
    if request.size != mem::size_of::<Request>() as u32
        || request.abi != 1
        || request.complete.is_none()
    {
        return Err(Error::Abi);
    }
    let index = plugins::owner_slot(request.owner).ok_or(Error::NotFound)?;
    let slot = plugins::slot(index).ok_or(Error::NotFound)?;
    if !slot.active {
        return Err(Error::Busy);
    }
    if request.initial.is_null() {
        return Err(Error::Bounds);
    }
    let mut n = 0;
    while n < MAX_CAPACITY && *request.initial.add(n) != 0 {
        n += 1;
    }
    if n == MAX_CAPACITY {
        return Err(Error::Bounds);
    }
    let initial = core::slice::from_raw_parts(request.initial, n);
    let mut title = [0u8; 64];
    copy(request.title, &mut title)?;
    INPUT.reset(initial, request.mode, request.capacity as usize)?;
    TITLE = title;
    OWNER = request.owner;
    USER_DATA = request.user_data;
    CALLBACK = request.complete;
    ACTIVE = true;
    HANDLED = false;
    DISMISSED = false;
    FINISH = None;
    ERROR = false;
    BROWSING = false;
    VIEW = 0;
    EDITOR = 0;
    KEYS = 0;
    SHOWN_LEN = usize::MAX;
    VIEW_PARENT = 0;
    VIEW_MODE = u32::MAX;
    if ui::open_keyboard(OWNER) < 0 {
        ACTIVE = false;
        CALLBACK = None;
        return Err(Error::Busy);
    }
    Ok(())
}
pub unsafe fn title() -> *const u8 {
    TITLE.as_ptr()
}
pub unsafe fn bind_token(token: u32) {
    SESSION_TOKEN = token;
}
pub unsafe fn closed(token: u32) {
    if token != SESSION_TOKEN {
        return;
    }
    VIEW = 0;
    EDITOR = 0;
    KEYS = 0;
    SHOWN_LEN = usize::MAX;
    VIEW_PARENT = 0;
    VIEW_MODE = u32::MAX;
    if ACTIVE && !HANDLED {
        DISMISSED = true;
        FINISH = Some(false);
    } else {
        ACTIVE = false;
        CALLBACK = None;
    }
}
pub unsafe fn retire(owner: u32) {
    if ACTIVE && OWNER == owner {
        if !HANDLED {
            if let Some(callback) = CALLBACK {
                callback(OWNER, USER_DATA, 0, INPUT.cstr().as_ptr());
            }
        }
        HANDLED = true;
        ACTIVE = false;
        CALLBACK = None;
        FINISH = None;
        ui::keyboard_back();
    }
}
pub unsafe fn poll() {
    let Some(accepted) = FINISH.take() else {
        return;
    };
    if !ACTIVE || HANDLED {
        return;
    }
    if accepted && !INPUT.commit_all() {
        ERROR = true;
        ui::keyboard_dirty();
        return;
    }
    if plugins::owner_slot(OWNER).is_none() {
        HANDLED = true;
        ACTIVE = false;
        CALLBACK = None;
        return;
    }
    let result = if let Some(callback) = CALLBACK {
        callback(OWNER, USER_DATA, accepted as u32, INPUT.cstr().as_ptr())
    } else {
        0
    };
    if accepted && result != 0 {
        ERROR = true;
        ui::keyboard_dirty();
        return;
    }
    HANDLED = true;
    if DISMISSED {
        ACTIVE = false;
        CALLBACK = None;
    } else {
        ui::keyboard_back();
    }
}
unsafe fn box_create(parent: u32, x: i32, y: i32, w: i32, h: i32, color: u32, scroll: bool) -> u32 {
    let object = fw::object_create(parent, 0);
    if object == 0 {
        return 0;
    }
    for prop in [0x10, 0x11, 0x12, 0x13, 0x30] {
        fw::local_style(object, prop, 0, 0);
    }
    fw::size(object, w, h);
    fw::align(object, 1, x, y);
    fw::background(object, color, 0);
    fw::local_style(object, 29, 255, 0);
    fw::local_style(object, 12, 14, 0);
    fw::local_style(object, 45, 1, 0);
    if !scroll {
        fw::clear_flag(object, 0x10);
    }
    object
}
unsafe fn label(parent: u32, text: *const u8) -> u32 {
    let label = fw::label_create(parent);
    if label == 0 {
        return 0;
    }
    fw::style_apply(label, fw::FONT_STYLE, 255, 0);
    fw::clear_flag(label, 0x12);
    fw::local_style(label, 88, 0xffffff, 0);
    fw::label_long(label, 4);
    fw::label_text(label, text);
    fw::align(label, 9, 0, 0);
    label
}
unsafe fn key(parent: u32, code: u32, text: &[u8], x: i32, y: i32, w: i32, h: i32) -> u32 {
    let object = box_create(parent, x, y, w, h, 0x262626, false);
    if object == 0 {
        return 0;
    }
    fw::add_flag(object, 2);
    fw::add_event(
        object,
        key_event as *const () as u32,
        7,
        (LAYOUT_EPOCH << 16) | code,
    );
    let l = label(object, text.as_ptr());
    fw::size(l, w - 12, h - 8);
    fw::local_style(l, 94, 2, 0);
    fw::align(l, 9, 0, 0);
    l
}
unsafe fn glyph(parent: u32, code: u32, c: char, x: i32, y: i32, w: i32, h: i32) -> u32 {
    let mut text = [0u8; 5];
    c.encode_utf8(&mut text);
    key(parent, code, &text, x, y, w, h)
}
unsafe fn viewport(parent: u32, x: i32, y: i32, w: i32, h: i32, direction: u32) -> u32 {
    let v = box_create(parent, x, y, w, h, 0, true);
    fw::add_flag(v, 0x12);
    fw::clear_flag(v, 0x8320);
    fw::scroll_dir(v, direction);
    v
}
unsafe fn draw(parent: u32, mode: u32) {
    if VIEW == 0 || VIEW_PARENT != parent {
        VIEW = box_create(parent, 0, 0, fw::SCREEN_WIDTH, fw::CONTENT_HEIGHT, 0, false);
        if VIEW == 0 {
            return;
        }
        VIEW_PARENT = parent;
        EDITOR = fw::textarea_create(VIEW);
        if EDITOR != 0 {
            fw::style_apply(EDITOR, fw::FONT_STYLE, 255, 0);
            fw::size(EDITOR, 320, 108);
            fw::align(EDITOR, 1, 8, 0);
            for prop in [0x10, 0x11, 0x12, 0x13] {
                fw::local_style(EDITOR, prop, 12, 0);
            }
            fw::local_style(EDITOR, 0x30, 0, 0);
            fw::local_style(EDITOR, 12, 18, 0);
            fw::local_style(EDITOR, 45, 1, 0);
            fw::local_style(EDITOR, 88, 0xffffff, 0);
            fw::background(EDITOR, 0x202020, 0);
            fw::local_style(EDITOR, 29, 255, 0);
            // A blinking white left border marks insertion without painting
            // the character as a blue selected block (LV_PART_CURSOR).
            fw::local_style(EDITOR, 29, 0, 0x60000);
            fw::local_style(EDITOR, 0x30, 2, 0x60000);
            fw::local_style(EDITOR, 49, 0xffffff, 0x60000);
            fw::local_style(EDITOR, 50, 255, 0x60000);
            fw::local_style(EDITOR, 52, 4, 0x60000);
            fw::local_style(EDITOR, 12, 0, 0x60000);
            fw::local_style(EDITOR, 56, 0, 0x60000);
            fw::local_style(EDITOR, 60, 0, 0x60000);
            fw::local_style(EDITOR, 88, 0xffffff, 0x60000);
            fw::local_style(EDITOR, 100, 500, 0x60000);
            for prop in [0x10, 0x11, 0x12, 0x13] {
                fw::local_style(EDITOR, prop, 0, 0x60000);
            }
            fw::scroll_dir(EDITOR, 12);
            fw::clear_flag(EDITOR, 0x8320);
        }
        let status = box_create(VIEW, 8, 112, 320, 40, 0, false);
        LABEL = label(status, b"\0".as_ptr());
        fw::size(LABEL, 312, 32);
        fw::align(LABEL, 9, 0, 0);
        SHOWN_LEN = usize::MAX;
        KEYS = 0;
    }
    if KEYS != 0 {
        fw::delete(KEYS);
    }
    KEYS = box_create(VIEW, 0, 156, fw::SCREEN_WIDTH, 268, 0, false);
    LAYOUT_EPOCH = LAYOUT_EPOCH % 65535 + 1;
    VIEW_MODE = mode;
    LETTERS = [0; 26];
    CANDIDATES = [0; 128];
    if KEYS == 0 {
        return;
    }
    if INPUT.numeric() {
        let toolbar = viewport(KEYS, 0, 0, fw::SCREEN_WIDTH, 52, 3);
        let panel = box_create(toolbar, 0, 0, fw::SCREEN_WIDTH, 52, 0, false);
        for (i, (code, text)) in [(LEFT, "←\0"), (RIGHT, "→\0")].iter().enumerate() {
            key(
                panel,
                *code,
                text.as_bytes(),
                8 + i as i32 * 164,
                0,
                156,
                48,
            );
        }
        // Three rows fit vertically; the fourth column is reached horizontally.
        // Keep the usual 1..9 grid and put decimal/zero/sign in the next column.
        let v = viewport(KEYS, 0, 56, fw::SCREEN_WIDTH, 156, 3);
        let panel = box_create(v, 0, 0, 444, 156, 0, false);
        for (r, row) in [b"123.", b"4560", b"789-"].iter().enumerate() {
            for (c, &ch) in row.iter().enumerate() {
                if ch == b'.' && INPUT.mode & DECIMAL == 0 || ch == b'-' && INPUT.mode & SIGNED == 0
                {
                    continue;
                }
                glyph(
                    panel,
                    ch as u32,
                    ch as char,
                    8 + c as i32 * 108,
                    r as i32 * 52,
                    104,
                    48,
                );
            }
        }
    } else {
        let toolbar = viewport(KEYS, 0, 0, fw::SCREEN_WIDTH, 48, 3);
        let actions = [
            (LEFT, "←\0"),
            (RIGHT, "→\0"),
            (CHINESE, "中/英\0"),
            (SYMBOLS, "符号\0"),
            (SHIFT, if BROWSING { "收起\0" } else { "大/小\0" }),
            (NEWLINE, "换行\0"),
            (CLEAR, "清空\0"),
        ];
        let panel = box_create(toolbar, 0, 0, actions.len() as i32 * 88 + 8, 48, 0, false);
        for (i, (code, text)) in actions.iter().enumerate() {
            key(panel, *code, text.as_bytes(), 4 + i as i32 * 88, 0, 84, 48);
        }
        if INPUT.layer == Layer::Pinyin && !BROWSING {
            // The candidate bar replaces the status line, not the editor.
            for i in 0..4 {
                CANDIDATES[i] = key(KEYS, CAND + i as u32, b"\0", 4 + i as i32 * 52, 52, 48, 48);
            }
            key(KEYS, MORE, "更多\0".as_bytes(), 216, 52, 116, 48);
        }
        let top = if INPUT.layer == Layer::Pinyin && !BROWSING {
            104
        } else {
            52
        };
        let v = viewport(
            KEYS,
            0,
            top,
            fw::SCREEN_WIDTH,
            212 - top,
            if BROWSING { 12 } else { 15 },
        );
        if BROWSING {
            let count = INPUT.candidate_count();
            let panel = box_create(
                v,
                0,
                0,
                fw::SCREEN_WIDTH,
                ((count + 4) / 5) as i32 * 56,
                0,
                false,
            );
            for (i, slot) in CANDIDATES.iter_mut().enumerate().take(count) {
                *slot = key(
                    panel,
                    CAND + i as u32,
                    b"\0",
                    4 + (i % 5) as i32 * 66,
                    (i / 5) as i32 * 56,
                    62,
                    52,
                );
            }
        } else {
            let panel = box_create(v, 0, 0, 684, 168, 0, false);
            if INPUT.layer == Layer::Symbols || INPUT.layer == Layer::ChineseSymbols {
                let symbols = if INPUT.layer == Layer::ChineseSymbols {
                    CJK_SYMBOLS
                } else {
                    "1234567890!@#$%^&*()_-+=[]{}\\|;:'\",.<>/?`~"
                };
                fw::size(panel, 684, ((symbols.chars().count() + 9) / 10) as i32 * 56);
                for (i, c) in symbols.chars().enumerate() {
                    let code = if INPUT.layer == Layer::ChineseSymbols {
                        CJK + i as u32
                    } else {
                        c as u32
                    };
                    glyph(
                        panel,
                        code,
                        c,
                        (i % 10) as i32 * 68,
                        (i / 10) as i32 * 56,
                        64,
                        52,
                    );
                }
            } else {
                for (r, row) in [b"qwertyuiop".as_slice(), b"asdfghjkl", b"zxcvbnm"]
                    .iter()
                    .enumerate()
                {
                    for (col, &c) in row.iter().enumerate() {
                        let shown = if INPUT.upper && INPUT.layer == Layer::English {
                            c.to_ascii_uppercase()
                        } else {
                            c
                        };
                        let l = glyph(
                            panel,
                            c as u32,
                            shown as char,
                            col as i32 * 68,
                            r as i32 * 56,
                            64,
                            52,
                        );
                        LETTERS[(c - b'a') as usize] = l;
                    }
                }
            }
        }
    }
    let actions: [(u32, &[u8]); 4] = [
        (
            if INPUT.numeric() { CLEAR } else { b' ' as u32 },
            if INPUT.numeric() {
                "清空\0".as_bytes()
            } else {
                "空格\0".as_bytes()
            },
        ),
        (BACK, "退格\0".as_bytes()),
        (CANCEL, "取消\0".as_bytes()),
        (DONE, "完成\0".as_bytes()),
    ];
    for (i, (code, text)) in actions.iter().enumerate() {
        key(KEYS, *code, text, 4 + i as i32 * 84, 220, 76, 48);
    }
}
pub unsafe fn render(parent: u32) {
    if !ACTIVE {
        return;
    }
    let mode = (INPUT.layer as u32)
        | (INPUT.numeric() as u32) << 8
        | (BROWSING as u32) << 9
        | if BROWSING {
            (INPUT.candidate_count() as u32) << 16
        } else {
            0
        };
    if VIEW == 0 || VIEW_PARENT != parent || VIEW_MODE != mode {
        draw(parent, mode);
    }
    let text = INPUT.bytes();
    if EDITOR != 0 && (SHOWN_LEN != text.len() || &SHOWN[..text.len()] != text) {
        fw::textarea_text(EDITOR, INPUT.cstr().as_ptr());
        fw::textarea_cursor(EDITOR, INPUT.cursor_chars() as i32);
        SHOWN[..text.len()].copy_from_slice(text);
        SHOWN_LEN = text.len();
    }
    DISPLAY.fill(0);
    let composition = INPUT.composing();
    DISPLAY[..composition.len()].copy_from_slice(composition);
    if LABEL != 0 {
        fw::label_text(
            LABEL,
            if ERROR {
                "长度已满或输入未被接受\0".as_ptr()
            } else if composition.is_empty() {
                b"\0".as_ptr()
            } else {
                DISPLAY.as_ptr()
            },
        );
    }
    for (i, &l) in LETTERS.iter().enumerate() {
        if l != 0 {
            let c = if INPUT.upper && INPUT.layer == Layer::English {
                b'A' + i as u8
            } else {
                b'a' + i as u8
            };
            fw::label_text(l, [c, 0].as_ptr());
            fw::align(l, 9, 0, 0);
        }
    }
    for (i, &l) in CANDIDATES.iter().enumerate() {
        if l != 0 {
            let mut b = [0; 5];
            if let Some(c) = INPUT.candidate(i) {
                c.encode_utf8(&mut b);
            }
            fw::label_text(l, b.as_ptr());
        }
    }
}
unsafe extern "C" fn key_event(event: u32) -> u32 {
    if !ACTIVE || HANDLED || !ui::keyboard_front() || fw::event_code(event) != 7 {
        return 0;
    }
    let tag = fw::event_data(event);
    if tag >> 16 != LAYOUT_EPOCH {
        return 0;
    }
    let code = tag & 65535;
    if EDITOR != 0 {
        INPUT.set_cursor_chars(fw::textarea_position(EDITOR) as usize);
    }
    ERROR = false;
    match code {
        BACK => INPUT.backspace(),
        CLEAR => INPUT.clear(),
        LEFT | RIGHT => {
            if INPUT.commit_all() {
                INPUT.move_cursor(if code == LEFT { -1 } else { 1 });
                if EDITOR != 0 {
                    fw::textarea_cursor(EDITOR, INPUT.cursor_chars() as i32);
                }
            } else {
                ERROR = true;
            }
        }
        NEWLINE => {
            if !INPUT.insert('\n') {
                ERROR = true;
            }
        }
        DONE => FINISH = Some(true),
        CANCEL => FINISH = Some(false),
        SHIFT => {
            if BROWSING {
                BROWSING = false;
            } else {
                INPUT.upper = !INPUT.upper;
            }
        }
        MORE => BROWSING = !BROWSING,
        CHINESE => {
            BROWSING = false;
            INPUT.set_layer(
                if INPUT.layer == Layer::Pinyin || INPUT.layer == Layer::ChineseSymbols {
                    Layer::English
                } else {
                    Layer::Pinyin
                },
            );
        }
        SYMBOLS => {
            BROWSING = false;
            let layer = match INPUT.layer {
                Layer::Pinyin => Layer::ChineseSymbols,
                Layer::ChineseSymbols => Layer::Pinyin,
                Layer::Symbols => Layer::English,
                _ => Layer::Symbols,
            };
            INPUT.set_layer(layer);
        }
        c if (CAND..CAND + 128).contains(&c) => {
            let index = (c - CAND) as usize;
            if index < INPUT.candidate_count() && !INPUT.choose(index) {
                ERROR = true;
            }
            BROWSING = false;
        }
        c if (CJK..CJK + 128).contains(&c) => {
            if let Some(c) = CJK_SYMBOLS.chars().nth((c - CJK) as usize) {
                if !INPUT.insert(c) {
                    ERROR = true;
                }
            }
        }
        c if (32..=126).contains(&c) => {
            if !INPUT.insert(c as u8 as char) {
                ERROR = true;
            }
        }
        _ => {}
    }
    ui::keyboard_dirty();
    0
}
