#!/usr/bin/env bash
# Source-only guard; no privilege transition, network or package action here.
reviewed_dbos_hold() {
  printf '{"stage":"prb011-offline-preflight","status":"held","reason":"%s"}\n' "$1"
  exit 1
}

reviewed_dbos_preflight() {
  local work=$1 parent_net=$2 uid child_net interfaces route_lines
  uid=$(id -u) || reviewed_dbos_hold uid_unavailable
  [[ "$uid" =~ ^[0-9]+$ && "$uid" != 0 ]] || reviewed_dbos_hold nonroot_required
  [[ "$parent_net" =~ ^net:\[[0-9]+\]$ ]] || reviewed_dbos_hold parent_namespace_invalid
  child_net=$(readlink /proc/self/ns/net) || reviewed_dbos_hold child_namespace_unavailable
  [[ "$child_net" =~ ^net:\[[0-9]+\]$ ]] || reviewed_dbos_hold child_namespace_invalid
  [[ "$child_net" != "$parent_net" ]] || reviewed_dbos_hold namespace_not_distinct
  interfaces=$(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) || reviewed_dbos_hold interfaces_unavailable
  [[ "$interfaces" = lo ]] || reviewed_dbos_hold non_loopback_interface
  route_lines=$(wc -l </proc/net/route) || reviewed_dbos_hold routes_unavailable
  [[ "$route_lines" =~ ^[[:space:]]*1[[:space:]]*$ ]] || reviewed_dbos_hold ipv4_route_present_or_unreadable
  [[ "${HOME:-}" = "$work/home" ]] || reviewed_dbos_hold home_mismatch
  [[ "${TMPDIR:-}" = "$work/tmp" ]] || reviewed_dbos_hold tmpdir_mismatch
  [[ -d "$HOME" ]] || reviewed_dbos_hold home_missing
  [[ -d "$TMPDIR" ]] || reviewed_dbos_hold tmpdir_missing
  [[ ! -e "$work/runtime" && ! -e "$work/source" ]] || reviewed_dbos_hold runtime_or_source_exists
  printf '{"stage":"prb011-offline-preflight","status":"verified_distinct_loopback_namespace_nonroot_disposable_paths"}\n'
}
