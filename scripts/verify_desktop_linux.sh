#!/usr/bin/env bash
# Disposable hosted CI only. The two source trees and Cargo target trees are
# independent. Only ordinary downloaded package inputs are reused; no compiled
# package or compiler output is uploaded or restored across runs.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true ]]
readonly PRECEDING=802a99fdd15b4e1ed4e310c5ee612fdfa295b3ab

root="$RUNNER_TEMP/prb013-install"
mkdir -p "$root"
mapfile -d '' candidates < <(find desktop/src-tauri/target -type f -path '*/bundle/deb/*.deb' -print0)
[[ "${#candidates[@]}" == 1 ]]
test -s "${candidates[0]}"
cp "${candidates[0]}" "$root/candidate.deb"
printf 'Candidate package: %s\n' "$(basename "${candidates[0]}")"
dpkg-deb -f "$root/candidate.deb" Package Version Architecture
candidate_hash=$(sha256sum "$root/candidate.deb" | cut -d' ' -f1)
printf 'Candidate package SHA-256: %s\n' "$candidate_hash"
generated_engine=desktop/src-tauri/generated/productbrain-engine
generated_hash=$(sha256sum "$generated_engine" 2>/dev/null | cut -d' ' -f1 || true)
test -s "$(find desktop/dist/assets -name '*.woff' -print -quit)"

smoke_first_launch() {
set -euo pipefail
sudo dpkg -i "$root/candidate.deb"
work="$RUNNER_TEMP/ProductBrain first launch"
mkdir -p "$work"/{home,cache,data,config,run,tmp}
chmod 700 "$work/run"
executable="$(command -v productbrain)"
result=0
(
  cd "$work"
  timeout 60s sudo unshare --net -- sudo -u "$USER" env \
    HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
    XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
    XDG_CONFIG_HOME="$work/config" TMPDIR=/tmp \
    dbus-run-session -- xvfb-run -a -n 399 -e /dev/stderr -- \
      env TMPDIR="$work/tmp" "$executable" --first-launch-smoke
) | tee "$work/first-launch.log" || result=$?
echo "Offline launch exit code: $result"
python - "$work/first-launch.log" "$work" <<'PY'
import json
import sys
from pathlib import Path
lines = Path(sys.argv[1]).read_text().splitlines()
assert any(line.startswith("PRODUCTBRAIN_FIRST_LAUNCH ") for line in lines), lines
line = next(line for line in lines if line.startswith("PRODUCTBRAIN_FIRST_LAUNCH "))
assert json.loads(line.split(" ",1)[1]) == {
    "state": "ready", "app_version": "0.0.3",
    "engine_version": "0.0.3-dev", "protocol_version": 1,
}
# WebKitGTK's libsoup creates its HSTS schema even when offline.
# Inspect the exact file read-only; no other database is allowed.
from contextlib import closing
import sqlite3

root = Path(sys.argv[2])
hsts = root / "data/org.productbrain.desktop/hsts-storage.sqlite"
persistence = []
for file in root.rglob("*"):
    if not file.is_file() or file.is_symlink():
        continue
    with file.open("rb") as obj:
        if file.suffix in {".sqlite", ".sqlite3"} or obj.read(16) == b"SQLite format 3\0":
            if file != hsts:
                persistence.append(str(file.relative_to(root)))
assert not persistence, f"Unexpected first-launch SQLite paths: {persistence}"
if hsts.exists() or hsts.is_symlink():
    assert hsts.is_file() and not hsts.is_symlink(), "Unexpected HSTS path type"
    with closing(sqlite3.connect(hsts.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        objects = set(db.execute("SELECT type, name FROM sqlite_schema"))
        assert objects == {
            ("table", "soup_hsts_policies"),
            ("index", "sqlite_autoindex_soup_hsts_policies_1"),
        }, f"Unexpected HSTS schema: {objects}"
        columns = [row[1] for row in db.execute("PRAGMA table_info(soup_hsts_policies)")]
        assert columns == ["id", "host", "max_age", "expiry", "include_subdomains"], columns
        assert db.execute("SELECT count(*) FROM soup_hsts_policies").fetchone() == (0,)
    print("Only an empty WebKitGTK HSTS metadata database was present.")
print("Installed webview returned the exact native handshake and wrote no workspace database.")
PY
test "$result" -eq 0
}

smoke_workspace() {
set -euo pipefail
work="$RUNNER_TEMP/PB workspace"
mkdir -p "$work"/{home,cache,data,config,run,tmp}
chmod 700 "$work/run"
executable="$(command -v productbrain)"
driver="$PWD/scripts/smoke_linux_workspace.py"
python_bin="$(command -v python)"
(
  cd "$work"
  timeout 110s sudo unshare --net -- sudo -u "$USER" env \
    HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
    XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
    XDG_CONFIG_HOME="$work/config" TMPDIR=/tmp \
    dbus-run-session -- xvfb-run -a -n 399 -e /dev/stderr -- \
      env TMPDIR="$work/tmp" "$python_bin" "$driver" "$executable"
)
}

smoke_qualification() {
set -euo pipefail
work="$RUNNER_TEMP/PB qualification"
mkdir -p "$work"/{home,cache,data,config,run,tmp}
chmod 700 "$work/run"
executable="$(command -v productbrain)"
driver="$PWD/scripts/smoke_linux_qualification.py"
python_bin="$(command -v python)"
(
  cd "$work"
  timeout 65s sudo unshare --net -- sudo -u "$USER" env \
    HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
    XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
    XDG_CONFIG_HOME="$work/config" TMPDIR=/tmp \
    dbus-run-session -- xvfb-run -a -n 399 -e /dev/stderr -- \
      env TMPDIR="$work/tmp" "$python_bin" "$driver" "$executable"
)
}

# Opt-in qualification; an absent desktop accessibility capability is not a pass.
smoke_ordinary_gui() {
local mode="${1:-ordinary}" display_start="${2:-99}"
[[ "$display_start" =~ ^(99|199|299|499)$ ]] || return 1
local -a display_args=(-a -n "$display_start")
if [[ "$#" -eq 2 ]]; then display_args=(-n "$display_start"); fi
local work="$RUNNER_TEMP/PB ordinary GUI"
if [[ "$mode" == legacy ]]; then work="$RUNNER_TEMP/PB ordinary legacy"; fi
if [[ "$mode" == discovery ]]; then work="$RUNNER_TEMP/PB ordinary discovery"; fi
if [[ "$mode" == early ]]; then
  # Separate short parent prevents sibling-inventory collisions with the
  # incumbent lane (both use fixed pbc-/pbd- prefixes in separate phases).
  [[ "${early_shard:-0}" == 1 ]] || return 1
  local shard_parent="$RUNNER_TEMP/pbsh"
  mkdir -m 700 "$shard_parent" || return 1
  work="$shard_parent/p"
  local shard_socket="$shard_parent/pbc-00000000/run/productbrain/00000000000000000000000000000000.sock"
  [[ "$(printf '%s' "$shard_socket" | wc -c)" -le 107 ]] || return 1
fi
local driver="$PWD/scripts/smoke_linux_ordinary_gui.py"
local executable baseline_engine= same_profile_codex= build_chain=0 gui_timeout=95
local native_profile=0 native_fast_ax=0
[[ "${PB_NATIVE_PROFILE:-0}" != 1 ]] || native_profile=1
[[ "${PB_NATIVE_FAST_AX:-0}" != 1 ]] || native_fast_ax=1
local capture_dir="${PB_ORDINARY_CAPTURE_DIR:-}"
local first_attach="${PB_ORDINARY_NATIVE_FIRST_ATTACHMENT_SMOKE:-0}"
local packet_chain="${PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE:-0}" parent_net=
if [[ "$mode" == legacy ]]; then packet_chain=0; first_attach=0; gui_timeout=170; fi
if [[ "$mode" == discovery ]]; then packet_chain=0; first_attach=0; gui_timeout=730; fi
if [[ "$mode" == early ]]; then packet_chain=0; first_attach=0; capture_dir=; gui_timeout=1200; fi
if [[ "$packet_chain" == 1 ]]; then
  [[ "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}" == 1 && "${PB_ORDINARY_BUILD_CHAIN_SMOKE:-0}" == 1 ]] || return 1
  parent_net="$(readlink /proc/self/ns/net)" || return 1
fi
executable="$(command -v productbrain)"
if [[ "$mode" == discovery || "$mode" == early ]]; then
  baseline_engine="${approval_engines[0]:-}"
  [[ "${#approval_engines[@]}" == 1 && -n "$baseline_engine" && -x "$baseline_engine" ]] || { echo "Exact installed approval engine unavailable for $mode GUI." >&2; return 1; }
fi
if [[ "$mode" == ordinary && "${PB_ORDINARY_BASELINE_GUI_SMOKE:-0}" == 1 ]]; then
  baseline_engine="${approval_engines[0]:-}"
  [[ "${#approval_engines[@]}" == 1 && -n "$baseline_engine" && -x "$baseline_engine" ]] || { echo "Exact installed approval engine unavailable for $mode GUI." >&2; return 1; }
  gui_timeout=244
fi
if [[ "$mode" == ordinary && "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}" == 1 ]]; then
  same_profile_codex="${PB_CODEX_FIXTURE_EXE:-}"
  [[ "${GITHUB_ACTIONS:-}" == true && -n "$baseline_engine" && -n "$same_profile_codex" && -x "$same_profile_codex" ]] || return 1
  gui_timeout=304
fi
if [[ "$mode" == ordinary && "${PB_ORDINARY_BUILD_CHAIN_SMOKE:-0}" == 1 ]]; then
  [[ "${GITHUB_ACTIONS:-}" == true && -n "$baseline_engine" ]] || return 1
  build_chain=1
  gui_timeout=$((gui_timeout + 108))
fi
[[ "$packet_chain" != 1 ]] || gui_timeout=$((gui_timeout + 95))
[[ "$mode" != ordinary || -z "$baseline_engine" ]] || gui_timeout=$((gui_timeout + 160))
if [[ "$first_attach" == 1 ]]; then
  [[ "${GITHUB_ACTIONS:-}" == true && -n "$baseline_engine" ]] || return 1
  gui_timeout=$((gui_timeout + 180))
fi
# Allow the final, independent historical baseline comparison.
[[ "$mode" != ordinary || -z "$baseline_engine" ]] || gui_timeout=$((gui_timeout + 2820))
mkdir -p "$work"/{home,cache,data,config,run,tmp}
# The offline recovery witness seals a backup directly beneath this
# disposable HOME. Its independently checked parent must be owner-only.
chmod 700 "$work/home" "$work/run"
(
  cd "$work"
  timeout --kill-after=5s "${gui_timeout}s" sudo unshare --net -- sudo -u "$USER" env \
    HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
    XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
    XDG_CONFIG_HOME="$work/config" TMPDIR=/tmp PB_NATIVE_PROFILE="$native_profile" PB_NATIVE_FAST_AX="$native_fast_ax" \
    dbus-run-session -- xvfb-run "${display_args[@]}" -e /dev/stderr -s '-screen 0 1280x900x24 -nolisten tcp' -- \
      bash -c '
        set -euo pipefail
        openbox --sm-disable &
        wm=$!
        trap "kill $wm 2>/dev/null || true" EXIT
        available=false
        for _ in {1..45}; do
          if ! kill -0 "$wm" 2>/dev/null; then break; fi
          if xprop -root _NET_SUPPORTING_WM_CHECK 2>/dev/null | grep -q "window id # 0x[1-9a-f]"; then
            available=true
            break
          fi
          sleep .1
        done
        if [[ "$available" != true ]]; then
          echo "UNVERIFIED: private X11 window manager never became ready."
          exit 77
        fi
        if [[ "${12}" == legacy ]]; then
          env TMPDIR="$1" PB_ORDINARY_GUI_SMOKE=1 GITHUB_ACTIONS="$6" LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 \
            /usr/bin/python3 -u "$2" "$3" --legacy-picker-only | tee "$1/ordinary-legacy.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LEGACY_ARCHIVE_PICKER_PASS "$1/ordinary-legacy.log"
          exit
        fi
        if [[ "${12}" == discovery ]]; then
          env TMPDIR="$1" PB_ORDINARY_GUI_SMOKE=1 GITHUB_ACTIONS="$6" LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 PB_APPROVAL_PACKAGED_ENGINE="$4" \
            /usr/bin/python3 -u "$2" "$3" --discovery-picker-only --linked-watch-engine "$4" | tee "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_DISCOVERY_PICKER_PASS "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_DISCOVERY_RETAINED_PAIR_PASS "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_CONNECTOR_REVOKE_PASS "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_INGESTION_PAUSE_PASS "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_CONNECTOR_EXPIRY_PASS "$1/ordinary-discovery.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LINKED_LOCAL_WATCH_PASS "$1/ordinary-discovery.log"
          missed_parent="$(dirname "$PWD")"
          missed="$(mktemp -d "$missed_parent/pbm-XXXXXX")"
          # The Unix owner address must fit sockaddr_un.sun_path including
          # the terminating NUL on GitHub hosted runners.
          missed_socket="$missed/run/productbrain/00000000000000000000000000000000.sock"
          missed_socket_bytes="$(printf "%s" "$missed_socket" | wc -c)"
          missed_identity="$(stat -c "%d:%i" "$missed")"
          cleanup_missed() {
            kill "$wm" 2>/dev/null || true
            if [[ -d "$missed" && ! -L "$missed" && -O "$missed" &&
                  "$missed" == "$missed_parent"/pbm-* && "$(realpath "$missed")" == "$missed" &&
                  "$(stat -c "%d:%i" "$missed")" == "$missed_identity" ]]; then
              rm -rf -- "$missed"
            fi
          }
          trap cleanup_missed EXIT
          [[ -d "$missed" && ! -L "$missed" && -O "$missed" &&
             "$(realpath "$missed")" == "$missed" && "$missed_socket_bytes" -le 107 ]] || exit 1
          mkdir -m 700 "$missed"/{home,cache,data,config,run,tmp}
          # A separate fresh owner profile on the same isolated, sequential
          # discovery display; ordinary incumbent marker log remains intact.
          if ! (
            cd "$missed"
            env HOME="$missed/home" XDG_DATA_HOME="$missed/data" XDG_CACHE_HOME="$missed/cache" \
              XDG_CONFIG_HOME="$missed/config" XDG_RUNTIME_DIR="$missed/run" TMPDIR="$missed/tmp" \
              PB_ORDINARY_GUI_SMOKE=1 GITHUB_ACTIONS="$6" LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 \
              PB_APPROVAL_PACKAGED_ENGINE="$4" /usr/bin/python3 -u "$2" "$3" --discovery-picker-only \
              --linked-watch-engine "$4" --missed-local-watch-only
          ) >"$1/ordinary-missed-watch.log" 2>&1; then
            cat "$1/ordinary-missed-watch.log"
            exit 1
          fi
          for marker in DISCOVERY_PICKER DISCOVERY_RETAINED_PAIR LOCAL_CONNECTOR_REVOKE LOCAL_CONNECTOR_EXPIRY LINKED_LOCAL_WATCH MISSED_LOCAL_WATCH; do
            grep -qx "PRODUCTBRAIN_ORDINARY_${marker}_PASS" "$1/ordinary-missed-watch.log"
          done
          grep -qx PRODUCTBRAIN_ORDINARY_MISSED_LOCAL_WATCH_PASS "$1/ordinary-missed-watch.log"
          # Teardown is also mandatory before reporting the new marker.
          cleanup_missed
          [[ ! -e "$missed" && ! -L "$missed" ]] || exit 1
          grep -x "Native phase elapsed: missed-local-watch [0-9][0-9]*\.[0-9][0-9][0-9]s" "$1/ordinary-missed-watch.log"
          printf "%s\n" PRODUCTBRAIN_ORDINARY_MISSED_LOCAL_WATCH_PASS
          exit
        fi
        args=("$3")
        if [[ -n "$4" ]]; then args+=(--baseline-engine "$4"); fi
        if [[ "${13}" == 1 && "${12}" == ordinary ]]; then args+=(--early-independent-sharded); fi
        if [[ "${12}" == early ]]; then
          env TMPDIR="$1" PB_ORDINARY_GUI_SMOKE=1 PB_ORDINARY_EARLY_SHARD_REVIEWED=1 GITHUB_ACTIONS="$6" LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 PB_APPROVAL_PACKAGED_ENGINE="$4" PB_ORDINARY_CODEX_CHAIN_SMOKE=0 PB_ORDINARY_BUILD_CHAIN_SMOKE=0 PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE=0 PYTHONDONTWRITEBYTECODE=1 \
            /usr/bin/python3 -u "$2" "${args[@]}" --early-independent-only | tee "$1/ordinary-early.log"
          for marker in STABLE_CASE_EDIT COLD_DRAFT_CONFLICT STABLE_HISTORICAL_VERSION EXACT_READER_ERROR_RETURN MANAGED_WORKSPACE_PROFILES HISTORICAL_IMPORT LOCAL_LIFECYCLE; do
            [[ "$(grep -xc "PRODUCTBRAIN_ORDINARY_${marker}_PASS" "$1/ordinary-early.log")" == 1 ]]
          done
          [[ "$(grep -Ec "^PRODUCTBRAIN_[A-Z0-9_]+_PASS$" "$1/ordinary-early.log")" == 7 ]]
          exit
        fi
        chain=0
        if [[ -n "$5" ]]; then chain=1; args+=(--same-profile-codex "$5"); fi
        if [[ "$7" == 1 ]]; then args+=(--build-results); fi
        if [[ -n "$8" ]]; then args+=(--private-capture-dir "$8"); fi
        if [[ "${11}" == 1 ]]; then args+=(--native-first-attachment); fi
        if [[ -n "$4" ]]; then
          env TMPDIR="$1" PB_ORDINARY_GUI_SMOKE=1 LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 \
            GITHUB_ACTIONS="$6" PB_ORDINARY_EARLY_SHARD_REVIEWED="${13}" PB_ORDINARY_CODEX_CHAIN_SMOKE="$chain" PB_APPROVAL_PACKAGED_ENGINE="$4" \
            PB_ORDINARY_BUILD_CHAIN_SMOKE="$7" PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE="$9" \
            PB_ORDINARY_PARENT_NET_NS="${10}" PYTHONDONTWRITEBYTECODE=1 \
            /usr/bin/python3 -u "$2" "${args[@]}" | tee "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAMPLE_ISOLATION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_AUTOSTART_ABSENT_PASS "$1/ordinary-baseline.log"
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_MANAGED_WORKSPACE_PROFILES_PASS "$1/ordinary-baseline.log"; fi
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_HISTORICAL_IMPORT_PASS "$1/ordinary-baseline.log"; fi
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_LIFECYCLE_PASS "$1/ordinary-baseline.log"; fi
          if [[ "${11}" == 1 ]]; then
            grep -qx PRODUCTBRAIN_ORDINARY_NATIVE_FIRST_ATTACHMENT_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_EVIDENCE_REFRESH_CANCEL_RETURN_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_FULL_PAGE_EXACT_READER_PASS "$1/ordinary-baseline.log"
            if [[ "$7" == 1 ]]; then
              grep -qx PRODUCTBRAIN_ORDINARY_OWNER_FIELD_NAMES_PASS "$1/ordinary-baseline.log"
            fi
          fi
          grep -qx PRODUCTBRAIN_ORDINARY_ARCHIVED_DECISION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_INVESTOR_PREVIEW_BOUNDARY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_APPROVED_DOCUMENT_EXPORT_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_HISTORICAL_BASELINE_PAIR_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_OTHER_SAVED_CASES_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_FIXED_CASE_MATRIX_PASS "$1/ordinary-baseline.log"
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_EXACT_READER_ERROR_RETURN_PASS "$1/ordinary-baseline.log"; fi
          grep -qx PRODUCTBRAIN_ORDINARY_FEATURE_APPROVED_RETRIEVAL_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRIVATE_WHAT_IF_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_UNSAVED_WHAT_IF_TRIAL_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RETAINED_PAGE_REFUSAL_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_HISTORICAL_CUTOFFS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SCOPED_TEMPORAL_HISTORY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_HISTORICAL_LINKED_CORRECTIONS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_HISTORICAL_CITATION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_BACKDATED_MEMO_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PACKET_CITATION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PACKET_DIFF_RETURN_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_DIFF_RAW_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CORRECTED_EVIDENCE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAME_NAME_EVIDENCE_DIRTY_RETURN_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_DIFF_CORRECTION_PREVIEW_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CORRECTION_ROUTE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_OVERVIEW_OWNER_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_OVERVIEW_REENTRY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_ATTENTION_DECISION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CORRECTION_DEFERRAL_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CORRECTION_REAWAKENING_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_GROUPED_OWNER_OBSERVATIONS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_EVIDENCE_LINEAGE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_CASE_UNDERSTANDING_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PAGINATION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_STALE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SCOPED_SEARCH_ACTIONS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENTS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_UNDERSTANDING_JOINED_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENT_SUPERSESSION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_STATEMENT_HISTORY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_MEASUREMENT_CONTEXT_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_MEASUREMENT_WATCH_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_FEATURE_MEMBERSHIP_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RELATIONSHIP_GRAPH_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RULE_BILLING_RELATIONSHIPS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_IMPACT_BASIS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CLAIM_CONFLICT_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_FEATURE_NO_REPORTS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_STALE_PARALLEL_REVIEW_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_OWNER_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RETAINED_DISCOVERY_UI_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RETAINED_SOURCE_REENTRY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_KEPT_EVIDENCE_SEARCH_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_KEPT_CONTEXT_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RENAME_RECOVERY_PASS "$1/ordinary-baseline.log"
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_STABLE_CASE_EDIT_PASS "$1/ordinary-baseline.log"; fi
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_COLD_DRAFT_CONFLICT_PASS "$1/ordinary-baseline.log"; fi
          if [[ "${13}" != 1 ]]; then grep -qx PRODUCTBRAIN_ORDINARY_STABLE_HISTORICAL_VERSION_PASS "$1/ordinary-baseline.log"; fi
          grep -qx PRODUCTBRAIN_ORDINARY_UNSAVED_DRAFT_FILE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_CASE_ALIAS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRODUCT_BROWSE_FOCUS_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAVED_CASE_BROWSE_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_INVESTIGATION_PREVIEW_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PENDING_INVESTIGATION_RECOVERY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_INVESTIGATION_DRAIN_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRIVATE_INVESTIGATION_EXPORT_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SINGLE_CASE_EVIDENCE_TRANSFER_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_DRAFT_OVERVIEW_RETURN_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_READ_FIRST_UNSAVED_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_RECOVERY_CONFIGURATION_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_BACKUP_RECOVERY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAVED_CASE_REENTRY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PRIVATE_ARTIFACT_ROLES_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_ORDINARY_PASTED_PROPOSAL_REVIEW_PASS "$1/ordinary-baseline.log"
          grep -qx PRODUCTBRAIN_NATIVE_DRAFT_ADOPTION_PASS "$1/ordinary-baseline.log"
          if [[ "$chain" == 1 ]]; then
            grep -qx PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_CODEX_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_PROJECT_SKILL_SETUP_PASS "$1/ordinary-baseline.log"
          fi
          if [[ "$9" == 1 ]]; then
            grep -qx PRODUCTBRAIN_ORDINARY_IMPLEMENTATION_PACKET_CODEX_BUILD_PASS "$1/ordinary-baseline.log"
          fi
          if [[ "$7" == 1 ]]; then
            grep -qx PRODUCTBRAIN_ORDINARY_BUILD_MISMATCH_REVIEW_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_REVIEWED_CHECK_CONTRACTS_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_SERIALIZER_RECOVERY_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_BUILD_REPAIR_BRIEF_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_MISSING_BILLING_PROOF_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_BUILD_PAIR_COMPARISON_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_LOCAL_BUILD_FINDING_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_FROZEN_PILOT_PROOF_PASS "$1/ordinary-baseline.log"
            grep -qx PRODUCTBRAIN_ORDINARY_BUILD_RECEIPTS_PASS "$1/ordinary-baseline.log"
            if [[ "$chain" == 1 ]]; then
              grep -qx PRODUCTBRAIN_ORDINARY_DIFF_HISTORY_CODEX_BUILD_PASS "$1/ordinary-baseline.log"
            fi
          fi
        else
          env TMPDIR="$1" PB_ORDINARY_GUI_SMOKE=1 LC_ALL=C.UTF-8 GTK_MODULES=atk-bridge NO_AT_BRIDGE=0 \
            /usr/bin/python3 -u "$2" "${args[@]}" | tee "$1/ordinary-sample.log"
          grep -qx PRODUCTBRAIN_ORDINARY_SAMPLE_ISOLATION_PASS "$1/ordinary-sample.log"
          grep -qx PRODUCTBRAIN_ORDINARY_AUTOSTART_ABSENT_PASS "$1/ordinary-sample.log"
        fi
      ' -- "$work/tmp" "$driver" "$executable" "$baseline_engine" "$same_profile_codex" "${GITHUB_ACTIONS:-}" "$build_chain" "$capture_dir" "$packet_chain" "$parent_net" "$first_attach" "$mode" "${early_shard:-0}"
)
}

smoke_draft() {
set -euo pipefail
# Isolate the no-marker denial sweep from the read-only fixtures, so a cold
# rollback compile cannot consume the shared deadline. Each still runs against
# the same installed package, offline in its own fresh profile. Keep the
# individual process watchdogs unchanged.
local phase="${1:?expected denials-only, readonly-cases-only or draft-only}"
local draft_timeout=155
case "$phase" in
  denials-only) draft_timeout=65 ;;
  readonly-cases-only) draft_timeout=110 ;;
  draft-only) if [[ -n "${PB_CODEX_FIXTURE_EXE:-}" ]]; then draft_timeout=270; fi ;;
  *) return 2 ;;
esac
work="$RUNNER_TEMP/PB $phase"
mkdir -p "$work"/{home,cache,data,config,run,tmp}
chmod 700 "$work/run"
executable="$(command -v productbrain)"
driver="$PWD/scripts/smoke_linux_draft.py"
python_bin="$(command -v python)"
(
  cd "$work"
  timeout "${draft_timeout}s" sudo unshare --net -- sudo -u "$USER" env \
    HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
    XDG_CACHE_HOME="$work/cache" XDG_DATA_HOME="$work/data" \
    XDG_CONFIG_HOME="$work/config" TMPDIR=/tmp \
    dbus-run-session -- xvfb-run -a -n 399 -e /dev/stderr -- \
      env TMPDIR="$work/tmp" PB_CODEX_FIXTURE_EXE="${PB_CODEX_FIXTURE_EXE:-}" "$python_bin" -u "$driver" "$executable" "--$phase"
)
}

build_baseline() {
git fetch --no-tags --depth=1 origin "$PRECEDING"
test "$(git rev-parse FETCH_HEAD)" = "$PRECEDING"
git worktree add --detach "$root/preceding-source" "$PRECEDING"
(
  cd "$root/preceding-source"
  python scripts/package_linux_engine.py
  cd desktop
  npm ci --prefer-offline
  npm run tauri -- build --bundles deb -- --locked
)
mapfile -d '' originals < <(find "$root/preceding-source/desktop/src-tauri/target" -type f -path '*/bundle/deb/*.deb' -print0)
[[ "${#originals[@]}" == 1 ]]
original="${originals[0]}"
test -s "$original"
sha256sum "$original"
# Rehearsal-only Debian revision orders the unchanged predecessor
# payload before the candidate; no product version or tag is moved.
dpkg-deb -R "$original" "$root/baseline-tree"
sed -i 's/^Version: .*/Version: 0.0.3~prb013.1/' "$root/baseline-tree/DEBIAN/control"
dpkg-deb --root-owner-group -b "$root/baseline-tree" "$root/baseline.deb"
}

rehearse() {
local installer_result=0
python scripts/rehearse_linux_install.py "$root/baseline.deb" "$root/candidate.deb" "$root/profile" | tee "$root/installer-rehearsal.log" || installer_result=$?
if [[ "$installer_result" != 0 && "$installer_result" != 23 ]]; then
  return "$installer_result"
fi
grep -qx PRODUCTBRAIN_INSTALLED_LOW_DISK_WORKSPACE_PRESERVED_PASS "$root/installer-rehearsal.log"
if [[ "${PB_ORDINARY_BASELINE_GUI_SMOKE:-0}" == 1 ]]; then
  if [[ "$installer_result" == 23 ]]; then
    grep -Fxq 'FAIL: Required ordinary draft-adapter proof was not staged.' "$root/installer-rehearsal.log"
    ! grep -qx PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS "$root/installer-rehearsal.log"
  else
    grep -qx PRODUCTBRAIN_INSTALLED_DRAFT_ADAPTER_REVERT_PASS "$root/installer-rehearsal.log"
  fi
fi
# Wrong-architecture rejection uses a metadata-only package copy.
dpkg-deb -R "$root/candidate.deb" "$root/wrong-arch-tree"
sed -i 's/^Architecture: .*/Architecture: arm64/' "$root/wrong-arch-tree/DEBIAN/control"
dpkg-deb --root-owner-group -b "$root/wrong-arch-tree" "$root/wrong-arch.deb"
if LC_ALL=C sudo dpkg --no-act -i "$root/wrong-arch.deb" > "$root/arch.log" 2>&1; then
  echo "Unsupported architecture unexpectedly accepted"; exit 1
fi
grep -F "does not match system" "$root/arch.log"
# The sparse isolated package root has no system WebView. No files
# are changed on the runner's installed package database.
empty="$root/empty-package-root"
mkdir -p "$empty/var/lib/dpkg"
touch "$empty/var/lib/dpkg/status"
sudo dpkg --root="$empty" --force-script-chrootless --log="$empty/var/lib/dpkg/dpkg.log" --unpack "$root/candidate.deb"
if LC_ALL=C sudo dpkg --root="$empty" --configure "$(dpkg-deb -f "$root/candidate.deb" Package)" > "$root/webview.log" 2>&1; then
  echo "Missing WebView unexpectedly accepted"; exit 1
fi
grep -E 'libwebkit2gtk-4.1.*(not installed|is not configured)' "$root/webview.log"
return "$installer_result"
}

# Eligible hosted develop jobs use independent GUI lanes. Each keeps its
# existing hard timeout; exit cleanup waits rather than orphaning a
# privileged timeout/Xvfb wrapper by killing its shell.
declare -A gui_pids=() gui_results=()
gui_progress_pid=""
start_gui_lane() {
  local mode="$1" display_start="$2"
  ( time smoke_ordinary_gui "$mode" "$display_start" ) >"$root/gui-$mode.log" 2>&1 &
  gui_pids[$mode]=$!
  # Begin passive fixed progress from the first actual lane, not only when
  # the other lanes join later. Existing parent-death/reap guard retained.
  if [[ "${PB_NATIVE_PROFILE:-0}" == 1 && -z "$gui_progress_pid" ]]; then
    local progress_parent="$BASHPID"
    /usr/bin/python3 -u scripts/smoke_linux_progress.py "$root" "$progress_parent" &
    gui_progress_pid=$!
  fi
}

join_gui_lanes() {
  local mode progress_parent="$BASHPID" candidate
  # Optional non-gating live diagnostics only, for already started lanes.
  # Passive child has no descendants, a parent-death guard and explicit reap.
  if [[ "${PB_NATIVE_PROFILE:-0}" == 1 && -z "$gui_progress_pid" ]] &&
      [[ -v 'gui_pids[ordinary]' || -v 'gui_pids[legacy]' || -v 'gui_pids[discovery]' ]]; then
    /usr/bin/python3 -u scripts/smoke_linux_progress.py "$root" "$progress_parent" &
    gui_progress_pid=$!
  fi
  for mode in ordinary legacy discovery early; do
    [[ -v 'gui_pids[$mode]' ]] || continue
    gui_results[$mode]=0
    wait "${gui_pids[$mode]}" || gui_results[$mode]=$?
    unset 'gui_pids[$mode]'
  done
  if [[ -n "$gui_progress_pid" ]]; then
    # Only signal our still-running shell job, then reap its exact status.
    for candidate in $(jobs -pr); do
      if [[ "$candidate" == "$gui_progress_pid" ]]; then
        kill "$gui_progress_pid" 2>/dev/null || true
        break
      fi
    done
    wait "$gui_progress_pid" 2>/dev/null || true
    gui_progress_pid=""
  fi
}

approval_status=0
ordinary_status=0
parallel_gui=0
early_shard=0
if [[ "${PB_PARALLEL_GUI_REQUESTED:-0}" != 1 ]]; then
  echo 'Native GUI lanes: sequential (not an eligible develop workflow).'
elif [[ ! ( "${GITHUB_EVENT_NAME:-}" == push && "${GITHUB_REF:-}" == refs/heads/develop ) &&
        ! ( "${GITHUB_EVENT_NAME:-}" == pull_request && "${GITHUB_BASE_REF:-}" == develop &&
            ( "${GITHUB_HEAD_REF:-}" == chore/qualify-parallel-native ||
              "${GITHUB_HEAD_REF:-}" == feat/pcr001-rename-audience ||
              "${GITHUB_HEAD_REF:-}" == feat/ordinary-full-page-reader ||
              "${GITHUB_HEAD_REF:-}" == feat/ordinary-product-understanding ||
              "${GITHUB_HEAD_REF:-}" == test/product-impact-full75 ||
              "${GITHUB_HEAD_REF:-}" == test/purpose-goal-history-after69 ||
              "${GITHUB_HEAD_REF:-}" == test/relationship-on-actual87 ||
              "${GITHUB_HEAD_REF:-}" == feat/ordinary-retained-pagination ||
              "${GITHUB_HEAD_REF:-}" == test/product-diff-repaired63 ||
              "${GITHUB_HEAD_REF:-}" == feat/ordinary-linked-local-watch ||
              "${GITHUB_HEAD_REF:-}" == feat/ordinary-measurement-watch ||
              "${GITHUB_HEAD_REF:-}" == test/correction-routing-full72 ) ) ]]; then
  echo 'Native GUI lanes: sequential (unexpected event or ref).'
elif [[ "${PB_ORDINARY_GUI_SMOKE:-0}" != 1 || "${PB_ORDINARY_BASELINE_GUI_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_LEGACY_ARCHIVE_PICKER_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_DISCOVERY_PICKER_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_BUILD_CHAIN_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE:-0}" != 1 ||
        "${PB_ORDINARY_NATIVE_FIRST_ATTACHMENT_SMOKE:-0}" != 1 ]]; then
  # An opted-in rollout must still prove all three lanes; fail after the
  # other gated checks and rollback rather than treating a missing lane
  # as a successful sequential run.
  echo 'Native GUI lanes: sequential; required rollout proof lane missing.'
  approval_status=1
elif [[ "$(nproc)" -lt 4 ]]; then
  echo 'Native GUI lanes: sequential (fewer than four available CPUs; all required checks still run).'
else
  parallel_gui=1
  # Private reviewed opt-in only; no nested namespace, no copy of authority.
  if [[ "${PB_ORDINARY_EARLY_SHARD_REVIEWED:-0}" == 1 ]]; then early_shard=1; fi
fi

# Start the pinned rollback package while the current package is exercised.
# This job never runs more than one package-manager installation at a time.
printf 'Timing: installed checks and baseline build started at %s\n' "$(date -u +%FT%TZ)"
(
  set -euo pipefail
  # The exact pinned build is already independent; give the long lived
  # installed GUI and the short qualification processes scheduling priority.
  if [[ "$parallel_gui" == 1 ]]; then
    renice -n 5 -p "$BASHPID" >/dev/null || echo "Pinned build priority unchanged."
  fi
  time build_baseline
) >"$root/baseline-build.log" 2>&1 &
baseline_pid=$!
# On a smoke failure reap the baseline job before handing back the runner.
on_early_failure() {
  # Do not orphan a real Xvfb/timeout process or lose its qualification log.
  join_gui_lanes
  for mode in ordinary legacy discovery early; do
    if [[ -f "$root/gui-$mode.log" ]]; then
      printf '::group::Parallel installed GUI %s (exit %s)\n' "$mode" "${gui_results[$mode]:-not-started}"
      cat "$root/gui-$mode.log"
      printf '::endgroup::\n'
    fi
  done
  kill "$baseline_pid" 2>/dev/null || true
  wait "$baseline_pid" 2>/dev/null || true
  cat "$root/baseline-build.log"
}
trap on_early_failure EXIT

printf '::group::Installed offline first launch\n'
time smoke_first_launch
# The early GUI consumes the packaged engine discovered from the installed
# Debian package. Resolve it after installation and before either GUI lane
# or owner qualification, rather than only before the latter.
approval_engines=()
if [[ "${PB_ORDINARY_GUI_SMOKE:-0}" == 1 ]]; then
  mapfile -t approval_engines < <(dpkg -L product-brain | grep '/productbrain-engine$')
fi
# The application is now installed and launch/identity qualified. All later
# short checks use separate private profiles, bus/network namespaces and a
# distinct Xvfb display range. Start the longest ordinary lane now; it does
# not consume their persisted data or results. Do not start a second copy.
if [[ "$parallel_gui" == 1 ]]; then
  printf 'Timing: early ordinary native GUI started at %s\n' "$(date -u +%FT%TZ)"
  start_gui_lane ordinary 99
fi
printf '::endgroup::\n::group::Installed workspace ownership and recovery\n'
time smoke_workspace
printf '::endgroup::\n::group::Installed unmarked fixture denials\n'
time smoke_draft denials-only
printf '::endgroup::\n::group::Installed read-only UI fixtures\n'
time smoke_draft readonly-cases-only
printf '::endgroup::\n::group::Installed cumulative draft and agent checks\n'
time smoke_draft draft-only
printf '::endgroup::\n::group::Installed full workspace replay\n'
time smoke_qualification
printf '::endgroup::\n'

if [[ ( "${PB_ORDINARY_CODEX_CHAIN_SMOKE:-0}" == 1 || "${PB_ORDINARY_BUILD_CHAIN_SMOKE:-0}" == 1 || "${PB_ORDINARY_CODEX_PACKET_CHAIN_SMOKE:-0}" == 1 ) &&
      "${PB_ORDINARY_GUI_SMOKE:-0}" != 1 ]]; then
  echo 'Hosted receipt chains require the ordinary installed GUI gate.' >&2
  exit 1
fi
if [[ "${PB_ORDINARY_GUI_SMOKE:-0}" == 1 ]]; then
  printf '::group::Installed owner approval socket qualification (disposable, no agent grant)\n'
  if [[ "${#approval_engines[@]}" == 1 && -x "${approval_engines[0]}" ]]; then
    timeout --kill-after=4s 45s sudo unshare --net -- sudo -u "$USER" env \
      "PB_APPROVAL_PACKAGED_ENGINE=${approval_engines[0]}" PYTHONDONTWRITEBYTECODE=1 \
      "$(command -v python)" -m unittest discover -s tests -p test_approval_owner_ipc.py || approval_status=$?
    connector_status=0
    timeout --kill-after=4s 115s sudo unshare --net -- sudo -u "$USER" env \
      "PB_APPROVAL_PACKAGED_ENGINE=${approval_engines[0]}" PYTHONDONTWRITEBYTECODE=1 \
      "$(command -v python)" -m unittest discover -s tests -p test_local_connector_owner.py | tee "$root/installed-local-connector.log" || connector_status=$?
    if ! grep -qx PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_REVOKE_OWNER_PASS "$root/installed-local-connector.log" ||
       ! grep -qx PRODUCTBRAIN_INSTALLED_LOCAL_CONNECTOR_EXPIRY_OWNER_PASS "$root/installed-local-connector.log"; then connector_status=1; fi
    if [[ "$connector_status" != 0 ]]; then approval_status=1; fi
    printf '::group::Installed offline recovery and competing writers
'
    recovery_status=0
    timeout --kill-after=4s 95s sudo unshare --net -- sudo -u "$USER" env \
      "PB_APPROVAL_PACKAGED_ENGINE=${approval_engines[0]}" "PB_RECOVERY_PACKAGED_ENGINE=${approval_engines[0]}" PYTHONDONTWRITEBYTECODE=1 \
      "$(command -v python)" -m unittest discover -s tests -p test_workspace_recovery.py | tee "$root/installed-recovery.log" || recovery_status=$?
    if ! grep -qx PRODUCTBRAIN_INSTALLED_RECOVERY_TWO_WRITERS_PASS "$root/installed-recovery.log" ||
       ! grep -qx PRODUCTBRAIN_INSTALLED_RECOVERY_CONFIGURATION_PASS "$root/installed-recovery.log"; then recovery_status=1; fi
    printf '::endgroup::
'
    if [[ "$recovery_status" != 0 ]]; then approval_status=1; fi
  else
    echo 'Exact installed approval engine not found.' >&2
    approval_status=1
  fi
  printf '::endgroup::\n'
fi

legacy_status=0
discovery_status=0
if [[ "$parallel_gui" == 1 ]]; then
  printf 'Timing: parallel native GUI lanes started at %s\n' "$(date -u +%FT%TZ)"
  # The ordinary lane is already running on its isolated profile.
  [[ -v 'gui_pids[ordinary]' ]]
  start_gui_lane legacy 199
  start_gui_lane discovery 299
  if [[ "$early_shard" == 1 ]]; then start_gui_lane early 499; fi
  join_gui_lanes
  if [[ "$early_shard" == 1 ]]; then
    # Emit each original marker exactly once in the existing authoritative
    # ordinary log. No separate duplicate upload/print of the shard log.
    cat "$root/gui-early.log" >> "$root/gui-ordinary.log"
    if [[ "${gui_results[early]}" != 0 ]]; then
      # Distinguish a second failure from the sole known serializer policy.
      printf 'FAIL: independent early GUI shard exit %s\n' "${gui_results[early]}" >> "$root/gui-ordinary.log"
      gui_results[ordinary]=1
    fi
  fi
  printf 'Timing: parallel native GUI lanes joined at %s\n' "$(date -u +%FT%TZ)"
  for mode in ordinary legacy discovery; do
    printf '::group::Parallel installed GUI %s (exit %s)\n' "$mode" "${gui_results[$mode]}"
    cat "$root/gui-$mode.log"
    printf '::endgroup::\n'
  done
  ordinary_status="${gui_results[ordinary]}"
  legacy_status="${gui_results[legacy]}"
  discovery_status="${gui_results[discovery]}"
else
  if [[ "${PB_ORDINARY_GUI_SMOKE:-0}" == 1 ]]; then
    printf '::group::Optional ordinary installed GUI qualification\n'
    time smoke_ordinary_gui || ordinary_status=$?
    if [[ "$ordinary_status" == 77 ]]; then
      echo '::warning::Ordinary GUI qualification unverified: required managed X11 or AT-SPI capability is absent.'
    fi
    printf '::endgroup::\n'
  fi

  if [[ "${PB_ORDINARY_LEGACY_ARCHIVE_PICKER_SMOKE:-0}" == 1 ]]; then
    test "${GITHUB_ACTIONS:-}" = true
    printf '::group::Ordinary installed sealed archive picker qualification\n'
    time smoke_ordinary_gui legacy || legacy_status=$?
    printf '::endgroup::\n'
  fi

  if [[ "${PB_ORDINARY_DISCOVERY_PICKER_SMOKE:-0}" == 1 ]]; then
    test "${GITHUB_ACTIONS:-}" = true
    printf '::group::Ordinary installed GTK discovery picker qualification\n'
    time smoke_ordinary_gui discovery || discovery_status=$?
    printf '::endgroup::\n'
  fi

fi

baseline_status=0
wait "$baseline_pid" || baseline_status=$?
trap - EXIT
printf '::group::Pinned rollback package build\n'
cat "$root/baseline-build.log"
printf '::endgroup::\n'
test "$baseline_status" -eq 0
printf '::group::Upgrade, uninstall, rollback, wrong architecture and missing WebView\n'
time rehearse
printf '::endgroup::\n'

# The known isolated serializer AX observation failure is not a package
# failure. Qualify only the already-built/installed exact package for a
# separate disposable diagnostic; preserve the mandatory failure result.
if [[ "$parallel_gui" == 1 && ( "$early_shard" == 0 || "${gui_results[early]:-1}" == 0 ) && "$ordinary_status" == 1 && "$approval_status" == 0 && "$legacy_status" == 0 && "$discovery_status" == 0 &&
      "${GITHUB_EVENT_NAME:-}" == pull_request && "${GITHUB_BASE_REF:-}" == develop && "${GITHUB_HEAD_REF:-}" == feat/ordinary-product-understanding &&
      -n "${GITHUB_OUTPUT:-}" ]]; then
  if python scripts/b1_guest_suspend/optional_artifact_admission.py "$root" scripts/smoke_linux_marker_registry.json "$candidate_hash" "$generated_engine" "$generated_hash" "${candidates[0]}"; then
    printf 'optional_artifact_ready=1\noptional_package_sha=%s\noptional_engine_sha=%s\n' "$candidate_hash" "$generated_hash" >> "$GITHUB_OUTPUT"
  fi
fi

# Preserve the core rollback evidence even if this opt-in experiment fails.
if [[ "$ordinary_status" != 0 && ( "$ordinary_status" != 77 || "${PB_ORDINARY_BASELINE_GUI_SMOKE:-0}" == 1 ) ]]; then
  exit "$ordinary_status"
fi

# Owner approval requires an exact packaged round trip when requested.
test "$approval_status" -eq 0

# An opted-in native picker witness is required.
test "$legacy_status" -eq 0
# An opted-in native picker witness is required, never a skipped pass.
test "$discovery_status" -eq 0

# Export exact retained identities only after the original complete installed
# and rollback gates. This is optional diagnostic admission, not a new
# reason to reject or pass the mandatory gate.
if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
      "${GITHUB_BASE_REF:-}" == develop && "${GITHUB_HEAD_REF:-}" == feat/ordinary-product-understanding &&
      "$ordinary_status" == 0 && "$approval_status" == 0 && "$legacy_status" == 0 && "$discovery_status" == 0 &&
      -n "${GITHUB_OUTPUT:-}" ]]; then
  if [[ "$candidate_hash" =~ ^[0-9a-f]{64}$ && "$generated_hash" =~ ^[0-9a-f]{64}$ ]] &&
     test "$(sha256sum "$root/candidate.deb" | cut -d' ' -f1)" = "$candidate_hash" &&
     test "$(sha256sum "$generated_engine" | cut -d' ' -f1)" = "$generated_hash"; then
    printf 'optional_package_sha=%s\noptional_engine_sha=%s\n' "$candidate_hash" "$generated_hash" >> "$GITHUB_OUTPUT" ||
      echo '::warning::Optional exact retained artifact identity output unavailable.'
  else
    echo '::warning::Optional exact retained artifact identities held.'
  fi
fi
