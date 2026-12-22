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
  local log
  log=$(mktemp)
  if ! download_prerequisites 125s 175s | tee "$log"; then
    rm -f "$log"
    return 1
  fi
  # Require an actual signed-index retrieval and archive package download
  # from the replacement host; cached-only success isn't fallback proof.
  if ! grep -Eq '^Get:[0-9]+ https?://archive\.ubuntu\.com/ubuntu/? .*InRelease' "$log" ||
     ! grep -Eq '^Get:[0-9]+ https?://archive\.ubuntu\.com/ubuntu/? [^ ]+ (amd64|all) [a-z0-9][a-z0-9.+-]* (amd64|all) [^ ]+ \[[^]]+\]' "$log"; then
    printf 'APT canary: no observed official archive metadata and package download; fallback remains unverified.\n' >&2
    rm -f "$log"
    return 1
  fi
  rm -f "$log"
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
  local status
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
  printf 'APT canary: retrying signed official Ubuntu archive at %s\n' "$(date -u +%FT%TZ)"
  rewrite_mirror || return 1
  fallback_download || return 1
  install_prerequisites || return 1
  printf 'PRODUCTBRAIN_APT_SIGNED_OFFICIAL_FALLBACK_INSTALL_PASS\n'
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
