#!/usr/bin/env bash
# Limits the database, Patroni and etcd ports on this VM to the region's own
# machines. Run as root on every Main, Failover and Witness VM; installed as a
# systemd unit (kamilora-ha-firewall.service) so it is reapplied after every boot.
#
#   firewall.sh <env-file> [--dry-run]
#
# Why not ufw: ports that Docker publishes skip ufw's rules entirely. Docker
# sends forwarded traffic through the DOCKER-USER chain first, so the rules go
# there, in a chain of our own (KAMILORA-HA) that is rebuilt on every run.
#
# Reads from the env file: HA_NODE_IP (this VM), HA_FIREWALL_ALLOW (comma-
# separated IPs allowed in: the region's other nodes, its witness, and the
# backup machine) and optionally HA_FIREWALL_PORTS (default 5432,8008,2379,2380,
# plus 2479,2480 when a witness VM carries a second region).
set -euo pipefail
ENV_FILE="${1:?usage: firewall.sh <env-file> [--dry-run]}"; DRY="${2:-}"
get() { { grep -E "^$1=" "$ENV_FILE" || true; } | tail -n 1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//'; }
NODE_IP="$(get HA_NODE_IP)"; ALLOW="$(get HA_FIREWALL_ALLOW)"; PORTS="$(get HA_FIREWALL_PORTS)"
PORTS="${PORTS:-5432,8008,2379,2380}"
[ -n "$NODE_IP" ] || { echo "HA_NODE_IP missing in $ENV_FILE" >&2; exit 1; }
[ -n "$ALLOW" ] || { echo "HA_FIREWALL_ALLOW missing in $ENV_FILE" >&2; exit 1; }
IFACE="$(ip -o -4 addr show | awk -v ip="$NODE_IP" '{split($4,a,"/"); if (a[1]==ip) print $2}')"
[ -n "$IFACE" ] || { echo "no interface has address $NODE_IP" >&2; exit 1; }

run() { if [ "$DRY" = --dry-run ]; then echo "iptables $*"; else iptables "$@"; fi; }

run -N KAMILORA-HA 2>/dev/null || true
run -F KAMILORA-HA
for ip in ${ALLOW//,/ }; do
  run -A KAMILORA-HA -s "$ip" -j RETURN
done
# Everyone else: dropped on these ports. --ctorigdstport matches the port as
# published on the VM, before Docker rewrites it to the container's port.
for p in ${PORTS//,/ }; do
  run -A KAMILORA-HA -p tcp -m conntrack --ctdir ORIGINAL --ctorigdstport "$p" -j DROP
done
# Jump to KAMILORA-HA from DOCKER-USER for traffic from the LAN, once.
if [ "$DRY" = --dry-run ] || ! iptables -C DOCKER-USER -i "$IFACE" -j KAMILORA-HA 2>/dev/null; then
  run -I DOCKER-USER -i "$IFACE" -j KAMILORA-HA
fi
echo "KAMILORA-HA: ports $PORTS on $IFACE open to $ALLOW only"
