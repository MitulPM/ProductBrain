//! Validation for the packaged Linux x86-64 engine, before desktop integration.
//! This crate does not resolve a user path or spawn a process.
use serde::Deserialize;
use sha2::{Digest, Sha256};

pub const MAX_ENGINE_BYTES: usize = 32 * 1024 * 1024;
pub const MAX_HANDSHAKE_BYTES: usize = 4096;
pub const PROTOCOL_VERSION: u32 = 1;

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Size,
    WrongExecutable,
    UnexpectedDigest,
    InvalidHandshake,
}

/// Exact bytes that passed validation. Use this buffer, not a second read
/// of the source path, when staging a private executable copy.
#[derive(Debug)]
pub struct VerifiedEngine(Vec<u8>);

impl VerifiedEngine {
    pub fn bytes(&self) -> &[u8] {
        &self.0
    }
}

/// The digest must come from a trusted packaging input or compiled manifest,
/// never from alongside an arbitrary executable at runtime.
pub fn verify_linux_x64(bytes: Vec<u8>, expected: &[u8; 32]) -> Result<VerifiedEngine, Error> {
    if bytes.len() < 64 || bytes.len() > MAX_ENGINE_BYTES {
        return Err(Error::Size);
    }
    // ELF64, little endian, current ELF revision, executable or PIE, x86-64.
    if &bytes[..4] != b"\x7fELF"
        || bytes[4..7] != [2, 1, 1]
        || !matches!(u16::from_le_bytes([bytes[16], bytes[17]]), 2 | 3)
        || u16::from_le_bytes([bytes[18], bytes[19]]) != 62
    {
        return Err(Error::WrongExecutable);
    }
    if &<[u8; 32]>::from(Sha256::digest(&bytes)) != expected {
        return Err(Error::UnexpectedDigest);
    }
    Ok(VerifiedEngine(bytes))
}

#[derive(Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Handshake {
    pub engine: String,
    pub engine_version: String,
    pub protocol_version: u32,
    pub target_arch: String,
    pub target_os: String,
    pub challenge: String,
}

pub fn accept_linux_x64_handshake(
    stdout: &[u8],
    expected_challenge: &str,
    expected_version: &str,
) -> Result<Handshake, Error> {
    if stdout.is_empty() || stdout.len() > MAX_HANDSHAKE_BYTES {
        return Err(Error::Size);
    }
    if expected_challenge.len() != 32
        || !expected_challenge.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        || expected_version.is_empty()
    {
        return Err(Error::InvalidHandshake);
    }
    let data: Handshake = serde_json::from_slice(stdout).map_err(|_| Error::InvalidHandshake)?;
    if data.engine != "productbrain"
        || data.engine_version != expected_version
        || data.protocol_version != PROTOCOL_VERSION
        || data.target_arch != "x86_64"
        || data.target_os != "linux"
        || data.challenge != expected_challenge
    {
        return Err(Error::InvalidHandshake);
    }
    Ok(data)
}

#[cfg(test)]
mod tests {
    use super::*;
    const CHALLENGE: &str = "49273d36e44095387014270f144b3fb9";

    fn fixture() -> Vec<u8> {
        let mut b = vec![0; 64];
        b[..7].copy_from_slice(b"\x7fELF\x02\x01\x01");
        b[16] = 3;
        b[18] = 62;
        b
    }

    #[test]
    fn binds_the_exact_verified_bytes() {
        let b = fixture();
        let digest = Sha256::digest(&b).into();
        assert_eq!(verify_linux_x64(b.clone(), &digest).unwrap().bytes(), b);
        let mut changed = b;
        changed[57] ^= 1;
        assert_eq!(verify_linux_x64(changed, &digest).unwrap_err(), Error::UnexpectedDigest);
    }

    #[test]
    fn refuses_non_elf_and_wrong_arch_even_with_matching_digest() {
        let mut b = fixture();
        b[18] = 183; // aarch64
        let digest = Sha256::digest(&b).into();
        assert_eq!(verify_linux_x64(b, &digest).unwrap_err(), Error::WrongExecutable);
        let script = vec![b'A'; 64];
        let digest = Sha256::digest(&script).into();
        assert_eq!(verify_linux_x64(script, &digest).unwrap_err(), Error::WrongExecutable);
    }

    #[test]
    fn only_accepts_the_expected_closed_version_protocol() {
        let response = format!(r#"{{"engine":"productbrain","engine_version":"0.0.3-dev","protocol_version":1,"target_arch":"x86_64","target_os":"linux","challenge":"{CHALLENGE}"}}"#);
        let check = |s: &str| accept_linux_x64_handshake(s.as_bytes(), CHALLENGE, "0.0.3-dev");
        assert!(check(&response).is_ok());
        assert_eq!(check(&response.replace(CHALLENGE, "00000000000000000000000000000000")), Err(Error::InvalidHandshake));
        assert_eq!(check(&response.replace("protocol_version\":1", "protocol_version\":2")), Err(Error::InvalidHandshake));
        assert_eq!(check(&response.replace("0.0.3-dev", "0.0.2")), Err(Error::InvalidHandshake));
        assert_eq!(check(&response.replace('{', "{\"different\":true,")), Err(Error::InvalidHandshake));
        assert_eq!(check(&" ".repeat(MAX_HANDSHAKE_BYTES + 1)), Err(Error::Size));
    }
}
