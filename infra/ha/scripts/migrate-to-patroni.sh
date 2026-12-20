#!/usr/bin/env bash
# Moves one region from the single postgres container onto the Patroni layout
# (infra/docker-compose.ha.yml). Runs ON the region's Main VM, from
# /opt/kamilora/<region>/repo, in a maintenance window.
#
#   infra/ha/scripts/migrate-to-patroni.sh <region> --check   checks only, changes nothing
#   infra/ha/scripts/migrate-to-patroni.sh <region>           does it (asks you to type the region)
#
# The site is down from step 4 to step 9: roughly the time of one dump plus one
# restore (a few minutes for a few GB). The old database volume is never
# modified. If anything fails before the app is back up, the script puts the
# old container back by itself; nothing was written to the new database by
# then, so nothing is lost.
set -euo pipefail
REPO="$(git -C "$(dirname "$(readlink -f "$0")")" rev-parse --show-toplevel)"
cd "$REPO"
# shellcheck source=../../backup/lib.sh
. infra/backup/lib.sh

REGION="${1:-}"; MODE="${2:-run}"
check_region "$REGION"
ENV_FILE=infra/.env.production
OLD="docker compose -f infra/docker-compose.prod.yml --env-file $ENV_FILE"
HA="docker compose -f infra/docker-compose.prod.yml -f infra/docker-compose.ha.yml --env-file $ENV_FILE"
export REGION
PG="kamilora-$REGION-postgres"
APP_SERVICES="frontend backend celery-beat celery-worker celery-worker-env celery-worker-ai celery-worker-timetable"
env_val() { { grep -E "^$1=" "$ENV_FILE" || true; } | tail -n 1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/'; }

# ── Checks (also the whole of --check) ─────────────────────────────────────
problems=()
[ -r "$ENV_FILE" ] || die "run from /opt/kamilora/$REGION/repo: $ENV_FILE not found"
[ "$(env_val HA_ENABLED)" = true ] && problems+=("HA_ENABLED is already true in $ENV_FILE: this region looks migrated")
IMAGE="$(docker inspect -f '{{.Config.Image}}' "$PG" 2>/dev/null || true)"
case "$IMAGE" in
  postgres:*) ;;
  "") problems+=("container $PG is not there: nothing to migrate") ;;
  *) problems+=("$PG runs $IMAGE, not the old postgres image: already migrated?") ;;
esac
[ "$(docker inspect -f '{{.State.Running}}' "$PG" 2>/dev/null)" = true ] || problems+=("$PG is not running")
if ! $HA config -q 2> /tmp/kamilora-ha-config.err; then
  problems+=("HA settings incomplete in $ENV_FILE: $(grep -o 'set [A-Z_]*[^"]*' /tmp/kamilora-ha-config.err | head -n 3 | tr '\n' ';')")
fi
rm -f /tmp/kamilora-ha-config.err
NODE_IP="$(env_val HA_NODE_IP)"
if [ -n "$NODE_IP" ] && ! ip -o addr show | grep -q " $NODE_IP/"; then
  problems+=("HA_NODE_IP=$NODE_IP is not an address of this VM")
fi
# Every other etcd member listed must be reachable: a new etcd cluster can't
# elect anything until a majority of its members are up.
for member in $(env_val HA_ETCD_INITIAL_CLUSTER | tr ',' ' '); do
  url="${member#*=}"; hostport="${url#http://}"; host="${hostport%:*}"; port="${hostport##*:}"
  [ "$host" = "$NODE_IP" ] && continue
  timeout 3 bash -c "exec 3<>/dev/tcp/$host/$port" 2>/dev/null \
    || problems+=("etcd member $member is not reachable (start the witness first: infra/ha/README.md)")
done
# The HA layer never restarts the app by itself; the role-watcher does. Without
# it, the app would stay down after this VM's next reboot.
systemctl is-enabled --quiet "kamilora-ha-watcher@$REGION" 2>/dev/null \
  || problems+=("install and enable the role-watcher first: infra/ha/README.md, \"The role-watcher\"")
TUNNEL="$(env_val HA_TUNNEL_SERVICE)"; TUNNEL="${TUNNEL:-cloudflared}"
if [ "$TUNNEL" != none ] && systemctl is-enabled --quiet "$TUNNEL" 2>/dev/null; then
  problems+=("$TUNNEL starts at boot: 'sudo systemctl disable $TUNNEL' (keep it running; from now on the role-watcher starts it on the leader only)")
fi
DB_BYTES="$({ PG_CONTAINER="$PG" infra/backup/vm/kamilora-db-dump.sh "$REGION" meta 2>/dev/null || true; } | awk -F'\t' '$1=="db_size_bytes"{print $2}')"
[ -n "$DB_BYTES" ] || problems+=("could not read the database's size and tables from $PG (try: infra/backup/vm/kamilora-db-dump.sh $REGION meta)")
FREE_BYTES="$({ df -PB1 /var/lib/docker 2>/dev/null || df -PB1 / ; } | awk 'NR==2{print $4}')"
if [ -n "$DB_BYTES" ] && [ -n "$FREE_BYTES" ] && [ "$FREE_BYTES" -lt $((DB_BYTES * 2)) ]; then
  problems+=("need about $(human_size $((DB_BYTES * 2))) free for the dump and the new database; $(human_size "$FREE_BYTES") free")
fi

if [ "${#problems[@]}" -gt 0 ]; then
  for p in "${problems[@]}"; do log "not ready: $p"; done
  die "fix the above, then run --check again"
fi
log "ready: $REGION database is $(human_size "${DB_BYTES:-0}"), $(human_size "${FREE_BYTES:-0}") free"
[ "$MODE" = --check ] && exit 0

read -r -p "This takes the $REGION site down for a few minutes. Type the region name to go ahead: " answer
[ "$answer" = "$REGION" ] || die "cancelled"

# ── 1-2. Everything that can be prepared while the site is still up ─────────
log "1/9 building the database image and pulling HAProxy and etcd"
$HA build db
$HA pull postgres etcd
log "2/9 starting this VM's etcd member"
$HA up -d --no-deps etcd
for _ in $(seq 1 60); do docker exec "kamilora-$REGION-etcd" etcdctl endpoint health > /dev/null 2>&1 && break; sleep 2; done
docker exec "kamilora-$REGION-etcd" etcdctl endpoint health > /dev/null || die "etcd did not become healthy (docker logs kamilora-$REGION-etcd)"

# From here on, any failure puts the old setup back (step 9 disarms this).
SWITCHED=0
rollback() {
  log "ROLLING BACK: putting the old setup back"
  if [ "$SWITCHED" = 1 ]; then
    $HA stop db postgres > /dev/null 2>&1 || true
    $HA rm -f db postgres > /dev/null 2>&1 || true
  fi
  $OLD up -d
  log "rolled back: the site runs on the old container and its untouched volume."
  log "If a new database was started, its partial data is in volume kamilora-$REGION-pgdata-ha;"
  log "remove it before trying again: docker volume rm kamilora-$REGION-pgdata-ha"
}
on_exit() { local rc=$?; [ "$rc" -eq 0 ] || rollback; }
trap on_exit EXIT

# ── 3. Downtime starts ──────────────────────────────────────────────────────
log "3/9 stopping the app (the site is down from here)"
# shellcheck disable=SC2086
$OLD stop $APP_SERVICES

log "4/9 dumping the database"
infra/backup/vm/kamilora-predeploy-backup.sh "$REGION" pre-patroni
DUMP="$(find "/opt/kamilora/$REGION/backups/predeploy" -maxdepth 1 -name "$REGION-*-pre-patroni.dump" | sort | tail -n 1)"
[ -r "$DUMP" ] || die "dump not found after kamilora-predeploy-backup.sh"
BEFORE="${DUMP%.dump}.meta"


log "5/9 stopping the old database container (its volume kamilora-$REGION-pgdata is kept as is)"
SWITCHED=1
$OLD stop postgres
$OLD rm -f postgres

log "6/9 starting PostgreSQL under Patroni"
$HA up -d --no-deps db
ok=0
for _ in $(seq 1 90); do
  if docker exec "$PG" curl -fsS -o /dev/null http://127.0.0.1:8008/primary 2>/dev/null \
     && docker exec "$PG" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "SELECT 1"' > /dev/null 2>&1; then
    ok=1; break
  fi
  sleep 2
done
[ "$ok" = 1 ] || die "the new database did not become leader (docker logs $PG)"

log "7/9 restoring the dump ($(human_size "$(stat -c %s "$DUMP")"))"
docker exec -i "$PG" sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' < "$DUMP"

log "8/9 checking the restored database against the dump"
AFTER="$(mktemp)"
PG_CONTAINER="$PG" infra/backup/vm/kamilora-db-dump.sh "$REGION" meta > "$AFTER"
for key in tables alembic_version users companies; do
  b="$(awk -F'\t' -v k="$key" '$1==k{print $2}' "$BEFORE")"; a="$(awk -F'\t' -v k="$key" '$1==k{print $2}' "$AFTER")"
  [ "$a" = "$b" ] || die "$key differs after restore: was $b, now $a"
  log "   $key: $a"
done
rm -f "$AFTER"

log "9/9 starting HAProxy and the app on the new database"
$HA up -d
PORT="$(env_val BACKEND_PORT)"
curl -fsS --retry 30 --retry-delay 2 --retry-all-errors -o /dev/null "http://127.0.0.1:${PORT:-8000}/health" \
  || die "the backend did not come back healthy"

# From here on, every make target and deploy must include the HA layer.
if grep -qE '^HA_ENABLED=' "$ENV_FILE"; then
  sed -i -E 's/^HA_ENABLED=.*/HA_ENABLED=true/' "$ENV_FILE"
else
  printf '\nHA_ENABLED=true\n' >> "$ENV_FILE"
fi
trap - EXIT
log "done: $REGION runs on Patroni. The site is back up."
log "The old database volume kamilora-$REGION-pgdata is untouched; keep it until you're sure (infra/ha/README.md, \"Going back\")."
