#![cfg(all(target_os = "linux", target_arch = "x86_64"))]

use productbrain_engine_guard::{accept_linux_x64_handshake, verify_linux_x64};
use std::{env, fs, path::PathBuf, process::Command};

// Run this only against the locally prepared, disposable PyInstaller test
// executable and its separately captured digest. The shipped launcher must
// use a trusted embedded manifest and a private verified execution path.
#[test]
#[ignore = "requires the prepared Linux x86_64 disposable test executable"]
fn verifies_prepared_bundle_and_accepts_its_version_handshake() {
    let path = PathBuf::from(env::var_os("PB_TEST_ENGINE").expect("PB_TEST_ENGINE"));
    let expected_hex = env::var("PB_TEST_ENGINE_SHA256").expect("independently recorded digest");
    assert_eq!(expected_hex.len(), 64);
    let mut digest = [0u8; 32];
    for (i, part) in digest.iter_mut().enumerate() {
        *part = u8::from_str_radix(&expected_hex[i * 2..i * 2 + 2], 16).unwrap();
    }
    let bytes = fs::read(&path).unwrap();
    let verified = verify_linux_x64(bytes, &digest).expect("known disposable artifact");
    assert_eq!(fs::read(&path).unwrap(), verified.bytes());
    let token = "49273d36e44095387014270f144b3fb9";
    let packet = Command::new(&path)
        .args(["--handshake", token])
        .env_clear()
        .current_dir(path.parent().unwrap())
        .output()
        .unwrap();
    assert!(packet.status.success());
    assert!(packet.stderr.is_empty());
    assert!(accept_linux_x64_handshake(&packet.stdout, token, "0.0.3-dev").is_ok());
}
