// SPDX-License-Identifier: AGPL-3.0-only
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(u8)]
pub enum Mode {
    Honeycomb = 0,
    Rw = 1,
    #[default]
    Original = 2,
}

impl Mode {
    pub fn decode(value: u8) -> Option<Self> {
        match value {
            0 => Some(Self::Honeycomb),
            1 => Some(Self::Rw),
            2 => Some(Self::Original),
            _ => None,
        }
    }

    pub fn action(value: u32) -> Option<Self> {
        match value {
            1 => Some(Self::Honeycomb),
            2 => Some(Self::Rw),
            3 => Some(Self::Original),
            _ => None,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Choice {
    pub mode: Mode,
    // The user's native layout before this package temporarily selects grid 0.
    pub native: Option<u8>,
}

impl Choice {
    pub fn encode(self) -> [u8; 8] {
        let mode = self.mode as u8;
        let native = self.native.unwrap_or(255);
        [
            b'L',
            b'L',
            b'S',
            b'1',
            mode,
            native,
            mode ^ native ^ 0xa7,
            0,
        ]
    }

    pub fn decode(bytes: &[u8]) -> Option<Self> {
        if bytes.len() != 8 || &bytes[..4] != b"LLS1" || bytes[7] != 0 {
            return None;
        }
        let mode = Mode::decode(bytes[4])?;
        let native = match bytes[5] {
            0..=2 => Some(bytes[5]),
            255 => None,
            _ => return None,
        };
        if bytes[6] != bytes[4] ^ bytes[5] ^ 0xa7 {
            return None;
        }
        Some(Self { mode, native })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_choices_roundtrip_and_default_to_original() {
        assert_eq!(
            Choice::default(),
            Choice {
                mode: Mode::Original,
                native: None
            }
        );
        for mode in [Mode::Honeycomb, Mode::Rw, Mode::Original] {
            for native in [None, Some(0), Some(1), Some(2)] {
                let choice = Choice { mode, native };
                assert_eq!(Choice::decode(&choice.encode()), Some(choice));
            }
        }
    }

    #[test]
    fn truncated_extended_and_corrupt_settings_are_rejected() {
        let bytes = Choice {
            mode: Mode::Rw,
            native: Some(2),
        }
        .encode();
        for length in 0..8 {
            assert_eq!(Choice::decode(&bytes[..length]), None);
        }
        let mut long = bytes.to_vec();
        long.push(0);
        assert_eq!(Choice::decode(&long), None);
        for index in 0..8 {
            let mut bad = bytes;
            bad[index] ^= 0x40;
            assert_eq!(Choice::decode(&bad), None);
        }
    }

    #[test]
    fn radio_actions_have_exactly_three_choices() {
        assert_eq!(Mode::action(1), Some(Mode::Honeycomb));
        assert_eq!(Mode::action(2), Some(Mode::Rw));
        assert_eq!(Mode::action(3), Some(Mode::Original));
        for value in [0, 4, 255, 65535, u32::MAX] {
            assert_eq!(Mode::action(value), None);
        }
    }
}
