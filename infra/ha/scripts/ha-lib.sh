# shellcheck shell=bash
# Shared by the HA scripts (role-watcher, deploy-node, add-failover-node,
# switchover). Sourced, never run. Expects the repo root as the working directory.

# shellcheck source=../../backup/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../backup/lib.sh"

# The app: runs only on the region's current leader VM.
HA_APP_SERVICES="backend frontend celery-beat celery-worker celery-worker-env celery-worker-ai celery-worker-timetable"

ha_init() {
  REGION="$1"
  check_region "$REGION"
  export REGION
  ENV_FILE="${ENV_FILE:-infra/.env.production}"
  [ -r "$ENV_FILE" ] || die "$ENV_FILE not found: run from /opt/kamilora/$REGION/repo"
  HA="docker compose -f infra/docker-compose.prod.yml -f infra/docker-compose.ha.yml --env-file $ENV_FILE"
  PG="kamilora-$REGION-postgres"
  # Next to the repo (/opt/kamilora/<region>/ha.lock), not inside it: the watcher
  # runs as root, and git refuses root in a repo another user owns.
  HA_LOCK_FILE="${HA_LOCK_FILE:-$(dirname "$PWD")/ha.lock}"
}

# One value from the env file, without sourcing it (values like
# `EMAIL_FROM=Kamilora <noreply@…>` break `source`). Empty if absent.
env_val() {
  { grep -E "^$1=" "$ENV_FILE" || true; } | tail -n 1 | cut -d= -f2- \
    | sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/'
}

# leader | standby | unknown, from this VM's own Patroni.
# /primary answers 200 only on the leader and 503 on a running replica;
# anything else (container down, Patroni hung, timeout) is "unknown".
patroni_role() {
  local code
  code="$(docker exec "$PG" curl -s -o /dev/null -m 3 -w '%{http_code}' http://127.0.0.1:8008/primary 2>/dev/null || true)"
  case "$code" in
    200) echo leader ;;
    503) echo standby ;;
    *) echo unknown ;;
  esac
}

# Serialise compose changes between the watcher and a deploy. Opened read-only
# so the root-run watcher and the runner user can share one file.
ha_lock() {
  if [ ! -e "$HA_LOCK_FILE" ]; then : > "$HA_LOCK_FILE"; chmod 666 "$HA_LOCK_FILE" 2>/dev/null || true; fi
  exec 8<"$HA_LOCK_FILE"
  flock -w "${1:-900}" 8 || die "another HA operation still holds $HA_LOCK_FILE"
}
# Like ha_lock, but gives up at once (returns 1) instead of waiting or dying.
ha_trylock() {
  if [ ! -e "$HA_LOCK_FILE" ]; then : > "$HA_LOCK_FILE"; chmod 666 "$HA_LOCK_FILE" 2>/dev/null || true; fi
  exec 8<"$HA_LOCK_FILE"
  flock -n 8 || { exec 8<&-; return 1; }
}
ha_unlock() { flock -u 8 2>/dev/null || true; exec 8<&- 2>/dev/null || true; }

# Log, and post to the Slack incoming webhook in HA_ALERT_WEBHOOK if set.
notify() {
  local msg hook
  msg="kamilora-$REGION ($(hostname)): $*"
  log "$msg"
  hook="$(env_val HA_ALERT_WEBHOOK)"
  [ -n "$hook" ] || return 0
  msg="${msg//\\/\\\\}"; msg="${msg//\"/\\\"}"
  curl -fsS -m 10 -o /dev/null -H 'Content-Type: application/json' \
    -d "{\"text\":\"$msg\"}" "$hook" || log "warning: could not post to HA_ALERT_WEBHOOK"
}

backend_healthy() {
  curl -fsS -m 5 -o /dev/null "http://127.0.0.1:$(env_val BACKEND_PORT)/health"
}

# App services that are not running right now (empty = all running).
app_missing() {
  local running s missing=""
  running=" $($HA ps --services --status running 2>/dev/null | tr '\n' ' ') "
  for s in $HA_APP_SERVICES; do
    [[ "$running" == *" $s "* ]] || missing="$missing $s"
  done
  echo "${missing# }"
}
app_any_running() {
  local s running
  running=" $($HA ps --services --status running 2>/dev/null | tr '\n' ' ') "
  for s in $HA_APP_SERVICES; do [[ "$running" == *" $s "* ]] && return 0; done
  return 1
}
