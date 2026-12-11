#!/usr/bin/env bash
# shellcheck disable=SC2034,SC2209  # these variables are read by the sourced role-watcher.sh
# Unit test of role-watcher.sh's decisions, with Docker, systemd and Patroni
# replaced by fakes. Runs anywhere, in about a second:
#
#   infra/ha/test/role-watcher-test.sh
#
# Each scenario feeds the watcher a sequence of answers from "Patroni" and
# checks what it did to the app, the tunnel and the alerts.
set -uo pipefail
KAMILORA_HA_WATCHER_SOURCE_ONLY=1
# shellcheck source=../scripts/role-watcher.sh
. "$(dirname "$(readlink -f "$0")")/../scripts/role-watcher.sh"
REGION=test; ENV_FILE=/dev/null

# ── Fakes ───────────────────────────────────────────────────────────────────
reset_world() {
  STATE=""; LAST_ROLE=""; STREAK=0; GUARD_REASON=""
  ROLE=standby; APP=0; TUNNEL=0; HEALTHY=1; GUARD=1; LOCKED=0; MIGRATE_OK=1; LAST_MIGRATE_TRY=0; HA_ON=1
  ACTIONS=(); NOTES=()
}
patroni_role() { echo "$ROLE"; }
ha_enabled() { [ "$HA_ON" = 1 ]; }
app_missing() { [ "$APP" = 1 ] || echo "backend frontend celery-beat"; }
app_any_running() { [ "$APP" = 1 ]; }
app_start() { [ "$LOCKED" = 1 ] && return 1; ACTIONS+=("app_start"); APP=1; }
app_stop() { [ "$LOCKED" = 1 ] && return 1; ACTIONS+=("app_stop"); APP=0; }
tunnel_service() { echo cloudflared; }
tunnel_active() { [ "$TUNNEL" = 1 ]; }
tunnel_start() { ACTIONS+=("tunnel_start"); TUNNEL=1; }
tunnel_stop() { ACTIONS+=("tunnel_stop"); TUNNEL=0; }
backend_healthy() { [ "$HEALTHY" = 1 ]; }
# GUARD: 1 = versions match, 0 = this VM missed a deploy, behind = database behind the code
guard_ok() {
  case "$GUARD" in 1) return 0 ;; behind) CODE_HEADS=new; DB_VERSION=old; return 2 ;; esac
  GUARD_REASON="missed a deploy"; return 1
}
db_migrate() { [ "$LOCKED" = 1 ] && return 3; ACTIONS+=("migrate"); [ "$MIGRATE_OK" = 1 ] || return 1; GUARD=1; }
notify() { NOTES+=("$*"); }
log() { :; }
write_state() { :; }

rounds() { local r; for r in "$@"; do ROLE="$r"; reconcile_once; done; }

failures=0
check() {
  local what="$1" got="$2" want="$3"
  if [ "$got" = "$want" ]; then printf '  \033[32mPASS\033[0m %s\n' "$what"
  else printf '  \033[31mFAIL\033[0m %s\n         got:  %s\n         want: %s\n' "$what" "$got" "$want"; failures=$((failures + 1)); fi
}
acts() { local IFS=,; echo "${ACTIONS[*]}"; }

echo "== a standby VM stays quiet"
reset_world; rounds standby standby standby standby
check "nothing started" "$(acts)" ""
check "state" "$STATE" standby
check "no alert for the first decision" "${#NOTES[@]}" 0

echo "== becoming leader starts the app, then the tunnel"
reset_world; rounds standby standby standby leader
check "one 'leader' answer is not enough" "$(acts)" ""
rounds leader
check "second answer: app, then tunnel" "$(acts)" "app_start,tunnel_start"
check "state" "$STATE" active
check "one alert" "${#NOTES[@]}" 1

echo "== the tunnel waits for a healthy backend"
reset_world; HEALTHY=0; rounds leader leader leader
check "app started, tunnel held back" "$(acts)" "app_start"
HEALTHY=1; rounds leader
check "tunnel once healthy" "$(acts)" "app_start,tunnel_start"

echo "== one or two bad answers don't take the site down"
reset_world; rounds leader leader unknown unknown leader standby leader
check "still active" "$STATE" active
check "nothing stopped" "$(acts)" "app_start,tunnel_start"

echo "== three non-leader answers in a row: tunnel off first, then the app"
reset_world; rounds leader leader unknown unknown unknown
check "stopped in that order" "$(acts)" "app_start,tunnel_start,tunnel_stop,app_stop"
check "state" "$STATE" standby

echo "== restarting the watcher on a running leader interrupts nothing"
reset_world; APP=1; TUNNEL=1; rounds leader leader leader
check "no stop, no start" "$(acts)" ""
check "state" "$STATE" active

echo "== a leader that missed a deploy refuses to serve, and says why"
reset_world; GUARD=0; rounds leader leader leader leader
check "nothing started" "$(acts)" ""
check "state" "$STATE" blocked
check "one alert, with the reason" "${NOTES[*]}" "BLOCKED: this VM's database is leader but it will not serve: missed a deploy"
GUARD=1; rounds leader
check "fixed (deployed): it takes over" "$STATE" active
check "app and tunnel" "$(acts)" "app_start,tunnel_start"

echo "== the version check gates promotion only: a deploy on the active leader doesn't stop it"
reset_world; rounds leader leader; GUARD=0; rounds leader leader leader
check "still active" "$STATE" active
check "nothing stopped" "$(acts)" "app_start,tunnel_start"

echo "== a stopped app on the leader is started again"
reset_world; rounds leader leader; APP=0; rounds leader
check "restarted" "$(acts)" "app_start,tunnel_start,app_start"

echo "== a deploy holding the lock delays the watcher, nothing more"
reset_world; LOCKED=1; rounds leader leader leader
check "waited" "$(acts)" ""
check "state already active" "$STATE" active
LOCKED=0; rounds leader
check "started once the lock is free" "$(acts)" "app_start,tunnel_start"

echo "== an interrupted deploy (database behind the code): migrate, then take over"
reset_world; GUARD=behind; rounds leader leader
check "migrated before starting" "$(acts)" "migrate,app_start,tunnel_start"
check "state" "$STATE" active

echo "== a failing migration blocks, alerts once, and isn't retried every round"
reset_world; GUARD=behind; MIGRATE_OK=0; rounds leader leader leader leader leader
check "one attempt, nothing started" "$(acts)" "migrate"
check "state" "$STATE" blocked
check "one alert" "${#NOTES[@]}" 1

echo "== a deploy holding the lock: the watcher leaves the migration to it"
reset_world; GUARD=behind; LOCKED=1; rounds leader leader leader
check "no migration, nothing started" "$(acts)" ""
LOCKED=0; GUARD=1; rounds leader
check "deploy finished: takes over" "$(acts)" "app_start,tunnel_start"

echo "== installed before the region moves to Patroni: changes nothing"
reset_world; HA_ON=0; APP=1; TUNNEL=1; rounds unknown unknown unknown unknown
check "the running site is left alone" "$(acts)" ""
check "state" "$STATE" idle
HA_ON=1; APP=1; TUNNEL=1; rounds leader leader
check "after the move: picks up the running site without restarting it" "$(acts)" ""
check "state" "$STATE" active

echo "== split brain is impossible here: an old leader's watcher stops everything"
reset_world; rounds leader leader standby standby standby
check "demoted cleanly" "$(acts)" "app_start,tunnel_start,tunnel_stop,app_stop"
check "two alerts (up, down)" "${#NOTES[@]}" 2

echo
if [ "$failures" -eq 0 ]; then echo "== all checks passed"; else echo "== $failures check(s) failed"; exit 1; fi
