#!/usr/bin/env bash
# Hosted same-repository mirror canary; never used in the normal push lane.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
   "${GITHUB_BASE_REF:-}" == develop && "${GITHUB_HEAD_REF:-}" == test/official-ubuntu-fallback ]]
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_CODENAME" == noble && "$(dpkg --print-architecture)" == amd64 ]]

packages=(libwebkit2gtk-4.1-dev libxdo-dev libssl-dev libayatana-appindicator3-dev
  librsvg2-dev xvfb xauth dbus-x11 python3-pyatspi xdotool openbox x11-utils bubblewrap)
options=(-o Acquire::http::Timeout=12 -o Acquire::https::Timeout=12
  -o Acquire::Retries=1 -o Acquire::Languages=none -o APT::Update::Error-Mode=any)

download_prerequisites() {
  # Timeouts touch only signed metadata and download-only archives, not dpkg.
  sudo timeout --kill-after=5s "$1" apt-get "${options[@]}" update &&
    sudo timeout --kill-after=5s "$2" apt-get "${options[@]}" -y       --download-only --no-install-recommends install "${packages[@]}"
}

printf 'APT canary: trying configured Ubuntu mirror at %s\n' "$(date -u +%FT%TZ)"
if ! download_prerequisites 90s 125s; then
  printf 'APT canary: mirror timed out or failed; retrying signed official Ubuntu archive at %s\n' "$(date -u +%FT%TZ)"
  sudo python3 - <<'PY'
# Only exact Azure Ubuntu URI tokens in the runner's standard Ubuntu sources
# are eligible. Keep suites (including security), signed-by and other settings
# unchanged; pre-existing security.ubuntu.com sources are never changed.
from pathlib import Path
import os
import re
import stat
import tempfile

azure = re.compile(rb"(?<!\S)(https?://)azure\.archive\.ubuntu\.com(/ubuntu/?)(?=[ \t\r\n]|$)")
changes = []
for path in (Path("/etc/apt/sources.list.d/ubuntu.sources"), Path("/etc/apt/sources.list")):
    if not path.exists():
        continue
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
            or info.st_mode & 0o022 or info.st_size > 65536):
        raise SystemExit("Unsafe Ubuntu source configuration; no fallback used.")
    before = path.read_bytes()
    lines = []
    for line in before.splitlines(keepends=True):
        active, comment, rest = line.partition(b"#")
        if active.lstrip().startswith((b"URIs:", b"deb ", b"deb-src ", b"deb\t", b"deb-src\t")):
            active = azure.sub(rb"\1archive.ubuntu.com\2", active)
        lines.append(active + comment + rest)
    after = b"".join(lines)
    if before != after:
        changes.append((path, info, after))
if not changes:
    raise SystemExit("No exact Azure Ubuntu archive URI found; no fallback used.")
for path, info, after in changes:
    fd, tmp = tempfile.mkstemp(prefix=".pb-ubuntu.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchown(handle.fileno(), info.st_uid, info.st_gid)
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
            handle.write(after)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
PY
  download_prerequisites 125s 175s
fi
printf 'APT canary: verified downloads complete; installing without downloads at %s\n' "$(date -u +%FT%TZ)"
sudo apt-get "${options[@]}" -y --no-download --no-install-recommends install "${packages[@]}"
