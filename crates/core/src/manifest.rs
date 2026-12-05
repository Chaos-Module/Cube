use crate::{cstr, u16le, u32le, valid_id, Error, Target};
pub const MANIFEST_SIZE: usize = 256;
pub const RESOURCE_MANIFEST_SIZE: usize = 288;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Manifest {
    pub id: [u8; 32],
    pub name: [u8; 64],
    pub version: [u8; 16],
    pub version_code: u32,
    pub module_sha256: [u8; 32],
    pub icon_sha256: [u8; 32],
    pub resources_sha256: [u8; 32],
}
impl Manifest {
    pub const EMPTY: Self = Self {
        id: [0; 32],
        name: [0; 64],
        version: [0; 16],
        version_code: 0,
        module_sha256: [0; 32],
        icon_sha256: [0; 32],
        resources_sha256: [0; 32],
    };
    pub fn parse(bytes: &[u8], target: &Target<'_>) -> Result<Self, Error> {
        if ![MANIFEST_SIZE, RESOURCE_MANIFEST_SIZE].contains(&bytes.len())
            || &bytes[..4] != b"CBM1"
            || u16le(bytes, 4) != 1
        {
            return Err(Error::Manifest);
        }
        if u16le(bytes, 6) != 1 {
            return Err(Error::Abi);
        }
        if bytes[16..48] != target.ap_sha256 || cstr(&bytes[160..192]) != target.id.as_bytes() {
            return Err(Error::Target);
        }
        if u32le(bytes, 12) != 1 || u32le(bytes, 8) == 0 {
            return Err(Error::Manifest);
        }
        let id = cstr(&bytes[48..80]);
        let name = cstr(&bytes[80..144]);
        let version = cstr(&bytes[144..160]);
        if !valid_id(id)
            || name.is_empty()
            || name.len() >= 64
            || version.is_empty()
            || version.len() >= 16
            || core::str::from_utf8(name).is_err()
            || !name.iter().all(|b| *b >= 0x20)
            || !version.is_ascii()
        {
            return Err(Error::Manifest);
        }
        let mut result = Self::EMPTY;
        result.id.copy_from_slice(&bytes[48..80]);
        result.name.copy_from_slice(&bytes[80..144]);
        result.version.copy_from_slice(&bytes[144..160]);
        result.version_code = u32le(bytes, 8);
        result.module_sha256.copy_from_slice(&bytes[192..224]);
        result.icon_sha256.copy_from_slice(&bytes[224..256]);
        if bytes.len() == RESOURCE_MANIFEST_SIZE {
            result.resources_sha256.copy_from_slice(&bytes[256..288]);
        }
        Ok(result)
    }
}
