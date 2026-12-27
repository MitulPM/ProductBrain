#!/usr/bin/env bash
# Future OPTIONAL same-native-job step. No invoking from workflow until reviewed.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${PB_B1_GUI_OFFLINE_PROVISION_REVIEWED:-}" == 1 && "${PB_OPTIONAL_MANDATORY_OUTCOME:-}" == success ]]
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
# Mandatory installed package identity is independent of optional S3 success.
[[ "${PB_OPTIONAL_PACKAGE_SHA:-}" =~ ^[0-9a-f]{64}$ && "${PB_OPTIONAL_ENGINE_SHA:-}" =~ ^[0-9a-f]{64}$ ]] || { echo '{"state":"held_artifact","qualifies_product":false}'; exit 1; }
# The preceding optional step may not have reached stock prerequisite setup.
# Never install a second set or substitute a different guest on this path.
for tool in qemu-system-x86_64 qemu-img cloud-localds genisoimage isoinfo gpgv curl apt-get apt-cache dpkg-deb; do
  command -v "$tool" >/dev/null || { echo '{"state":"held_prerequisites","qualifies_product":false}'; exit 0; }
done
for key in /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg /usr/share/keyrings/ubuntu-archive-keyring.gpg; do
  [[ -f "$key" && ! -L "$key" && "$(stat -c %u "$key")" == 0 ]] || { echo '{"state":"held_prerequisites","qualifies_product":false}'; exit 0; }
done
# Preserve 250s plus five-second process-group kill grace. No new build.
PB_GUI_ONLY_CAP_SECONDS="$cap" timeout --kill-after=5s "${cap}s" python3 scripts/b1_guest_suspend/gui_only_host.py
