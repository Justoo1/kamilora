#!/usr/bin/env bash
# =============================================================================
#  enable.sh — install or refresh the monitoring agent on a region VM.
#
#  Usage (from the repo root on the VM, e.g. /opt/kamilora/us/repo):
#    infra/monitoring/region/enable.sh <region>              # us | au | uae | kenya
#    ENV_FILE=infra/.env.staging infra/monitoring/region/enable.sh staging
#
#  Safe to run again at any time (after editing the env file, or to pick up a
#  new config.alloy). It never restarts the app's own containers.
#
#  What it does:
#    1. Checks the env file has MONITORING_URL / _USER / _PASSWORD, and adds a
#       generated PG_MONITOR_PASSWORD if there is none.
#    2. Checks this VM can reach the monitoring server.
#    3. Creates (or updates) a read-only `kamilora_monitor` database login with the
#       built-in pg_monitor role. On an HA standby it skips this: the login
#       arrives by replication from the leader.
#    4. Starts the agent (docker compose project kamilora-<region>-monitoring).
# =============================================================================
set -euo pipefail

REGION="${1:-}"
if [[ -z "$REGION" ]]; then
  echo "Usage: $0 <region>   (us | au | uae | kenya | staging)" >&2
  exit 1
fi

REPO_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$REPO_DIR"
ENV_FILE="${ENV_FILE:-infra/.env.production}"
COMPOSE=(docker compose -f infra/monitoring/region/docker-compose.yml --env-file "$ENV_FILE")

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: $ENV_FILE not found (run from the region's repo checkout)." >&2
  exit 1
fi

# Read one key the way the deploy workflow does: sourcing the whole file
# breaks on values like EMAIL_FROM=Kamilora <noreply@…>. A key that is not in the
# file reads as empty: without `|| true`, grep's "no match" would fail the
# pipeline and `set -e` would end the script with no message (production env
# files have no APP_PROJECT, for one).
env_get() {
  { grep -E "^$1=" "$ENV_FILE" || true; } | tail -n 1 | cut -d= -f2- | sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/'
}

# ── 1. Settings ───────────────────────────────────────────────────────────────
missing=()
for key in MONITORING_URL MONITORING_USER MONITORING_PASSWORD POSTGRES_DB; do
  [[ -n "$(env_get "$key")" ]] || missing+=("$key")
done
# A production VM's env file names its region; the argument must agree, or its
# data would land under another region's name. (Staging's env file may carry an
# app REGION of its own; the agent's label comes from the argument either way.)
if [[ "$ENV_FILE" == "infra/.env.production" && "$(env_get REGION)" != "$REGION" ]]; then
  echo "ERROR: REGION in $ENV_FILE is '$(env_get REGION)', not '$REGION'." >&2
  exit 1
fi
if (( ${#missing[@]} )); then
  echo "ERROR: set these in $ENV_FILE first: ${missing[*]}" >&2
  echo "       (values: infra/monitoring/README.md, \"Staging first\" / \"Each production region\")" >&2
  exit 1
fi

if [[ -z "$(env_get PG_MONITOR_PASSWORD)" ]]; then
  pw="$(openssl rand -hex 24)"
  # Replace an empty PG_MONITOR_PASSWORD= line, or append one.
  if grep -qE '^PG_MONITOR_PASSWORD=' "$ENV_FILE"; then
    sed -i -E "s|^PG_MONITOR_PASSWORD=.*$|PG_MONITOR_PASSWORD=$pw|" "$ENV_FILE"
  else
    printf '\nPG_MONITOR_PASSWORD=%s\n' "$pw" >> "$ENV_FILE"
  fi
  echo "==> Generated PG_MONITOR_PASSWORD in $ENV_FILE"
fi

MONITORING_URL="$(env_get MONITORING_URL)"
APP_PROJECT="$(env_get APP_PROJECT)"; APP_PROJECT="${APP_PROJECT:-kamilora-$REGION}"
POSTGRES_DB="$(env_get POSTGRES_DB)"
POSTGRES_USER="$(env_get POSTGRES_USER)"
PG_MONITOR_PASSWORD="$(env_get PG_MONITOR_PASSWORD)"

# ── 2. Can this VM reach the monitoring server? ──────────────────────────────
echo "==> Checking $MONITORING_URL ..."
if ! curl -fsS --max-time 5 "$MONITORING_URL/healthz" > /dev/null; then
  echo "ERROR: cannot reach $MONITORING_URL/healthz from this VM." >&2
  echo "       Check the monitoring server is up and its firewall allows this VM on port 8080." >&2
  exit 1
fi

# ── 3. Read-only database login for the agent ────────────────────────────────
# The HA layout runs the database as compose service "db" (connect as the
# `postgres` superuser over the local socket); the single layout as "postgres"
# (whose POSTGRES_USER is the superuser).
pg_container="$(docker ps -q -f "label=com.docker.compose.project=$APP_PROJECT" -f label=com.docker.compose.service=db | head -n 1)"
pg_user=postgres
if [[ -z "$pg_container" ]]; then
  pg_container="$(docker ps -q -f "label=com.docker.compose.project=$APP_PROJECT" -f label=com.docker.compose.service=postgres | head -n 1)"
  pg_user="$POSTGRES_USER"
fi
if [[ -z "$pg_container" ]]; then
  echo "ERROR: no running database container in compose project $APP_PROJECT." >&2
  echo "       Start the app first (make prod-deploy r=$REGION), then run this again." >&2
  exit 1
fi

psql_in() { docker exec -i "$pg_container" psql -U "$pg_user" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -qtA "$@"; }

if [[ "$(psql_in -c 'SELECT pg_is_in_recovery()')" == "t" ]]; then
  echo "==> Database here is an HA standby: kamilora_monitor arrives from the leader (run this on the leader too)."
else
  echo "==> Creating/updating the read-only kamilora_monitor login ..."
  psql_in -v pw="$PG_MONITOR_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE kamilora_monitor LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'kamilora_monitor') \gexec
ALTER ROLE kamilora_monitor WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 5 PASSWORD :'pw';
GRANT pg_monitor TO kamilora_monitor;
SQL
fi

# ── 4. Start (or refresh) the agent ──────────────────────────────────────────
# The gateway it pings for network latency: MONITORING_GATEWAY in the env file
# if set, otherwise this VM's default route.
gateway="$(env_get MONITORING_GATEWAY)"
[[ -n "$gateway" ]] || gateway="$(ip route | awk '/^default/ {print $3; exit}')"
if [[ -z "$gateway" ]]; then
  echo "WARNING: no default gateway found; network latency to it will not be measured."
  gateway=127.0.0.1
fi
echo "==> Measuring network latency to gateway $gateway and to the internet (1.1.1.1)"

echo "==> Starting the monitoring agent ..."
REGION="$REGION" MONITORING_GATEWAY="$gateway" "${COMPOSE[@]}" pull --quiet
REGION="$REGION" MONITORING_GATEWAY="$gateway" "${COMPOSE[@]}" up -d --force-recreate

sleep 20
if [[ "$(docker inspect -f '{{.State.Running}}' "kamilora-$REGION-alloy" 2>/dev/null)" != "true" ]]; then
  echo "ERROR: the agent is not running. Its log:" >&2
  docker logs --tail 40 "kamilora-$REGION-alloy" >&2 || true
  exit 1
fi
if docker logs --since 25s "kamilora-$REGION-alloy" 2>&1 | grep -E 'level=error' | grep -v 'context canceled' | head -n 5 | grep -q .; then
  echo "WARNING: the agent started but logged errors:"
  docker logs --since 25s "kamilora-$REGION-alloy" 2>&1 | grep -E 'level=error' | head -n 5
else
  echo "==> Agent running. Within 2 minutes, region '$REGION' appears on the Kamilora Overview dashboard."
fi
