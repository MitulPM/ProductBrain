#!/usr/bin/env bash
# Future optional same-job compile, after original mandatory success.
# No network dependency retrieval, no runtime host-bus or guest action.
set -euo pipefail
if ! python3 scripts/b1_guest_suspend/native_logind_compile.py --admit; then
  echo 'B1_NATIVE_GIO_COMPILE_RESULT=held_admission'
  exit 1
fi
# Existing locked release target, reuse built dependencies. The outer
# workflow must enforce timeout --kill-after=3s 90s around this wrapper.
# Match the installed Tauri CLI release feature (tauri-cli 2.13.1).
# Its read-only resource cache can be recopied only after exact validation.
python3 scripts/b1_guest_suspend/native_logind_compile.py --prepare-resource-copy
cargo +1.94.0 test --locked --offline --release --features tauri/custom-protocol --example b1_logind_preflight --manifest-path desktop/src-tauri/Cargo.toml
python3 scripts/b1_guest_suspend/native_logind_compile.py --prepare-resource-copy
cargo +1.94.0 build --locked --offline --release --features tauri/custom-protocol --example b1_logind_preflight --manifest-path desktop/src-tauri/Cargo.toml
receipt="$(python3 scripts/b1_guest_suspend/native_logind_compile.py --seal)"
[[ "$receipt" =~ ^[0-9a-f]{64}$ && -n "${GITHUB_OUTPUT:-}" ]]
printf 'state=compiled\nreceipt_sha=%s\n' "$receipt" >> "$GITHUB_OUTPUT"
echo 'B1_NATIVE_GIO_COMPILE_RESULT=compiled_tests_passed'
