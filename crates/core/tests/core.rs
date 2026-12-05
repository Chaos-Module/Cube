use cube_core::{crc32, manifest::Manifest, valid_id, Error, Target};
const TARGET: Target<'static> = Target {
    id: "band10pro-3.101.043",
    ap_sha256: [
        0x51, 0x93, 0x07, 0x67, 0x56, 0x65, 0xe4, 0x86, 0x6d, 0x72, 0x2a, 0x81, 0x19, 0xa9, 0x85,
        0x89, 0xc3, 0x97, 0xb6, 0x14, 0xac, 0x32, 0x94, 0xcb, 0x87, 0xbf, 0xc8, 0x6d, 0xe4, 0x57,
        0x56, 0xec,
    ],
};
fn meta() -> [u8; 256] {
    let mut b = [0; 256];
    b[..4].copy_from_slice(b"CBM1");
    b[4] = 1;
    b[6] = 1;
    b[8] = 1;
    b[12] = 1;
    b[16..48].copy_from_slice(&TARGET.ap_sha256);
    b[48..52].copy_from_slice(b"demo");
    b[80..84].copy_from_slice(b"Demo");
    b[144..149].copy_from_slice(b"1.0.0");
    b[160..160 + TARGET.id.len()].copy_from_slice(TARGET.id.as_bytes());
    b
}
#[test]
fn metadata_binds_firmware_and_abi() {
    let b = meta();
    assert_eq!(Manifest::parse(&b, &TARGET).unwrap().version_code, 1);
    let mut wrong = b;
    wrong[16] ^= 1;
    assert_eq!(Manifest::parse(&wrong, &TARGET), Err(Error::Target));
    let mut wrong = b;
    wrong[6] = 2;
    assert_eq!(Manifest::parse(&wrong, &TARGET), Err(Error::Abi));
    let mut wrong = b;
    wrong[12] = 0;
    assert_eq!(Manifest::parse(&wrong, &TARGET), Err(Error::Manifest));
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

#[test]
fn exact_target_context_cannot_be_substituted() {
    let mut bytes = meta();
    let other = Target {
        id: "fixture-other-firmware",
        ap_sha256: [7; 32],
    };
    assert_eq!(Manifest::parse(&bytes, &other), Err(Error::Target));
    bytes[16..48].copy_from_slice(&other.ap_sha256);
    assert_eq!(Manifest::parse(&bytes, &other), Err(Error::Target));
    bytes[160..192].fill(0);
    bytes[160..160 + other.id.len()].copy_from_slice(other.id.as_bytes());
    assert!(Manifest::parse(&bytes, &other).is_ok());
    assert_eq!(Manifest::parse(&bytes, &TARGET), Err(Error::Target));
}
