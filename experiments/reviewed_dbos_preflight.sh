#!/usr/bin/env bash
# Source-only guard; no privilege transition, network or package action here.
reviewed_dbos_hold() {
  printf '{"stage":"prb011-offline-preflight","status":"held","reason":"%s"}\n' "$1"
  exit 1
}

# Resolve only the installed, stock iproute2 executable. Do not install a
# package, fall back to a PATH executable, or accept an unowned tool.
reviewed_dbos_stock_ip() {
  local installed candidate resolved owned inventory entry mode
  installed=$(dpkg-query -W -f='${db:Status-Status}' iproute2 2>/dev/null) || return 1
  [[ "$installed" = installed ]] || return 1
  inventory=$(dpkg-query -L iproute2 2>/dev/null) || return 1
  for candidate in /usr/bin/ip /usr/sbin/ip; do
    [[ -x "$candidate" ]] || continue
    resolved=$(readlink -f "$candidate") || continue
    [[ "$resolved" = /usr/bin/ip || "$resolved" = /usr/sbin/ip || "$resolved" = /bin/ip || "$resolved" = /sbin/ip ]] || continue
    mode=$(stat -Lc '%u:%a' -- "$resolved") || continue
    [[ "$mode" = 0:755 || "$mode" = 0:555 ]] || continue
    # Released Ubuntu images may record /bin or /sbin despite usrmerge.
    # Require an exact approved alias in the actual package file inventory
    # resolving to this executable; never trust an arbitrary PATH binary.
    while IFS= read -r entry; do
      case "$entry" in /usr/bin/ip|/usr/sbin/ip|/bin/ip|/sbin/ip) ;; *) continue ;; esac
      [[ "$(readlink -f "$entry")" = "$resolved" ]] || continue
      owned=$(dpkg-query -S "$entry" 2>/dev/null) || continue
      [[ "$owned" =~ ^iproute2(:[a-z0-9-]+)?:[[:space:]]/ ]] || continue
      printf '%s\n' "$resolved"
      return 0
    done <<< "$inventory"
  done
  return 1
}

reviewed_dbos_routes() {
  local ip=$1 family=$2
  "$ip" -j "$family" route show table all 2>/dev/null
}

reviewed_dbos_preflight() {
  local work=$1 parent_net=$2 uid child_net interfaces stock_ip ipv4 ipv6
  uid=$(id -u) || reviewed_dbos_hold uid_unavailable
  [[ "$uid" =~ ^[0-9]+$ && "$uid" != 0 ]] || reviewed_dbos_hold nonroot_required
  [[ "$parent_net" =~ ^net:\[[0-9]+\]$ ]] || reviewed_dbos_hold parent_namespace_invalid
  child_net=$(readlink /proc/self/ns/net) || reviewed_dbos_hold child_namespace_unavailable
  [[ "$child_net" =~ ^net:\[[0-9]+\]$ ]] || reviewed_dbos_hold child_namespace_invalid
  [[ "$child_net" != "$parent_net" ]] || reviewed_dbos_hold namespace_not_distinct
  interfaces=$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) || reviewed_dbos_hold interfaces_unavailable
  [[ "$interfaces" = lo ]] || reviewed_dbos_hold non_loopback_interface
  stock_ip=$(reviewed_dbos_stock_ip) || reviewed_dbos_hold stock_iproute2_unavailable
  # Netlink lists all routing tables, not only /proc/net/route's IPv4 main
  # table. A successful command must yield the exact JSON empty array.
  # Do not accept unreadable/empty output, unrecognized JSON or any route.
  ipv4=$(reviewed_dbos_routes "$stock_ip" -4) || reviewed_dbos_hold ipv4_routes_unavailable
  [[ "$ipv4" =~ ^[[:space:]]*\[[[:space:]]*\][[:space:]]*$ ]] || reviewed_dbos_hold ipv4_route_present_or_unreadable
  ipv6=$(reviewed_dbos_routes "$stock_ip" -6) || reviewed_dbos_hold ipv6_routes_unavailable
  [[ "$ipv6" =~ ^[[:space:]]*\[[[:space:]]*\][[:space:]]*$ ]] || reviewed_dbos_hold ipv6_route_present_or_unreadable
  [[ "${HOME:-}" = "$work/home" ]] || reviewed_dbos_hold home_mismatch
  [[ "${TMPDIR:-}" = "$work/tmp" ]] || reviewed_dbos_hold tmpdir_mismatch
  [[ -d "$HOME" ]] || reviewed_dbos_hold home_missing
  [[ -d "$TMPDIR" ]] || reviewed_dbos_hold tmpdir_missing
  [[ ! -e "$work/runtime" && ! -e "$work/source" ]] || reviewed_dbos_hold runtime_or_source_exists
  printf '{"stage":"prb011-offline-preflight","status":"verified_distinct_loopback_namespace_no_ipv4_or_ipv6_routes_nonroot_disposable_paths"}\n'
}
