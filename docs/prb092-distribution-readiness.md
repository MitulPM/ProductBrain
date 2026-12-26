# PRB-092 · Internal installer readiness

The requested outcome is installing and opening ProductBrain without Node, Python, Rust, Docker or an account. No new platform meets that release bar yet. Do not publish or offer installers based on this report.

Observed environment: **2026-12-20 UTC, Linux x86-64**, local checkout `2e783a2a036be680a6717edbf0c1e8df99339e48` / tree `50ff7aad5419bac39e1e75b782cd3fd0be94a222`. `dpkg-deb` was present. Cargo and Rust were not on PATH, and no packaged ProductBrain DEB was found in the available worktree. No Windows or macOS environment was supplied for this run. No paid service, external transfer, signing, publishing, or tagging was attempted.

| Platform | Current path | Evidence on this pass | Distribution stance |
|---|---|---|---|
| Linux x86-64 | Tauri 2.13.1 development DEB, bundled Python sidecar and WebKitGTK 4.1 | Real Debian tooling inspected an inert layout fixture. Earlier installed development and rollback evidence is separate; no new current-tree install or signing verification | Internal development candidate only |
| Windows x64 | No Windows package target in current configuration; current desktop code depends on GTK and Linux-only packaging | No native runner, installer, or WebView2 testing in this run | Withheld |
| macOS arm64 | No macOS package target in current configuration; current sidecar is Linux ELF | No native runner, installer, signing, notarization, or quarantine testing in this run | Withheld |

## What is actually checked

`scripts/preflight_desktop_distribution.py` reads an explicitly supplied package and expected digest from a **trusted, separate internal build record**. It never installs, executes package code, extracts files, signs, notarizes, or uploads. It checks the Debian package name/architecture, both Linux executable headers, required WebKitGTK dependency, bundled notices and local desktop launcher. It detects changed package bytes across inspection, writes only the local diagnostic output, and never emits approval to offer a download. A matching checksum is not a signature or origin proof.

```sh
python -m unittest discover -s tests -p test_distribution_preflight.py
python scripts/preflight_desktop_distribution.py linux-x64 /private/path/candidate.deb --sha256 HEX_FROM_INTERNAL_BUILD_RECORD
```

Before this change, the Linux rehearsal checked package identity, dependency, embedded engine presence, digest and development install behavior in CI, but there was no separate local static preflight that refused unsupported targets before opening a file. The new tests build inert disposable DEBs. They prove the static scanner with a valid fixture, wrong digest, wrong package and embedded architecture, missing WebKit metadata, missing font notice, linked sidecar, and withheld Windows/macOS. They do not establish that any of those files will boot. Revert the scanner, tests, and this document to retire the preflight; no runtime or data migration was introduced.

## Evidence required before a platform is advertised

- **Linux**: keep existing `desktop-linux.yml` and `scripts/verify_desktop_linux.sh` as build/install/rehearsal entry points. Use the current exact tree and digest, a clean Debian-family qualification machine with WebKitGTK 4.1 installed but no development tools, an offline startup with isolated data, a verified signer and complete notice inventory. Verify unsuitable architectures and missing WebKit are actionable. The existing pinned backward rehearsal uses a compatible baseline, not downgrading a live schema. Use a verified backup, test interrupted update, then uninstall/reinstall while preserving the original user data separately.
  The internal DEB pre-install guard checks actual free space before unpacking or upgrading (640 MiB for the checked payload locations, 32 MiB for package metadata; a conservative bound tied to the qualified maximum 512 MiB payload). If the check fails, free space and retry. It neither changes a workspace nor blocks an abort/rollback callback. The hosted adverse-capacity rehearsal uses a separate, deliberately small filesystem in a private mount namespace, not a full runner disk. No user workspace is selected.
- **Windows**: before adding a matrix row, build a native x64 shell and matching packaged sidecar without GTK/Linux storage assumptions. Verify Authenticode with approved signing infrastructure; cover WebView2 presence/missing-runtime guidance, offline startup with no account, normal restricted user installation, and uninstall with user data retained. Do not fetch a substitute runtime or ask for credentials in chat.
- **macOS**: first provide arm64 shell and sidecar built on a native arm64 environment. Require approved signing and notarization, then test Gatekeeper launch with an actual quarantined artifact and an offline, ordinary macOS profile. Do not ask users to bypass quarantine or disable platform protections.
- **All stated platforms**: record platform/version, architecture, webview, exact commit and tree, signed artifact and digest, size, clean profile, notice audit, offline result, upgrade/rollback and removal evidence. Launch into the fictional sample, exit it, then explicitly create an empty product. Assert no sample records persisted and no provider request occurred. Existing Linux tests independently cover sample-return and offline launch, not a new signed per-platform proof of that complete journey. Preserve historical tags and previous binaries; withdrawal means withholding the candidate, not deleting history.

The DL-096 crosswalk concerns wheel/source distribution and offline citations/sample disposal. Those remain evidence for the separate Python path, not substitutes for native clean-machine approval. Release decisions and external distribution remain separate from this readiness check.
