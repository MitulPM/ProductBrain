#!/usr/bin/env bash
# Compile-only feedback on the exact built draft. Any artifact identity
# uncertainty is mandatory red; a contained optional compile failure is held.
set -euo pipefail
before=$(python3 scripts/b1_guest_suspend/native_logind_compile.py --artifact-fence)
[[ "$before" =~ ^[a-f0-9]{64}$ ]]
private=$(mktemp -d "$RUNNER_TEMP/pb-gio-early.XXXXXX")
chmod 700 "$private"
trap 'rm -f -- "$private/output"; rmdir "$private"' EXIT
status=0
# GNU timeout (non-foreground) owns a separate process group. Even a
# successful shell exit is not adequate if that group is still alive.
GITHUB_OUTPUT="$private/output" timeout --kill-after=3s 90s bash scripts/b1_guest_suspend/compile_native_logind_preview.sh &
child=$!
wait "$child" || status=$?
# Timeouts/signal exits have uncertain writer cleanup. Never continue into
# mandatory qualification after a potentially live compiler can mutate it.
[[ "$status" -ne 124 && "$status" -lt 128 ]]
if kill -0 -- "-$child" 2>/dev/null; then exit 1; fi
after=$(python3 scripts/b1_guest_suspend/native_logind_compile.py --artifact-fence)
[[ "$after" == "$before" ]]
if [[ "$status" == 0 ]]; then
  mapfile -t rows < "$private/output"
  [[ "${#rows[@]}" == 2 && "${rows[0]}" == state=compiled && "${rows[1]}" =~ ^receipt_sha=[a-f0-9]{64}$ ]]
  printf '%s\n' "${rows[@]}" >> "$GITHUB_OUTPUT"
else
  printf 'state=held\n' >> "$GITHUB_OUTPUT"
  echo 'B1_NATIVE_GIO_EARLY_RESULT=held_not_installed_acceptance'
fi
