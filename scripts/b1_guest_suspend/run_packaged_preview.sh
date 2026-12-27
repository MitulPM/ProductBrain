#!/usr/bin/env bash
# Optional, same-native-job, after completed installed and rollback checks.
# Never called on merged develop, a fork, or a physical owner computer.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${GITHUB_EVENT_NAME:-}" == pull_request && "${GITHUB_REPOSITORY:-}" == MitulPM/ProductBrain ]]
[[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]
# Independent exact same-repository draft authorization check before any
# optional acquisition, including the public ancestry lookup below.
python3 -I - <<'PY'
import json,os
from pathlib import Path
row=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text());pr=row['pull_request']
if not (pr['draft'] is True and row['repository']['private'] is False and
        pr['base']['ref']=='develop' and pr['head']['ref']=='feat/ordinary-product-understanding' and
        pr['head']['repo']['full_name']==row['repository']['full_name']=='MitulPM/ProductBrain'):
    raise SystemExit("wrong optional packaged guest draft")
PY
now=$(cut -d. -f1 /proc/uptime)
start=${PB_NATIVE_JOB_START_SECONDS:-}
cap=${PB_PACKAGED_GUEST_CAP_SECONDS:-840}
# The workflow caps the entire subprocess, including setup and cleanup. Keep
# four minutes and the five-second kill grace free under the original job cap.
# A minimum ten-minute diagnostic window avoids knowingly futile acquisition.
if [[ ! "$start" =~ ^[0-9]+$ || ! "$now" =~ ^[0-9]+$ || ! "$cap" =~ ^[0-9]+$ ]] ||     (( now < start || cap < 600 || cap > 840 || now-start+cap+245 > 64*60 )); then
  echo 'state=held_budget' >> "$GITHUB_OUTPUT"
  echo '::notice::Optional packaged guest held: insufficient bounded diagnostic time within the 64-minute native job budget (or start clock unavailable).'
  exit 0
fi
printf 'Optional packaged guest admitted with %s seconds; 245-second job reserve retained.\n' "$cap"
# Mandatory gate already built, installed and rolled back this artifact. No
# package acquisition, local build, upload or release of ProductBrain here.
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
test -s "$RUNNER_TEMP/prb013-install/candidate.deb"
test -s desktop/src-tauri/generated/productbrain-engine
# On the sole admitted known mandatory serializer observation failure, verify
# the exact retained package and engine hashes again before acquisition.
if [[ "${PB_OPTIONAL_MANDATORY_OUTCOME:-}" == failure ]]; then
  [[ "${PB_OPTIONAL_PACKAGE_SHA:-}" =~ ^[0-9a-f]{64}$ && "${PB_OPTIONAL_ENGINE_SHA:-}" =~ ^[0-9a-f]{64}$ ]]
  [[ "$(sha256sum "$RUNNER_TEMP/prb013-install/candidate.deb" | cut -d' ' -f1)" == "$PB_OPTIONAL_PACKAGE_SHA" ]]
  [[ "$(sha256sum desktop/src-tauri/generated/productbrain-engine | cut -d' ' -f1)" == "$PB_OPTIONAL_ENGINE_SHA" ]]
  echo 'Optional packaged diagnostic only: mandatory_gate_failed=true'
fi
# Existing shallow native checkout remains unchanged for mandatory work. Only
# deepen this exact public commit if the independently qualified source head
# is missing. No credential store, token, extra header, checkout or ref move.
reviewed=6a9d429ebf8699477213ab4d1796a44f2bc6bd7f
if ! git merge-base --is-ancestor "$reviewed" HEAD; then
  GIT_TERMINAL_PROMPT=0 timeout --kill-after=3s 35s git -c credential.helper= -c http.extraHeader= \
    fetch --no-tags --deepen=16 https://github.com/MitulPM/ProductBrain.git "$GITHUB_SHA"
fi
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
git merge-base --is-ancestor "$reviewed" HEAD
[[ "$(git rev-parse "$reviewed^{tree}")" == a4ec2b38410eba2e285e90e56cc5a266230b8283 ]]
# Stock Ubuntu-only prerequisite acquisition, same signed archive, isolated
# APT lists and exact candidate versions as the passing source guest lane.
key=/usr/share/keyrings/ubuntu-archive-keyring.gpg
test -f "$key" && test ! -L "$key" && test "$(stat -c %u "$key")" = 0
private=$(mktemp -d "$RUNNER_TEMP/pb-packaged-guest-apt.XXXXXX")
log=$(mktemp "$RUNNER_TEMP/pb-packaged-guest-log.XXXXXX")
trap 'sudo rm -rf -- "$private"; rm -f -- "$log"' EXIT
chmod 755 "$private"
mkdir -m 755 "$private/lists"
printf '%s\n' \
  'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble main universe' \
  'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble-updates main universe' \
  'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://security.ubuntu.com/ubuntu noble-security main universe' > "$private/ubuntu.list"
chmod 644 "$private/ubuntu.list"
options=(-o "Dir::Etc::sourcelist=$private/ubuntu.list" -o Dir::Etc::sourceparts=- \
  -o "Dir::State::lists=$private/lists" -o Acquire::Retries=0 \
  -o Acquire::AllowInsecureRepositories=false -o APT::Get::AllowUnauthenticated=false)
timeout --kill-after=5s 100s sudo apt-get "${options[@]}" -o APT::Update::Error-Mode=any update
packages=(qemu-system-x86 qemu-utils cloud-image-utils ubuntu-cloudimage-keyring genisoimage)
exact=()
for name in "${packages[@]}"; do
  candidate=$(apt-cache "${options[@]}" policy "$name" | awk '$1=="Candidate:" {print $2}')
  [[ "$candidate" =~ ^[0-9][A-Za-z0-9.+:~-]*$ ]]
  exact+=("$name=$candidate")
done
timeout --kill-after=5s 155s sudo apt-get "${options[@]}" install -y --no-install-recommends --no-remove --no-upgrade "${exact[@]}"
dpkg-query -W "${packages[@]}"
# Host code performs signed image, exact local package, readonly ISO and strict
# real packaged guest proof. No private broker control in this optional run.
PB_B1_PACKAGED_SUSPEND_REVIEWED=1 PB_B1_BROKER_CONTROL=0 \
  timeout --kill-after=5s 9m python3 scripts/b1_guest_suspend/host.py | tee "$log"
# A successful process alone is insufficient. Require the one exact strict
# source and packaged proof from the same cycle and exact installed candidate.
python3 -I - "$log" <<'PY'
import json,os,sys
from pathlib import Path
rows=[]
for line in Path(sys.argv[1]).read_text().splitlines():
    if line.startswith('{'):rows.append(json.loads(line))
source=[r for r in rows if r.get('qualification')=='real_guest_S3_combined_cycle_source_fixture_only']
packaged=[r for r in rows if r.get('qualification')=='real_guest_S3_packaged_owner_fixture_only']
assert len(source)==len(packaged)==1
s,p=source[0],packaged[0]
assert s['candidate']==p['candidate']==p['package']['candidate']==os.environ['GITHUB_SHA']
assert s['fixture']['cycle_id']==p['proof']['cycle_id']
assert p['manifest_sha256']==p['proof']['manifest_sha256'] and p['package']['engine_sha256']==p['proof']['engine_sha256']
assert set(p['proof'])=={'cycle_id','manifest_sha256','engine_sha256','same_owner','before_ack','expired_worker_denied','fresh_fence','one_effect_per_job','cold_replay','ordinary_denied','cleanup_complete'}
assert all(v is True for k,v in p['proof'].items() if k not in {'cycle_id','manifest_sha256','engine_sha256'})
PY
echo 'state=passed' >> "$GITHUB_OUTPUT"
