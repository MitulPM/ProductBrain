#!/bin/sh
# Read-only Debian install/upgrade capacity guard. dpkg owns package writes.
set -eu
LC_ALL=C
export LC_ALL

# Rollback or abort callbacks must not be blocked by the installation guard.
case "${1:-}" in
    install|upgrade) ;;
    *) exit 0 ;;
esac

# 512 MiB maximum qualified unpacked payload + 128 MiB transient headroom.
# The exact packaged payload budget is checked by the development rehearsal.
payload_kib=655360
metadata_kib=32768
root=${DPKG_ROOT:-/}
case "$root" in
    /*) ;;
    *) echo "ProductBrain installer withheld: invalid installation root." >&2; exit 1 ;;
esac
[ -d "$root" ] || { echo "ProductBrain installer withheld: installation root unavailable." >&2; exit 1; }
root=${root%/}

check_capacity() {
    target="$root$1"
    required="$2"
    # Fresh installations may not have the package directory yet. Query its
    # nearest existing parent filesystem, including split /usr mount points.
    while [ ! -e "$target" ]; do
        target=${target%/*}
        [ -n "$target" ] || target=/
    done
    if [ ! -d "$target" ]; then
        echo "ProductBrain installer withheld: installation directory unavailable." >&2
        exit 1
    fi
    if ! raw=$(/usr/bin/df -k --output=avail -- "$target" 2>/dev/null); then
        echo "ProductBrain installer withheld: free space could not be checked." >&2
        exit 1
    fi
    available=$(printf '%s\n' "$raw" | /usr/bin/awk 'NR==2 && NF==1 && $1 ~ /^[0-9]+$/ {value=$1} END {if(NR==2 && value!="") print value}')
    case "$available" in
        ''|*[!0-9]*) echo "ProductBrain installer withheld: free space could not be checked." >&2; exit 1 ;;
    esac
    if ! [ "$available" -ge "$required" ]; then
        echo "ProductBrain installer withheld: insufficient free space. Free space on the installation filesystem and retry; existing workspace data is not changed by this check." >&2
        exit 1
    fi
}

check_capacity /usr/bin "$payload_kib"
check_capacity /usr/lib/ProductBrain "$payload_kib"
check_capacity /usr/share "$payload_kib"
check_capacity /var/lib/dpkg "$metadata_kib"
exit 0
