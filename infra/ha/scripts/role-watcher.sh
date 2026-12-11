#!/usr/bin/env bash
# Runs the app (backend, frontend, Celery) and the Cloudflare tunnel on this VM
# only while this VM's database is the region's leader. systemd unit
# kamilora-ha-watcher@<region> (scripts/kamilora-ha-watcher@.service), as root, on every
# Main and Failover VM.
#
#   role-watcher.sh <region>
#
# Every HA_WATCH_INTERVAL seconds (default 5) it asks the local Patroni whether
# it is leader and moves this VM between three states:
#
#   active    leader, and the code here matches the database's migration
#             version: the app runs (restarted if it stops), and the tunnel runs
#             once the backend answers /health.
#   standby   not leader: tunnel stopped first, then the app stopped.
#   blocked   leader, but this VM's code can't run on the database: the
#             database is at a migration this code doesn't know (this VM missed
#             a deploy). Nothing runs; an alert says why. Override after checking:
#             touch /etc/kamilora-ha/<region>.skip-version-check
#             (A database merely BEHIND the code, from an interrupted deploy, is
#             migrated first and then served.)
#
# It promotes after 2 "leader" answers in a row and demotes after 3 of anything
# else, so one slow answer never takes the site down. A freshly started watcher
# changes nothing until it has decided, so restarting it on the leader doesn't
# interrupt the app. It never touches the database layer (db, etcd, HAProxy):
# Patroni decides the leader; this only follows.
#
# Settings from infra/.env.production: HA_ALERT_WEBHOOK (Slack incoming
# webhook), HA_TUNNEL_SERVICE (default cloudflared; "none" for a VM without a
# tunnel, e.g. a test), HA_WATCH_INTERVAL.
set -uo pipefail
HERE="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
# shellcheck source=ha-lib.sh
. "$HERE/ha-lib.sh"

PROMOTE_AFTER="${PROMOTE_AFTER:-2}"
DEMOTE_AFTER="${DEMOTE_AFTER:-3}"
STATE=""            # "" until the first decision: then active | standby | blocked
LAST_ROLE=""
STREAK=0
GUARD_REASON=""
STATE_DIR="${STATE_DIR:-/run/kamilora-ha}"
CACHE_DIR="${CACHE_DIR:-/var/lib/kamilora-ha}"

# ── Actions (tests replace these) ───────────────────────────────────────────
tunnel_service() { local s; s="$(env_val HA_TUNNEL_SERVICE)"; echo "${s:-cloudflared}"; }
tunnel_active() { [ "$(tunnel_service)" = none ] && return 1; systemctl is-active --quiet "$(tunnel_service)"; }
tunnel_start() { [ "$(tunnel_service)" = none ] || systemctl start "$(tunnel_service)"; }
tunnel_stop() { [ "$(tunnel_service)" = none ] || systemctl stop "$(tunnel_service)"; }

# Never wait on a deploy that holds the lock: try again next round instead.
app_start() {
  ha_trylock || { log "a deploy holds the lock; will start the app afterwards"; return 1; }
  # shellcheck disable=SC2086
  $HA up -d "$@"; local rc=$?
  ha_unlock; return "$rc"
}
app_stop() {
  ha_trylock || { log "a deploy holds the lock; will stop the app afterwards"; return 1; }
  # shellcheck disable=SC2086
  $HA stop $HA_APP_SERVICES; local rc=$?
  ha_unlock; return "$rc"
}

# Can the code this VM would start run against the database as it is?
#   0  same migration version: yes
#   2  the database is BEHIND the code (its version is in the code's history):
#      a deploy was interrupted between the Failover's build and the Main's
#      migration. Migrating first, as the deploy was about to, makes it a yes.
#   1  anything else (the database is ahead: this VM missed a deploy): no.
# The code's heads and full history are read once per backend image and cached.
# shellcheck disable=SC2153  # REGION is set by ha_init
guard_ok() {
  GUARD_REASON=""; CODE_HEADS=""; DB_VERSION=""
  [ -e "/etc/kamilora-ha/$REGION.skip-version-check" ] && return 0
  local img cache history
  img="$(docker image inspect -f '{{.Id}}' "kamilora-$REGION-backend" 2>/dev/null)" \
    || { GUARD_REASON="no backend image has been built on this VM"; return 1; }
  DB_VERSION="$(docker exec "$PG" psql -U "$(env_val POSTGRES_USER)" -d "$(env_val POSTGRES_DB)" -XAtq \
        -c "SELECT coalesce(string_agg(version_num, ',' ORDER BY version_num), '') FROM alembic_version" 2>/dev/null)" \
    || { GUARD_REASON="could not read the database's migration version"; return 1; }
  cache="$CACHE_DIR/alembic-${img#sha256:}"
  if [ ! -s "$cache" ]; then
    mkdir -p "$CACHE_DIR"
    $HA run --rm --no-deps -T backend python - > "$cache.tmp" 2>/dev/null <<'PY' || true
from alembic.config import Config
from alembic.script import ScriptDirectory
s = ScriptDirectory.from_config(Config("alembic.ini"))
print(",".join(sorted(s.get_heads())))
print(" ".join(r.revision for r in s.walk_revisions()))
PY
    if [ "$(wc -l < "$cache.tmp")" -ge 2 ]; then mv "$cache.tmp" "$cache"; else rm -f "$cache.tmp"; fi
  fi
  [ -s "$cache" ] || { GUARD_REASON="could not read the code's migration history"; return 1; }
  CODE_HEADS="$(sed -n 1p "$cache")"; history=" $(sed -n 2p "$cache") "
  [ "$CODE_HEADS" = "$DB_VERSION" ] && return 0
  if [ -n "$DB_VERSION" ] && [[ "$DB_VERSION" != *,* ]] && [[ "$history" == *" $DB_VERSION "* ]]; then
    return 2
  fi
  GUARD_REASON="the database is at migration ${DB_VERSION:-none}, which the code here ($CODE_HEADS) doesn't know: this VM missed a deploy"
  return 1
}

# Bring the database up to the code's version before taking over. Returns 3
# if a deploy holds the lock (try again next round).
LAST_MIGRATE_TRY=0
db_migrate() {
  ha_trylock || return 3
  notify "the database is at migration $DB_VERSION but the code here is at $CODE_HEADS (an interrupted deploy): migrating before taking over"
  $HA run --rm -T -e PYTHONPATH=/app/app backend alembic upgrade head; local rc=$?
  ha_unlock; return "$rc"
}

write_state() {
  mkdir -p "$STATE_DIR" 2>/dev/null || return 0
  printf 'state=%s\nrole=%s\nsince=%s\nreason=%s\n' "$STATE" "$LAST_ROLE" \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$GUARD_REASON" > "$STATE_DIR/$REGION.state" 2>/dev/null || true
}

ha_enabled() { [ "$(env_val HA_ENABLED)" = true ]; }

# ── One round ───────────────────────────────────────────────────────────────
reconcile_once() {
  local role want missing
  # Installed before the region moves onto Patroni, the watcher must not touch
  # the old single-VM setup: HA_ENABLED=true is written only when the move
  # (migrate-to-patroni.sh) has succeeded.
  if ! ha_enabled; then
    [ "$STATE" = idle ] || { log "HA_ENABLED is not true in $ENV_FILE: idle, changing nothing"; STATE=idle; LAST_ROLE=""; STREAK=0; }
    return 0
  fi
  [ "$STATE" = idle ] && STATE=""
  role="$(patroni_role)"
  if [ "$role" = "$LAST_ROLE" ]; then STREAK=$((STREAK + 1)); else LAST_ROLE="$role"; STREAK=1; fi

  want="$STATE"
  if [ "$role" = leader ] && [ "$STREAK" -ge "$PROMOTE_AFTER" ]; then
    # The version check gates promotion only. Once active, a later deploy is
    # the deploy's business, not a reason to stop a running site.
    if [ "$STATE" != active ]; then
      guard_ok; case $? in
        0) want=active ;;
        2) # Migrate at most every 5 minutes, so a failing migration doesn't loop.
           if [ $(( $(date +%s) - LAST_MIGRATE_TRY )) -ge 300 ]; then
             LAST_MIGRATE_TRY="$(date +%s)"
             db_migrate; case $? in
               0) want=active ;;
               3) LAST_MIGRATE_TRY=0 ;;   # a deploy is running: it will migrate
               *) GUARD_REASON="the migration to $CODE_HEADS failed; see journalctl -u kamilora-ha-watcher@$REGION"; want=blocked ;;
             esac
           fi ;;
        *) want=blocked ;;
      esac
    fi
  elif [ "$role" != leader ] && [ "$STREAK" -ge "$DEMOTE_AFTER" ]; then
    want=standby
  fi

  if [ "$want" != "$STATE" ]; then
    case "$want" in
      active) notify "this VM's database is now LEADER: starting the app and the tunnel" ;;
      standby)
        if [ "$STATE" = "" ]; then log "standby (database role: $role)"
        else notify "this VM's database is no longer leader ($role): stopping the tunnel and the app"; fi ;;
      blocked) notify "BLOCKED: this VM's database is leader but it will not serve: $GUARD_REASON" ;;
    esac
    STATE="$want"
    write_state
  fi

  case "$STATE" in
    active)
      missing="$(app_missing)"
      # shellcheck disable=SC2086
      [ -z "$missing" ] || app_start $missing
      # Users only once the whole app is up and the backend answers.
      if ! tunnel_active && [ "$(tunnel_service)" != none ] && [ -z "$(app_missing)" ] && backend_healthy; then
        tunnel_start
      fi
      ;;
    standby|blocked)
      if tunnel_active; then tunnel_stop; fi
      if app_any_running; then app_stop; fi
      ;;
  esac
}

main() {
  local region="${1:?usage: role-watcher.sh <region>}"
  cd "${KAMILORA_ROOT:-/opt/kamilora}/$region/repo" || die "no repo at ${KAMILORA_ROOT:-/opt/kamilora}/$region/repo"
  ha_init "$region"
  local interval me started_mtime
  interval="$(env_val HA_WATCH_INTERVAL)"; interval="${interval:-5}"
  me="$(readlink -f "$0")"; started_mtime="$(stat -c %Y "$me")"
  notify "role-watcher started"
  while true; do
    reconcile_once
    # A deploy updated this script: carry on as the new version, same state of the world.
    if [ "$(stat -c %Y "$me" 2>/dev/null)" != "$started_mtime" ]; then
      log "role-watcher updated by a deploy; restarting it"
      exec "$me" "$region"
    fi
    sleep "$interval"
  done
}

[ "${KAMILORA_HA_WATCHER_SOURCE_ONLY:-0}" = 1 ] || main "$@"
