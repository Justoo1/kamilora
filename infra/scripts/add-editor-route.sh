#!/usr/bin/env bash
# =============================================================================
#  Add the live document editor's route (/editor/) to a region host's nginx.
#
#  A host set up before Synapse live editing has an kamilora.conf made from an
#  older infra/nginx/kamilora.conf.template, and a deploy never rewrites it. This
#  copies the two pieces the editor needs from the repo's current template
#  into the installed config:
#    - the `map $http_upgrade $editor_connection` block (top level), and
#    - the `location ^~ /editor/` block (inside the server block),
#  then tests and reloads nginx. The backend notices the route within a
#  minute and turns live editing on by itself (COLLABORA_CHECK_ROUTE).
#
#  Safe to run twice: a piece already there is left alone. The old config is
#  kept outside sites-enabled (nginx would load a copy left there) and put
#  back if `nginx -t` fails.
#
#  Usage (on the region's own host):
#    sudo infra/scripts/add-editor-route.sh <region> [installed conf]
#    sudo /opt/kamilora/us/repo/infra/scripts/add-editor-route.sh us
# =============================================================================
set -euo pipefail

REGION="${1:-}"
CONF="${2:-/etc/nginx/sites-enabled/kamilora.conf}"
if [[ -z "$REGION" ]]; then
  echo "Usage: sudo $0 <region> [installed conf, default /etc/nginx/sites-enabled/kamilora.conf]" >&2
  exit 2
fi
if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: it edits $CONF and reloads nginx." >&2
  exit 2
fi

REPO_DIR="/opt/kamilora/$REGION/repo"
TEMPLATE="$REPO_DIR/infra/nginx/kamilora.conf.template"
ENV_FILE="$REPO_DIR/infra/.env.production"
[[ -f "$CONF" ]] || { echo "No installed config at $CONF" >&2; exit 1; }
[[ -f "$TEMPLATE" ]] || { echo "No template at $TEMPLATE" >&2; exit 1; }
grep -q 'location ^~ /editor/' "$TEMPLATE" || {
  echo "$TEMPLATE has no /editor/ block: this region's repo predates live editing." >&2
  echo "Deploy it first (prod/$REGION), then run this again." >&2
  exit 1
}

# The loopback port the editor container is published on (COLLABORA_PORT).
EDITOR_PORT=9980
if [[ -f "$ENV_FILE" ]]; then
  set_port=$(sed -nE 's/^COLLABORA_PORT=([0-9]+).*/\1/p' "$ENV_FILE" | tail -1)
  EDITOR_PORT="${set_port:-9980}"
fi

has_map=no; has_location=no
grep -q 'map \$http_upgrade \$editor_connection' "$CONF" && has_map=yes
grep -q 'location \^~ /editor/' "$CONF" && has_location=yes
if [[ $has_map == yes && $has_location == yes ]]; then
  echo "$CONF already has the editor route; nothing to change."
else
  # The two pieces, exactly as the template has them: the map from its comment
  # to its closing brace, the location from its comment to the closing brace
  # at server-block indentation (the nested location closes deeper).
  map_block=$(awk '/^# The live editor \(location \/editor\/ below\)/{on=1} on{print} on&&/^}/{exit}' "$TEMPLATE")
  location_block=$(awk '/^    # ── Live document editor/{on=1} on{print} on&&/^    }$/{exit}' "$TEMPLATE" \
    | sed "s#proxy_pass http://127.0.0.1:9980;#proxy_pass http://127.0.0.1:${EDITOR_PORT};#")
  [[ -n "$map_block" && -n "$location_block" ]] || {
    echo "Could not read the editor blocks from $TEMPLATE." >&2
    exit 1
  }

  new_conf=$(mktemp)
  trap 'rm -f "$new_conf"' EXIT
  # map: before the first top-level `server {`. location: right after the
  # first server_name line (a ^~ prefix location wins wherever it sits).
  MAP="$map_block" LOC="$location_block" ADD_MAP="$has_map" ADD_LOC="$has_location" awk '
    ENVIRON["ADD_MAP"] == "no" && !map_done && /^server[[:space:]]*\{/ {
      print ENVIRON["MAP"]; print ""; map_done = 1
    }
    { print }
    ENVIRON["ADD_LOC"] == "no" && !loc_done && /^[[:space:]]*server_name[[:space:]]/ {
      print ""; print ENVIRON["LOC"]; loc_done = 1
    }
    END {
      if (ENVIRON["ADD_MAP"] == "no" && !map_done) exit 3
      if (ENVIRON["ADD_LOC"] == "no" && !loc_done) exit 4
    }
  ' "$CONF" > "$new_conf" || {
    echo "Could not find where to add the blocks in $CONF (no top-level 'server {' or no server_name)." >&2
    echo "Add them by hand from $TEMPLATE." >&2
    exit 1
  }

  backup="/etc/nginx/kamilora.conf.before-editor.$(date +%Y%m%d-%H%M%S)"
  cp -p "$CONF" "$backup"
  cat "$new_conf" > "$CONF"
  if ! nginx -t; then
    cp -p "$backup" "$CONF"
    echo "nginx -t failed; $CONF is back as it was (copy kept at $backup)." >&2
    exit 1
  fi
  nginx -s reload
  echo "Added to $CONF (map: $([[ $has_map == no ]] && echo added || echo already there)," \
       "/editor/: $([[ $has_location == no ]] && echo added || echo already there)). Old copy: $backup"
fi

# ── Checks ───────────────────────────────────────────────────────────────────
listen_port=$(sed -nE 's/^[[:space:]]*listen[[:space:]]+(127\.0\.0\.1:)?([0-9]+).*/\2/p' "$CONF" | head -1)
# A reload hands over to new workers over a moment; the old ones answer first.
for _ in 1 2 3 4 5; do
  reply=$(curl -s --max-time 5 "http://127.0.0.1:${listen_port:-8080}/editor/" || true)
  [[ "$reply" == "OK" ]] && break
  sleep 1
done
if [[ "$reply" == "OK" ]]; then
  echo "Editor answers through nginx (http://127.0.0.1:${listen_port:-8080}/editor/ -> OK)."
  echo "Live editing turns on within a minute; the backend log says 'Live editing is on'."
else
  echo "WARNING: http://127.0.0.1:${listen_port:-8080}/editor/ did not answer OK (got: ${reply:0:60}${reply:+…})."
  if ! docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "kamilora-${REGION}-collabora"; then
    echo "  The kamilora-${REGION}-collabora container is not running. It starts with the next"
    echo "  deploy of prod/${REGION}, or: cd $REPO_DIR && REGION=$REGION docker compose -f infra/docker-compose.prod.yml --env-file infra/.env.production up -d collabora"
  fi
  if grep -qsE '^HA_ENABLED=true([[:space:]]|#|$)' "$ENV_FILE"; then
    echo "  This region is on the high-availability layout, which does not run the editor yet."
  fi
  if grep -qsE '^(COLLABORA_URL=[[:space:]]*($|#)|COLLABORA_REPLICAS=0)' "$ENV_FILE"; then
    echo "  $ENV_FILE switches the editor off (COLLABORA_URL= or COLLABORA_REPLICAS=0)."
  fi
fi
