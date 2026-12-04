use cube_core::{crc32, manifest::Manifest, valid_id, Error, AP_SHA256, TARGET};
fn meta() -> [u8; 256] {
    let mut b = [0; 256];
    b[..4].copy_from_slice(b"CBM1");
    b[4] = 1;
    b[6] = 1;
    b[8] = 1;
    b[12] = 1;
    b[16..48].copy_from_slice(&AP_SHA256);
    b[48..52].copy_from_slice(b"demo");
    b[80..84].copy_from_slice(b"Demo");
    b[144..149].copy_from_slice(b"1.0.0");
    b[160..160 + TARGET.len()].copy_from_slice(TARGET.as_bytes());
    b
}
#[test]
fn metadata_binds_firmware_and_abi() {
    let b = meta();
    assert_eq!(Manifest::parse(&b).unwrap().version_code, 1);
    let mut wrong = b;
    wrong[16] ^= 1;
    assert_eq!(Manifest::parse(&wrong), Err(Error::Target));
    let mut wrong = b;
    wrong[6] = 2;
    assert_eq!(Manifest::parse(&wrong), Err(Error::Abi));
    let mut wrong = b;
    wrong[12] = 0;
    assert_eq!(Manifest::parse(&wrong), Err(Error::Manifest));
}
#[test]
fn metadata_prevents_directory_escape() {
    for id in [
        b"../demo".as_slice(),
        b"a/b",
        b"a.b",
        b"Demo",
        b"a\\b",
        b"",
        b"modules",
        b"plugin",
        b"archive",
    ] {
        assert!(!valid_id(id));
    }
    assert!(valid_id(b"display-brightness"));
}
#[test]
fn crc_matches_standard_and_incremental_vectors() {
    assert_eq!(!crc32(!0, b"123456789"), 0xcbf43926);
    assert_eq!(crc32(crc32(!0, b"1234"), b"56789"), crc32(!0, b"123456789"));
}
