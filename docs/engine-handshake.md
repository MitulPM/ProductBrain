# Local engine version handshake

This is an engine boundary slice, not the installed desktop app. The only
operation is `--handshake <32 lowercase hexadecimal characters>`. No
product, source, user identity, credential or file path is accepted. The
process reports its version, protocol, host target, and the challenge in a
single JSON object; unknown arguments return error status and no JSON.

The desktop guard currently recognizes Linux x86-64 ELF executables. It
binds the exact vetted bytes to a digest provided by trusted packaging,
rejects other architectures, and checks the protocol, version, target and
challenge in the response. The guard does not launch processes. The desktop
launcher still needs to supply a trusted manifest, bound and time out the
child's output and exit, and keep app/profile operations separate from this
probe. A digest here is not a claim of OS-level code signing.

For repository tests:

```sh
python -m unittest discover -s tests -v
cargo test --locked --manifest-path desktop/engine-guard/Cargo.toml
```

An ignored integration test can be run against an intentionally built,
disposable Linux x86-64 PyInstaller artifact with its independently
recorded SHA-256, using `PB_TEST_ENGINE` and `PB_TEST_ENGINE_SHA256`.
Do not point this test at an untrusted executable. Full offline desktop
and installed packaging checks are separate.
