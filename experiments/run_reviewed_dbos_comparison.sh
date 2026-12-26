#!/usr/bin/env bash
# Stage 2 synthetic qualification only. Invoke under the CI network namespace,
# as the normal runner user, after exact reviewed wheels are reacquired.
set -euo pipefail
umask 077
work=$1
python=$2
repo=$3
parent_net=$4
test "$(id -u)" -ne 0
test "$(readlink /proc/self/ns/net)" != "$parent_net"
test "$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev)" = lo
test "$(wc -l </proc/net/route)" -eq 1
test "$HOME" = "$work/home" && test "$TMPDIR" = "$work/tmp"
test -d "$HOME" && test -d "$TMPDIR"
test ! -e "$work/runtime" && test ! -e "$work/source"
cd "$work"
"$python" -I -B "$repo/experiments/acquire_reviewed_dbos_wheels.py" "$work" --verify

# Keep the exact synthetic comparator and LocalJobs module in an isolated
# disposable source copy. No actual application workspace is supplied.
mkdir -p "$work/source/experiments" "$work/source/engine/python"
for file in experiments/compare_local_jobs.py experiments/compare_local_jobs_restore.py engine/python/local_jobs.py; do
  cp -- "$repo/$file" "$work/source/$file"
  cmp -- "$repo/$file" "$work/source/$file"
done

start=$(date +%s%N)
"$python" -I -B -m venv "$work/runtime" >"$work/venv.log" 2>&1
setup_ms=$((($(date +%s%N)-start)/1000000))
venv_python="$work/runtime/bin/python"
"$venv_python" -I -B - <<'PY' >"$work/distributions-before.json"
import importlib.metadata,json,re
print(json.dumps({re.sub(r"[-_.]+","-",d.metadata["Name"]).lower():d.version for d in importlib.metadata.distributions()},sort_keys=True))
PY
before_bytes=$(du -sb "$work/runtime" | cut -f1)
start=$(date +%s%N)
if ! "$venv_python" -I -B -m pip --isolated --disable-pip-version-check install --no-index \
    --only-binary=:all: --no-deps --find-links "$work/wheelhouse" --require-hashes \
    -r "$work/reviewed-lock.txt" >"$work/install.log" 2>&1; then
  printf '{"stage":"prb011-offline-install","status":"held","reason":"offline_hash_locked_install_failed","elapsed_ms":%s}\n' \
    "$((($(date +%s%N)-start)/1000000))"
  exit 1
fi
install_ms=$((($(date +%s%N)-start)/1000000))
"$venv_python" -I -B -m pip --isolated --disable-pip-version-check check
after_bytes=$(du -sb "$work/runtime" | cut -f1)
"$venv_python" -I -B - "$repo/experiments/dbos_comparison_wheels.reviewed.json" "$work/distributions-before.json" \
  "$setup_ms" "$install_ms" "$before_bytes" "$after_bytes" <<'PY'
import importlib.metadata,json,re,sqlite3,sys
from pathlib import Path
rows=json.loads(Path(sys.argv[1]).read_text())
previous=json.loads(Path(sys.argv[2]).read_text())
installed={re.sub(r"[-_.]+","-",d.metadata["Name"]).lower():d.version for d in importlib.metadata.distributions()}
expected={row["name"]:row["version"] for row in rows}
assert not (set(previous)&set(expected)), "Fresh venv already contained a candidate dependency"
assert installed=={**previous,**expected}, "Unexpected installed distribution or version"
print(json.dumps({"stage":"prb011-offline-install","status":"verified_exact_reviewed_distributions",
  "python":sys.version.split()[0],"sqlite":sqlite3.sqlite_version,
  "venv_setup_ms":int(sys.argv[3]),"install_ms":int(sys.argv[4]),"venv_before_apparent_bytes":int(sys.argv[5]),
  "venv_after_apparent_bytes":int(sys.argv[6]),"venv_added_apparent_bytes":int(sys.argv[6])-int(sys.argv[5]),
  "reviewed_dependency_distributions":expected,"base_venv_distributions":previous},sort_keys=True))
PY

start=$(date +%s%N)
cd "$work/source"
# The comparator itself creates and removes separate temporary SQLite workspaces;
# all child runtime processes inherit credential-free environments.
status=0
timeout --kill-after=5s 480s "$venv_python" -B experiments/compare_local_jobs_restore.py >"$work/comparison.json" || status=$?
elapsed=$((($(date +%s%N)-start)/1000000))
if [[ "$status" != 0 ]]; then
  printf '{"stage":"prb011-comparison","status":"held","exit":%s,"elapsed_ms":%s}\n' "$status" "$elapsed"
  exit "$status"
fi
# Verify the source copy and the comparator's exact full eight-scenario result.
for file in experiments/compare_local_jobs.py experiments/compare_local_jobs_restore.py engine/python/local_jobs.py; do
  cmp -- "$repo/$file" "$work/source/$file"
done
"$python" -I -B - "$work/comparison.json" "$elapsed" <<'PY'
import json,sys
from pathlib import Path
result=json.loads(Path(sys.argv[1]).read_text())
phases={"before-claim","after-claim","before-commit","after-commit"}
rows=result["records"]
assert result["synthetic"] is True and result["comparative"] is True and result["dbos_version"]=="3.8.0"
assert len(rows)==8 and {(row["mode"],row["phase"]) for row in rows}=={(m,p) for m in ("explicit","dbos") for p in phases}
assert all(row["one_effect"] is True and row["same_receipt"] is True for row in rows)
assert len({row["receipt"] for row in rows})==1
assert all(row["crash_state"]["effect_count"]==(1 if row["phase"]=="after-commit" else 0) for row in rows)
print(json.dumps({"stage":"prb011-comparison","status":"eight_synthetic_scenarios_verified","elapsed_ms":int(sys.argv[2]),
 "result":result,"limitations":["Retrospective experiment; original pre-choice timing not established.",
 "Network namespace only, not a full filesystem/process isolation or production dependency claim.",
 "No DBOS Cloud, Conductor, provider, real project or user adoption. No runtime preference automatically selected."]},sort_keys=True))
PY
