#!/usr/bin/env bash
# Optional disposable hosted-draft prerequisite supply only.
# GUI mode may add just the missing stock readers, never QEMU or the product.
set -euo pipefail
[[ $# == 1 && ( "$1" == gui || "$1" == stock-only-preflight ) ]]
mode=$1
python3 -B -c 'from scripts.b1_guest_suspend.host import guard; guard()'
if [[ "$mode" == gui ]]; then
  [[ "${PB_B1_GUI_OFFLINE_PROVISION_REVIEWED:-}" == 1 && "${PB_OPTIONAL_MANDATORY_OUTCOME:-}" == success ]]
fi
packages=()
test -x /usr/sbin/sfdisk || packages+=(fdisk)
test -x /usr/sbin/debugfs || packages+=(e2fsprogs)
test -x /usr/sbin/blkid || packages+=(util-linux)
if [[ "$mode" == stock-only-preflight ]]; then
  test -x /usr/bin/qemu-img || packages+=(qemu-utils)
  test -f /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg || packages+=(ubuntu-cloudimage-keyring)
fi
if (( ${#packages[@]} )); then
  python3 -B -c 'from scripts.b1_guest_suspend.pinned_ubuntu_keyring import PINS,verified_bytes; p,n,h=PINS["archive"]; verified_bytes(p,n,h,0)'
  private=$(mktemp -d "$RUNNER_TEMP/pb-image-status-apt.XXXXXX")
  trap 'sudo rm -rf -- "$private"' EXIT
  chmod 755 "$private"
  mkdir -m 755 "$private/lists"
  printf '%s\n' \
    'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble main universe' \
    'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://archive.ubuntu.com/ubuntu noble-updates main universe' \
    'deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] https://security.ubuntu.com/ubuntu noble-security main universe' > "$private/ubuntu.list"
  # Keep the signed security suite exact (no alternate source).
  chmod 644 "$private/ubuntu.list"
  options=(-o "Dir::Etc::sourcelist=$private/ubuntu.list" -o Dir::Etc::sourceparts=- \
    -o "Dir::State::lists=$private/lists" -o Acquire::Retries=0 \
    -o Acquire::AllowInsecureRepositories=false -o APT::Get::AllowUnauthenticated=false)
  timeout --kill-after=3s 40s sudo apt-get "${options[@]}" -o APT::Update::Error-Mode=any update >/dev/null 2>&1
  exact=()
  for name in "${packages[@]}"; do
    candidate=$(timeout --kill-after=2s 3s apt-cache "${options[@]}" policy "$name" | awk '$1=="Candidate:" {print $2}')
    [[ "$candidate" =~ ^[0-9][A-Za-z0-9.+:~-]*$ ]]
    exact+=("$name=$candidate")
  done
  # Refuse an upgrade/removal plan, including changes to already installed
  # dependencies, instead of relying only on the named package flags.
  plan=$(LC_ALL=C timeout --kill-after=2s 8s sudo apt-get "${options[@]}" -s --no-install-recommends --no-remove --no-upgrade install "${exact[@]}" 2>/dev/null)
  if grep -Eq '^(Remv|Purg) |^Inst [^[:space:]]+ \[' <<< "$plan"; then exit 1; fi
  grep -Eq '^0 upgraded, [0-9]+ newly installed, 0 to remove and [0-9]+ not upgraded\.$' <<< "$plan"
  timeout --kill-after=3s 35s sudo apt-get "${options[@]}" install -y --no-install-recommends --no-remove --no-upgrade "${exact[@]}" >/dev/null 2>&1
fi
test -x /usr/sbin/sfdisk && test -x /usr/sbin/debugfs && test -x /usr/sbin/blkid
if [[ "$mode" == stock-only-preflight ]]; then
  test -x /usr/bin/qemu-img && test -f /usr/share/keyrings/ubuntu-cloudimage-keyring.gpg
fi
