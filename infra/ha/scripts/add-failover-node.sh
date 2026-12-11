#!/usr/bin/env bash
# Adds a region's Failover VM (kamilora-<region>-b) to a region that already runs on
# Patroni (Phase 3). Runs ON the new Failover VM, from /opt/kamilora/<region>/repo.
# No downtime: the Main keeps serving throughout.
#
#   infra/ha/scripts/add-failover-node.sh <region> --check   checks only, changes nothing
#   infra/ha/scripts/add-failover-node.sh <region>           does it
#
# It joins this VM to the region's etcd, builds the images, starts PostgreSQL
# as a replica (Patroni copies the leader's data over the LAN), starts
# HAProxy, and waits until the copy is streaming. The app is NOT started here:
# the role-watcher starts it only if this VM becomes leader.
#
# Afterwards, on the Main and the Witness, finish with the three steps it prints.
set -euo pipefail
cd "$(git -C "$(dirname "$(readlink -f "$0")")" rev-parse --show-toplevel)"
# shellcheck source=ha-lib.sh
. infra/ha/scripts/ha-lib.sh
ha_init "${1:?usage: add-failover-node.sh <region> [--check]}"
MODE="${2:-run}"
ETCD_IMAGE=quay.io/coreos/etcd:v3.5.17

NAME="$(env_val HA_NODE_NAME)"; IP="$(env_val HA_NODE_IP)"
A_IP="$(env_val HA_NODE_A_IP)"; B_IP="$(env_val HA_NODE_B_IP)"

# ── Checks ──────────────────────────────────────────────────────────────────
problems=()
[ "$(env_val HA_ENABLED)" = true ] || problems+=("set HA_ENABLED=true (this VM joins a region that already runs on Patroni)")
[[ "$NAME" == "kamilora-$REGION-b" ]] || problems+=("HA_NODE_NAME should be kamilora-$REGION-b on the Failover VM (it is '$NAME')")
[ -n "$IP" ] && ip -o addr show | grep -q " $IP/" || problems+=("HA_NODE_IP=$IP is not an address of this VM")
[ "$B_IP" = "$IP" ] || problems+=("HA_NODE_B_IP must be this VM's address ($IP), not '$B_IP'")
[ -n "$A_IP" ] && [ "$A_IP" != "$IP" ] || problems+=("HA_NODE_A_IP must be the Main VM's address")
[ "$(env_val HA_ETCD_CLUSTER_STATE)" = existing ] || problems+=("set HA_ETCD_CLUSTER_STATE=existing (this VM joins an etcd cluster that already runs)")
[[ ",$(env_val HA_ETCD_INITIAL_CLUSTER)," == *",$NAME=http://$IP:2380,"* ]] \
  || problems+=("HA_ETCD_INITIAL_CLUSTER must list every member including $NAME=http://$IP:2380")
docker inspect "$PG" > /dev/null 2>&1 && problems+=("$PG already exists on this VM: nothing to add")
[ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$A_IP:8008/primary" || true)" = 200 ] \
  || problems+=("the Main's Patroni (http://$A_IP:8008/primary) does not answer as leader: check the Main and its firewall (HA_FIREWALL_ALLOW must include $IP)")
curl -fsS -m 5 -o /dev/null "http://$A_IP:2379/health" \
  || problems+=("the Main's etcd (http://$A_IP:2379) is not reachable from here")
# The real test: log in to the leader for replication with this VM's settings.
if ! docker run --rm -e PGPASSWORD="$(env_val PG_REPLICATION_PASSWORD)" postgres:16-alpine \
     psql "host=$A_IP user=replicator dbname=replication replication=true connect_timeout=5" -Atqc "IDENTIFY_SYSTEM" > /dev/null 2>&1; then
  problems+=("cannot log in to the leader for replication: check PG_REPLICATION_PASSWORD matches the Main, and HA_PEER_CIDR covers $IP")
fi
systemctl is-enabled --quiet kamilora-ha-watcher@"$REGION" 2>/dev/null \
  || problems+=("install and enable the role-watcher first (README, Phase 4 step 1), so the app can never start here by itself")
TUNNEL="$(env_val HA_TUNNEL_SERVICE)"; TUNNEL="${TUNNEL:-cloudflared}"
if [ "$TUNNEL" != none ] && systemctl is-enabled --quiet "$TUNNEL" 2>/dev/null; then
  problems+=("$TUNNEL is enabled at boot: run 'sudo systemctl disable --now $TUNNEL' (the watcher starts it on the leader only)")
fi

if [ "${#problems[@]}" -gt 0 ]; then
  for p in "${problems[@]}"; do log "not ready: $p"; done
  die "fix the above, then run --check again"
fi
log "ready to add $NAME ($IP) to kamilora-$REGION. Compare these with 'make ha-fingerprint r=$REGION' on the Main:"
infra/ha/scripts/env-fingerprint.sh "$ENV_FILE" | tail -n 1
[ "$MODE" = --check ] && exit 0

# ── Do it ───────────────────────────────────────────────────────────────────
log "1/5 registering $NAME in the region's etcd"
if docker run --rm "$ETCD_IMAGE" etcdctl --endpoints="http://$A_IP:2379" member list | grep -q ", $NAME, "; then
  log "    already a member"
else
  docker run --rm "$ETCD_IMAGE" etcdctl --endpoints="http://$A_IP:2379" member add "$NAME" --peer-urls="http://$IP:2380"
fi

log "2/5 building the images (the Main keeps serving; this takes a while)"
for svc in backend celery-worker celery-beat frontend db; do $HA build "$svc"; done
$HA pull postgres etcd

log "3/5 starting this VM's etcd member"
$HA up -d --no-deps etcd
for _ in $(seq 1 60); do docker exec "kamilora-$REGION-etcd" etcdctl endpoint health > /dev/null 2>&1 && break; sleep 2; done
docker exec "kamilora-$REGION-etcd" etcdctl endpoint health > /dev/null || die "etcd did not join (docker logs kamilora-$REGION-etcd)"

log "4/5 starting PostgreSQL as a replica; Patroni copies the leader's data now"
$HA up -d --no-deps db
ok=0
for _ in $(seq 1 360); do
  if [ "$(docker exec "$PG" curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8008/replica 2>/dev/null)" = 200 ]; then ok=1; break; fi
  sleep 5
done
[ "$ok" = 1 ] || die "the replica did not come up within 30 minutes (docker logs $PG)"
docker exec "$PG" patronictl -c /tmp/patroni.yml list

log "5/5 starting HAProxy on this VM"
$HA up -d --no-deps postgres

notify "Failover VM $NAME ($IP) joined as a streaming replica"
cat <<MSG

Done on this VM. Finish on the region's other VMs:

  1. Main ($A_IP), in infra/.env.production: set HA_NODE_B_IP=$IP, add $IP:2379 to
     HA_ETCD_HOSTS and $IP to HA_FIREWALL_ALLOW, then:
       sudo infra/ha/scripts/firewall.sh infra/.env.production
       make ha-proxy-reload r=$REGION        # HAProxy learns the new node (a 1-second blip)
  2. Witness: add $IP to HA_FIREWALL_ALLOW in its env file and re-run firewall.sh.
  3. Check: make ha-status r=$REGION (on either VM) shows a Leader and a Sync Standby.
MSG
