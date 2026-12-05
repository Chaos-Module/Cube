use crate::{archive::Entry, checked_range, u16le, u32le, Error, ReadAt};

/// Conservative peak budget after ELF verification: resident ALLOC sections
/// (including NOBITS/BSS), alignment, file-backed loader scratch, and 64 KiB
/// for loader bookkeeping/host storage. Bundled disk resources are excluded.
pub fn load_budget<R: ReadAt>(r: &mut R) -> Result<u32, Error> {
    let mut header = [0; 52];
    r.read_at(0, &mut header)?;
    let table = u32le(&header, 32);
    let count = u16le(&header, 48) as u32;
    if count == 0 || count > 256 || u16le(&header, 46) != 40 {
        return Err(Error::Elf);
    }
    checked_range(table, count * 40, r.len())?;
    let mut budget = r.len().checked_add(64 * 1024).ok_or(Error::Memory)?;
    for i in 0..count {
        let mut section = [0; 40];
        r.read_at(table + i * 40, &mut section)?;
        if u32le(&section, 8) & 2 == 0 || u32le(&section, 20) == 0 {
            continue;
        }
        let alignment = u32le(&section, 32).max(1);
        if !alignment.is_power_of_two() {
            return Err(Error::Elf);
        }
        budget = budget
            .checked_add(u32le(&section, 20))
            .and_then(|n| n.checked_add(alignment.max(16)))
            .ok_or(Error::Memory)?;
    }
    Ok(budget)
}

pub fn verify<R: ReadAt>(r: &mut R, entry: Entry) -> Result<(), Error> {
    fn get<R: ReadAt>(r: &mut R, e: Entry, off: u32, out: &mut [u8]) -> Result<(), Error> {
        checked_range(off, out.len() as u32, e.size)?;
        r.read_at(e.offset + off, out)
    }
    let mut header = [0u8; 52];
    get(r, entry, 0, &mut header)?;
    if &header[..7] != b"\x7fELF\x01\x01\x01"
        || u16le(&header, 16) != 1
        || u16le(&header, 18) != 40
        || u32le(&header, 36) & 0x400 != 0
        || u32le(&header, 36) & 0xff000000 != 0x05000000
        || u16le(&header, 40) != 52
        || u16le(&header, 46) != 40
    {
        return Err(Error::Elf);
    }
    let table = u32le(&header, 32);
    let count = u16le(&header, 48) as u32;
    if count == 0 || count > 256 {
        return Err(Error::Elf);
    }
    checked_range(table, count * 40, entry.size)?;
    let mut init = false;
    let mut code = false;
    let mut symbols = false;
    fn get_section<R: ReadAt>(
        r: &mut R,
        e: Entry,
        table: u32,
        index: u32,
    ) -> Result<[u8; 40], Error> {
        let mut data = [0; 40];
        get(r, e, table + index * 40, &mut data)?;
        Ok(data)
    }
    for i in 0..count {
        let mut section = [0u8; 40];
        get(r, entry, table + i * 40, &mut section)?;
        let kind = u32le(&section, 4);
        let flags = u32le(&section, 8);
        let off = u32le(&section, 16);
        let size = u32le(&section, 20);
        if kind != 8 {
            checked_range(off, size, entry.size)?;
        }
        if flags & 6 == 6 && size > 0 {
            code = true;
        }
        if kind == 14 && size >= 4 && size % 4 == 0 {
            init = true;
        }
        if kind == 2 {
            if u32le(&section, 36) != 16 || size % 16 != 0 || u32le(&section, 24) >= count {
                return Err(Error::Elf);
            }
            let strings = get_section(r, entry, table, u32le(&section, 24))?;
            if u32le(&strings, 4) != 3 {
                return Err(Error::Elf);
            }
            symbols = true;
            for n in 1..size / 16 {
                let mut sym = [0u8; 16];
                get(r, entry, off + n * 16, &mut sym)?;
                let index = u16le(&sym, 14) as u32;
                if index == 0 {
                    return Err(Error::UndefinedSymbol);
                }
                if (index < 0xff00 && index >= count) || u32le(&sym, 0) >= u32le(&strings, 20) {
                    return Err(Error::Elf);
                }
            }
        }
        if kind == 4 {
            return Err(Error::Relocation);
        }
        if kind == 9 {
            let link = u32le(&section, 24);
            let target = u32le(&section, 28);
            if size % 8 != 0 || u32le(&section, 36) != 8 || link >= count || target >= count {
                return Err(Error::Relocation);
            }
            let symbol_table = get_section(r, entry, table, link)?;
            let destination = get_section(r, entry, table, target)?;
            if u32le(&symbol_table, 4) != 2
                || u32le(&symbol_table, 36) != 16
                || u32le(&destination, 8) & 2 == 0
            {
                return Err(Error::Relocation);
            }
            for n in 0..size / 8 {
                let mut relocation = [0u8; 8];
                get(r, entry, off + n * 8, &mut relocation)?;
                let info = u32le(&relocation, 4);
                let kind = info & 255;
                if ![0, 2, 10, 30, 38, 42, 47, 48].contains(&kind)
                    || (info >> 8) >= u32le(&symbol_table, 20) / 16
                {
                    return Err(Error::Relocation);
                }
                if kind != 0 {
                    checked_range(u32le(&relocation, 0), 4, u32le(&destination, 20))
                        .map_err(|_| Error::Relocation)?;
                }
            }
        }
    }
    if !init || !code || !symbols {
        return Err(Error::Elf);
    }
    Ok(())
}
