#!/usr/bin/env bash
# Hosted same-repository mirror canary; never used in the normal push lane.
set -euo pipefail

packages=(libwebkit2gtk-4.1-dev libxdo-dev libssl-dev libayatana-appindicator3-dev
  librsvg2-dev xvfb xauth dbus-x11 python3-pyatspi xdotool openbox x11-utils bubblewrap)
options=(-o Acquire::http::Timeout=12 -o Acquire::https::Timeout=12
  -o Acquire::Retries=1 -o Acquire::Languages=none -o APT::Update::Error-Mode=any
  -o Acquire::AllowInsecureRepositories=false -o Acquire::AllowDowngradeToInsecureRepositories=false
  -o APT::Get::AllowUnauthenticated=false)

download_prerequisites() {
  # Timeouts touch only signed metadata and download-only archives, not dpkg.
  sudo timeout --kill-after=5s "$1" apt-get "${options[@]}" update &&
    sudo timeout --kill-after=5s "$2" apt-get "${options[@]}" -y --download-only --no-install-recommends install "${packages[@]}"
}

primary_acquisition() {
  if [[ "$1" == --controlled-primary-unavailable ]]; then
    printf 'APT canary: CONTROLLED primary acquisition skipped (simulated unavailability, NOT an observed mirror outage) at %s\n' "$(date -u +%FT%TZ)"
    return 75
  fi
  printf 'APT canary: trying configured Ubuntu mirror at %s\n' "$(date -u +%FT%TZ)"
  download_prerequisites 90s 125s
}

rewrite_mirror() {
  sudo python3 "$(dirname "${BASH_SOURCE[0]}")/rewrite_linux_apt_mirror.py"
}

fallback_download() {
  local log status=0 index_count package_count
  log=$(mktemp)
  # Keep arbitrary third-party URLs and source error text out of public CI
  # logs. Only fixed categories and exact official-archive proof counts.
  download_prerequisites 125s 175s >"$log" 2>&1 || status=$?
  index_count=$(grep -Ec '^Get:[0-9]+ https?://archive\.ubuntu\.com/ubuntu/? .*InRelease' "$log" || true)
  package_count=$(grep -Ec '^Get:[0-9]+ https?://archive\.ubuntu\.com/ubuntu/? [^ ]+ (amd64|all) [a-z0-9][a-z0-9.+-]* (amd64|all) [^ ]+ \[[^]]+\]' "$log" || true)
  printf 'APT official acquisition: status=%s, signed-index downloads=%s, package downloads=%s\n' "$status" "$index_count" "$package_count"
  rm -f "$log"
  if [[ "$status" != 0 || "$index_count" == 0 || "$package_count" == 0 ]]; then
    printf 'APT canary: no complete observed official archive acquisition; remains unverified.\n' >&2
    return 1
  fi
}

install_prerequisites() {
  printf 'APT canary: verified downloads complete; installing without downloads at %s\n' "$(date -u +%FT%TZ)"
  sudo apt-get "${options[@]}" -y --no-download --no-install-recommends install "${packages[@]}" || return 1
  local package
  for package in "${packages[@]}"; do
    [[ "$(dpkg-query -W -f='${db:Status-Abbrev}' "$package")" == 'ii ' ]] || return 1
  done
}

run_acquisition() {
  local status acquisition_mode
  if primary_acquisition "$1"; then
    [[ "$1" != --controlled-primary-unavailable ]] || return 1
    install_prerequisites
    return
  else
    status=$?
  fi
  if [[ "$1" == --controlled-primary-unavailable ]]; then
    [[ "$status" == 75 ]] || return 1
  else
    printf 'APT canary: primary acquisition returned %s; no package installation attempted.\n' "$status"
  fi
  acquisition_mode=$(rewrite_mirror) || return 1
  case "$acquisition_mode" in
    rewritten) printf 'APT canary: exact Azure-to-official archive rewrite complete.\n' ;;
    configured) printf 'APT canary: official archive already configured; NO mirror rewrite or fallback demonstrated.\n' ;;
    *) return 1 ;;
  esac
  fallback_download || return 1
  install_prerequisites || return 1
  if [[ "$acquisition_mode" == rewritten ]]; then
    printf 'PRODUCTBRAIN_APT_SIGNED_OFFICIAL_FALLBACK_INSTALL_PASS\n'
  else
    printf 'PRODUCTBRAIN_APT_SIGNED_CONFIGURED_ARCHIVE_INSTALL_PASS\n'
  fi
}

main() {
  [[ "$#" == 1 && "$1" == --controlled-primary-unavailable ]]
  [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
     "${GITHUB_BASE_REF:-}" == develop && "${GITHUB_HEAD_REF:-}" == test/official-ubuntu-fallback &&
     "${PB_APT_MIRROR_CANARY:-}" == 1 ]]
  . /etc/os-release
  [[ "$ID" == ubuntu && "$VERSION_CODENAME" == noble && "$(dpkg --print-architecture)" == amd64 ]]
  run_acquisition "$1"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
