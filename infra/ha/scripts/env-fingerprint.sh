#!/usr/bin/env bash
# Prints a short fingerprint of every setting in infra/.env.production that must
# be IDENTICAL on all of a region's VMs (Main and Failover), without showing any
# value. Run it on both and compare: `make ha-fingerprint r=us` on each.
#
#   infra/ha/scripts/env-fingerprint.sh [env-file]
#
# Most important: SECRET_KEY (a different one logs everyone out after a
# failover) and ENCRYPTION_KEY (a different one makes encrypted columns
# unreadable). Settings that differ per VM by design are left out.
set -euo pipefail
ENV_FILE="${1:-infra/.env.production}"
[ -r "$ENV_FILE" ] || { echo "cannot read $ENV_FILE" >&2; exit 1; }
PER_VM='^(HA_NODE_NAME|HA_NODE_IP|HA_ETCD_CLUSTER_STATE|HA_FIREWALL_ALLOW|HA_WATCHDOG_DEVICE|HA_WATCHDOG_MODE|HA_TUNNEL_SERVICE)$'
all=""
while IFS= read -r line; do
  key="${line%%=*}"
  [[ "$key" =~ ^[A-Z][A-Z0-9_]*$ ]] || continue
  [[ "$key" =~ $PER_VM ]] && continue
  val="$(printf '%s' "${line#*=}" | sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/')"
  h="$(printf '%s' "$val" | sha256sum | cut -c1-10)"
  printf '%-34s %s\n' "$key" "$h"
  all="$all$key=$h;"
done < <(grep -E '^[A-Z][A-Z0-9_]*=' "$ENV_FILE" | sort -t= -k1,1 -u)
printf '\n%-34s %s\n' "ALL SHARED SETTINGS" "$(printf '%s' "$all" | sha256sum | cut -c1-16)"
