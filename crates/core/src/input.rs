//! Reusable UTF-8 input model. Chinese tables and algorithm provenance are in
//! THIRD_PARTY_NOTICES.md; this model has no UI or firmware dependencies.
use crate::{pinyin_data as data, Error};
pub const MAX_CAPACITY: usize = 4096;
pub const STANDARD: u32 = 0;
pub const NUMBER: u32 = 1;
pub const DECIMAL: u32 = 0x100;
pub const SIGNED: u32 = 0x200;
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Layer {
    English,
    Pinyin,
    Symbols,
    ChineseSymbols,
}
#[derive(Clone, Copy)]
pub struct Input {
    text: [u8; MAX_CAPACITY],
    cursor: usize,
    len: usize,
    limit: usize,
    pinyin: [u8; 32],
    plen: usize,
    pub layer: Layer,
    pub upper: bool,
    pub mode: u32,
}
impl Input {
    pub const EMPTY: Self = Self {
        text: [0; MAX_CAPACITY],
        cursor: 0,
        len: 0,
        limit: MAX_CAPACITY - 1,
        pinyin: [0; 32],
        plen: 0,
        layer: Layer::English,
        upper: false,
        mode: STANDARD,
    };
    pub fn new(initial: &[u8], mode: u32, capacity: usize) -> Result<Self, Error> {
        let mut s = Self::EMPTY;
        s.reset(initial, mode, capacity)?;
        Ok(s)
    }
    /// Reset caller-owned storage in place: device UI tasks must not put
    /// several 4 KiB Input temporaries on their small firmware stack.
    pub fn reset(&mut self, initial: &[u8], mode: u32, capacity: usize) -> Result<(), Error> {
        if !(1..=MAX_CAPACITY).contains(&capacity) || initial.len() >= capacity {
            return Err(Error::Bounds);
        }
        if mode & !(1 | DECIMAL | SIGNED) != 0
            || (mode & 1 == 0 && mode != 0)
            || core::str::from_utf8(initial).is_err()
            || initial.contains(&0)
        {
            return Err(Error::Manifest);
        }
        if mode & 1 == NUMBER {
            let mut dot = false;
            for (i, &c) in initial.iter().enumerate() {
                if c == b'.' && mode & DECIMAL != 0 && !dot {
                    dot = true;
                } else if c == b'-' && i == 0 && mode & SIGNED != 0 {
                } else if !c.is_ascii_digit() {
                    return Err(Error::Manifest);
                }
            }
        }
        self.text.fill(0);
        self.pinyin.fill(0);
        self.len = initial.len();
        self.cursor = self.len;
        self.limit = capacity - 1;
        self.plen = 0;
        self.layer = Layer::English;
        self.upper = false;
        self.mode = mode;
        self.text[..initial.len()].copy_from_slice(initial);
        Ok(())
    }
    pub fn bytes(&self) -> &[u8] {
        &self.text[..self.len]
    }
    pub fn cstr(&self) -> &[u8] {
        &self.text[..self.len + 1]
    }
    pub fn composing(&self) -> &[u8] {
        &self.pinyin[..self.plen]
    }
    pub fn numeric(&self) -> bool {
        self.mode & 1 == NUMBER
    }
    pub fn cursor_chars(&self) -> usize {
        core::str::from_utf8(&self.text[..self.cursor])
            .unwrap_or("")
            .chars()
            .count()
    }
    pub fn set_cursor_chars(&mut self, position: usize) {
        self.cursor = core::str::from_utf8(self.bytes())
            .unwrap_or("")
            .char_indices()
            .nth(position)
            .map(|(offset, _)| offset)
            .unwrap_or(self.len);
    }
    pub fn move_cursor(&mut self, delta: isize) {
        self.set_cursor_chars(self.cursor_chars().saturating_add_signed(delta));
    }
    fn append(&mut self, bytes: &[u8]) -> bool {
        if self.len + bytes.len() > self.limit {
            return false;
        }
        self.text
            .copy_within(self.cursor..self.len + 1, self.cursor + bytes.len());
        self.text[self.cursor..self.cursor + bytes.len()].copy_from_slice(bytes);
        self.len += bytes.len();
        self.cursor += bytes.len();
        true
    }
    pub fn insert(&mut self, c: char) -> bool {
        if self.numeric() {
            if self.text[0] == b'-' && self.cursor == 0 && c != '-' {
                self.cursor = 1;
            }
            if c.is_ascii_digit() {
                return self.append(&[c as u8]);
            }
            if c == '.' && self.mode & DECIMAL != 0 && !self.bytes().contains(&b'.') {
                return if self.cursor == 0 || (self.cursor == 1 && self.text[0] == b'-') {
                    self.append(b"0.")
                } else {
                    self.append(b".")
                };
            }
            if c == '-' && self.mode & SIGNED != 0 {
                if self.text[0] == b'-' {
                    self.text.copy_within(1..self.len + 1, 0);
                    self.len -= 1;
                    self.cursor = self.cursor.saturating_sub(1);
                    return true;
                }
                if self.len == self.limit {
                    return false;
                }
                self.text.copy_within(0..self.len + 1, 1);
                self.text[0] = b'-';
                self.len += 1;
                self.cursor += 1;
                return true;
            }
            return false;
        }
        if self.layer == Layer::Pinyin && (c.is_ascii_alphabetic() || c == '\'') {
            if self.plen == 32
                || (c == '\'' && (self.plen == 0 || self.pinyin[self.plen - 1] == b'\''))
            {
                return false;
            }
            self.pinyin[self.plen] = c.to_ascii_lowercase() as u8;
            self.plen += 1;
            return true;
        }
        if c == ' ' && self.plen != 0 {
            return if self.candidate_count() != 0 {
                self.choose(0)
            } else {
                self.commit_raw()
            };
        }
        if !self.commit_all() {
            return false;
        }
        let c = if self.upper && c.is_ascii_lowercase() {
            c.to_ascii_uppercase()
        } else {
            c
        };
        let mut buf = [0; 4];
        self.append(c.encode_utf8(&mut buf).as_bytes())
    }
    pub fn backspace(&mut self) {
        if self.plen != 0 {
            self.plen -= 1;
            return;
        }
        if self.cursor == 0 {
            return;
        }
        let end = self.cursor;
        self.cursor -= 1;
        while self.cursor > 0 && self.text[self.cursor] & 0xc0 == 0x80 {
            self.cursor -= 1;
        }
        self.text.copy_within(end..self.len + 1, self.cursor);
        self.len -= end - self.cursor;
    }
    pub fn clear(&mut self) {
        self.len = 0;
        self.cursor = 0;
        self.text[0] = 0;
        self.plen = 0;
    }
    fn candidates(&self) -> (&'static str, usize) {
        if self.plen == 0 {
            return (data::COMMON, 0);
        }
        let input = &self.pinyin[..self.plen];
        let mut exact = None;
        let mut complete = None;
        let mut longest = 0;
        let blob = data::PREFIXES.as_bytes();
        for i in 0..data::COUNT {
            let key = &blob[data::PREFIX_OFF[i] as usize..data::PREFIX_OFF[i + 1] as usize];
            if !input.starts_with(key) {
                continue;
            }
            if key.len() == input.len() {
                exact = Some((i, key.len()));
            }
            if data::COMPLETE[i] != 0 && key.len() > longest {
                longest = key.len();
                complete = Some((i, key.len()));
            }
        }
        if let Some((i, n)) = complete.or(exact) {
            (
                &data::CANDIDATES
                    [data::CANDIDATE_OFF[i] as usize..data::CANDIDATE_OFF[i + 1] as usize],
                n,
            )
        } else {
            ("", 0)
        }
    }
    pub fn candidate(&self, index: usize) -> Option<char> {
        self.candidates().0.chars().nth(index)
    }
    pub fn candidate_count(&self) -> usize {
        self.candidates().0.chars().count().min(128)
    }
    pub fn choose(&mut self, index: usize) -> bool {
        let (candidates, n) = self.candidates();
        let Some(c) = candidates.chars().nth(index) else {
            return false;
        };
        let mut buf = [0; 4];
        if !self.append(c.encode_utf8(&mut buf).as_bytes()) {
            return false;
        }
        if n > 0 {
            self.pinyin.copy_within(n..self.plen, 0);
            self.plen -= n;
            if self.plen > 0 && self.pinyin[0] == b'\'' {
                self.pinyin.copy_within(1..self.plen, 0);
                self.plen -= 1;
            }
        }
        true
    }
    fn commit_raw(&mut self) -> bool {
        let mut raw = [0; 32];
        let n = self.plen;
        raw[..n].copy_from_slice(&self.pinyin[..n]);
        if !self.append(&raw[..n]) {
            return false;
        }
        self.plen = 0;
        true
    }
    pub fn commit_all(&mut self) -> bool {
        while self.plen > 0 {
            if self.candidate_count() == 0 {
                return self.commit_raw();
            }
            let before = self.plen;
            if !self.choose(0) || self.plen == before {
                return false;
            }
        }
        true
    }
    pub fn set_layer(&mut self, layer: Layer) {
        if !self.numeric() && self.commit_all() {
            self.layer = layer;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn english_symbols_utf8_editing() {
        let mut s = Input::new("你😀".as_bytes(), STANDARD, 256).unwrap();
        s.backspace();
        assert_eq!(s.bytes(), "你".as_bytes());
        s.backspace();
        s.upper = true;
        s.insert('a');
        s.insert('!');
        s.insert('。');
        assert_eq!(s.bytes(), "A!。".as_bytes());
    }
    #[test]
    fn pinyin_candidates_and_continuous_syllables() {
        let mut s = Input::new(b"", STANDARD, 256).unwrap();
        s.set_layer(Layer::Pinyin);
        for c in "nihao".chars() {
            assert!(s.insert(c));
        }
        let ni = (0..s.candidate_count())
            .find(|&i| s.candidate(i) == Some('你'))
            .unwrap();
        assert!(s.choose(ni));
        let hao = (0..s.candidate_count())
            .find(|&i| s.candidate(i) == Some('好'))
            .unwrap();
        assert!(s.choose(hao));
        assert_eq!(s.bytes(), "你好".as_bytes());
        assert!(s.composing().is_empty());
        s.set_layer(Layer::Symbols);
        s.insert('@');
        assert_eq!(s.bytes(), "你好@".as_bytes());
    }
    #[test]
    fn boundaries_never_split_utf8_or_lose_composition() {
        let mut s = Input::new(b"", STANDARD, 4).unwrap();
        assert!(s.insert('你'));
        assert!(!s.insert('好'));
        assert_eq!(s.cstr(), "你\0".as_bytes());
        s.set_layer(Layer::Pinyin);
        s.insert('n');
        s.insert('i');
        assert!(!s.commit_all());
        assert_eq!(s.composing(), b"ni");
        s.backspace();
        assert_eq!(s.composing(), b"n");
    }
    #[test]
    fn cursor_inserts_and_deletes_inside_multibyte_text() {
        let mut s = Input::new("甲😀乙".as_bytes(), STANDARD, 4096).unwrap();
        s.set_cursor_chars(1);
        s.insert('中');
        assert_eq!(s.bytes(), "甲中😀乙".as_bytes());
        s.move_cursor(1);
        s.backspace();
        assert_eq!(s.bytes(), "甲中乙".as_bytes());
        s.set_layer(Layer::Pinyin);
        s.insert('n');
        s.insert('i');
        assert!(s.choose(
            (0..s.candidate_count())
                .find(|&i| s.candidate(i) == Some('你'))
                .unwrap()
        ));
        assert_eq!(s.bytes(), "甲中你乙".as_bytes());
        s.set_cursor_chars(0);
        s.backspace();
        assert_eq!(s.cursor_chars(), 0);
        s.clear();
        s.set_layer(Layer::English);
        for _ in 0..1024 {
            assert!(s.insert('a'));
        }
        s.set_cursor_chars(512);
        assert!(s.insert('\n'));
        assert_eq!(s.bytes()[512], b'\n');
        let mut short = Input::new(b"abcd", STANDARD, 5).unwrap();
        short.set_cursor_chars(2);
        assert!(!short.insert('!'));
        assert_eq!(short.bytes(), b"abcd");
        assert_eq!(short.cursor_chars(), 2);
    }
    #[test]
    fn numeric_middle_edits_preserve_sign_and_decimal() {
        let mut s = Input::new(b"-12.5", NUMBER | SIGNED | DECIMAL, 16).unwrap();
        s.set_cursor_chars(2);
        s.insert('9');
        assert_eq!(s.bytes(), b"-192.5");
        s.set_cursor_chars(0);
        s.insert('4');
        assert_eq!(s.bytes(), b"-4192.5");
        s.insert('-');
        assert_eq!(s.bytes(), b"4192.5");
        assert!(!s.insert('.'));
    }
    #[test]
    fn numeric_modes_and_validation() {
        let mut s = Input::new(b"", NUMBER | SIGNED | DECIMAL, 32).unwrap();
        for c in "12.34".chars() {
            assert!(s.insert(c));
        }
        assert!(!s.insert('.'));
        assert!(!s.insert('a'));
        assert!(s.insert('-'));
        assert_eq!(s.bytes(), b"-12.34");
        s.insert('-');
        assert_eq!(s.bytes(), b"12.34");
        let mut digits = Input::new(b"0", NUMBER, 4).unwrap();
        assert!(!digits.insert('-'));
        assert!(!digits.insert('.'));
        assert!(Input::new(b"-1", NUMBER, 32).is_err());
        assert!(Input::new(&[0xff], STANDARD, 256).is_err());
    }
}
