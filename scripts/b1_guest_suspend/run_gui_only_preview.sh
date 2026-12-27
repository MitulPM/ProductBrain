#!/usr/bin/env bash
# Future OPTIONAL same-native-job step. No invoking from workflow until reviewed.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${PB_B1_GUI_OFFLINE_PROVISION_REVIEWED:-}" == 1 && "${PB_OPTIONAL_MANDATORY_OUTCOME:-}" == success ]]
[[ "${PB_GUI_PRIOR_PACKAGED_OUTCOME:-}" == success && "${PB_GUI_PRIOR_PACKAGED_STATE:-}" == passed ]]
start=${PB_NATIVE_JOB_START_SECONDS:-}
now=$(cut -d. -f1 /proc/uptime)
if [[ ! "$start" =~ ^[0-9]+$ || ! "$now" =~ ^[0-9]+$ ]] || (( now < start )); then
  echo '{"state":"held_budget","qualifies_product":false}'
  exit 0
fi
cap=$((64*60-(now-start)-255))
if (( cap > 840 )); then cap=840; fi
if (( cap < 720 )); then
  echo '{"state":"held_budget","qualifies_product":false}'
  exit 0
fi
# Preserve 250s plus five-second process-group kill grace. No new build.
PB_GUI_ONLY_CAP_SECONDS="$cap" timeout --kill-after=5s "${cap}s" python3 scripts/b1_guest_suspend/gui_only_host.py
