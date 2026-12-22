#!/usr/bin/env bash
# Same-repository hosted canary; no default lane changes or source rewrite.
set -euo pipefail
[[ "$#" == 1 && "$1" == --controlled-alternative ]]
[[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
   "${GITHUB_BASE_REF:-}" == develop && "${GITHUB_HEAD_REF:-}" == test/official-ubuntu-fallback &&
   "${PB_APT_MIRROR_CANARY:-}" == 1 ]]
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_CODENAME" == noble && "$(dpkg --print-architecture)" == amd64 ]]
printf 'APT isolated alternative: configured mirror acquisition deliberately not attempted; no observed outage or source rewrite.\n'
sudo /usr/bin/python3 "$(dirname "${BASH_SOURCE[0]}")/qualify_linux_apt_isolated_archive.py" --controlled-alternative
