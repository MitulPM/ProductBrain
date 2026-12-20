# PRB-097 · Exact-candidate input preflight

**Disposition: hold.** A tracked-only source inventory passed. No release artifacts were built or approved. ProductBrain's existing version is still development `0.0.3`; the requested milestone version is not a reserved or approved version.

Observed 2026-12-20 UTC on Linux x86-64: Python 3.12.16, Node 24.24.0, npm 11.21.3 and Debian archive tooling 1.22.22; Cargo and rustc absent on this executor. The tracked development CI requests Python 3.12, Node 24 and Rust 1.94.0. These are toolchain declarations, not evidence that the local environment can build an installer. npm/Cargo inputs and the PyInstaller input declaration are fingerprinted separately.

## Tracked evidence

Examined commit `d66f0675e025d8f6b83d3c4b1357be83dfa30f6b`, tree `61fdc6ccecd3d0d237d55dbef4e86ec52b10c0f9`, 476 tracked paths. Canonical tracked-object listing SHA-256: `26cfcbeb391869797f21330d339c60a87c0b90e738a893d61af793c6a39efa46`. A later integrated candidate needs its own result. The old baseline did not provide a combined tracked-only inventory; the DEB scanner independently checks existing package bytes but does not attest their full source provenance.

```sh
python scripts/preflight_candidate_inputs.py --commit INTERNAL_COMMIT --tree REVIEWED_TREE
python -m unittest discover -s tests -p test_candidate_input_preflight.py
```

The tool opens fixed packaging blobs by Git object ID. It neither includes untracked/ignored files nor takes mutable working files as inputs. It denies tree mismatches, unreviewed media path additions, tracked caches/staging/model/database/secret-like paths, nonregular objects and version mismatches. Exceptions identify classes and counts only. The one committed generated TypeScript operation-example input is the explicit reviewed projection whose blob is pinned with the other inputs. Two existing named media paths are permitted by path policy only; they still require human visual/privacy review. This tool is **not** secret/content scanning, license verification, a comprehensive provenance attestation, or an SBOM. Keep the JSON report in internal review.

The local replay ran five targeted inventory tests. For the Settings regression anchor, GrantReader (4), connector contract (11) and durable sync (8) passed source tests, including denial before a queued read starts, other work preserved, and no pending stale payload. The installed Settings fixture is a separate CI check; this run did not rerun the installed surface or claim exact candidate UX.

## Candidate packages and remaining gate

| Output | Actual status |
|---|---|
| Desktop | Tracked Tauri/PyInstaller path is the Linux x86-64 development DEB. No installer, platform signature, or clean external installation was produced here. Windows/macOS remain withheld under [platform readiness](prb092-distribution-readiness.md). |
| Wheel and source distribution | No root `pyproject.toml` or `setup.py` exists on this production tree. The Python engine sidecar and historical Python project do not make a wheel or sdist for this tree. Define an intentional separate distribution contract and compatibility checks before bringing it back. |
| SBOM, signed checksums and provenance | Not produced. Inventory hashes describe fixed source objects, not produced binaries. The nine tracked desktop notice files are not a completed redistribution audit. |
| Exact installs and recovery | Still require the actual candidate built from a tracked-only exact checkout, artifact/CI binding to that SHA and tree, install outside the checkout, exact version/digest, both entrances, upgrade and supported rollback on disposable copies. |

If any source, packaging input, vendored asset, dependency lock, toolchain or candidate tree changes, abandon the old inventory plus all derived candidate artifact hashes and run a new exact candidate. Preserve existing release and tags. No real version approval, signing, releases, tags or publication are implied by this preflight. Revert this document, scanner and tests together to remove it.
