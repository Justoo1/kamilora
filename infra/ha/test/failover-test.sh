#!/usr/bin/env bash
# shellcheck disable=SC2015  # `check && pass || fail`: pass never fails
# End-to-end failover test on this machine, against test/docker-compose.test.yml.
#
#   infra/ha/test/failover-test.sh            (needs the kamilora-patroni:test image:
#   docker build -f infra/ha/patroni.Dockerfile -t kamilora-patroni:test infra/ha)
#
# 1. A fresh cluster bootstraps; the app role and database exist; sort order is code point.
# 2. Writes through HAProxy ("postgres:5432", as the app connects) reach the standby synchronously.
# 3. The leader's container is killed; the standby takes over; HAProxy follows;
#    no committed row is lost; writes work again.
# 4. The old leader comes back and rejoins as a replica of the new one, with every row.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
DC="docker compose -f docker-compose.test.yml"
NET=kamilora-hatest_default
pass() { printf '  \033[32mPASS\033[0m %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; $DC logs --tail 40 db-a db-b postgres || true; exit 1; }
# psql as the app does: through HAProxy, as the app role.
app_sql() { docker run --rm --network "$NET" -e PGPASSWORD=kamilora_pass postgres:16-alpine \
  psql -h postgres -U kamilora_user -d kamilora_db -X -Atq -v ON_ERROR_STOP=1 -c "$1"; }
node_sql() { $DC exec -T "$1" psql -U kamilora_user -d kamilora_db -X -Atq -c "$2"; }
leader() { $DC exec -T "$1" curl -fsS http://127.0.0.1:8008/cluster 2>/dev/null \
  | python3 -c 'import json,sys; print(next((m["name"] for m in json.load(sys.stdin)["members"] if m["role"]=="leader"), ""))'; }
wait_for() { local what="$1" secs="$2"; shift 2; for _ in $(seq 1 "$secs"); do "$@" > /dev/null 2>&1 && return 0; sleep 1; done; fail "$what (waited ${secs}s)"; }

trap '$DC down -v > /dev/null 2>&1 || true' EXIT
$DC down -v > /dev/null 2>&1 || true
echo "== starting 3 etcd voters, 2 database nodes, HAProxy"
$DC up -d > /dev/null 2>&1

echo "== 1. bootstrap"
wait_for "a leader is elected" 90 bash -c "[ -n \"\$($(declare -f leader); DC='$DC'; leader db-a)\" ]"
LEADER="$(leader db-a)"; STANDBY=db-b; [ "$LEADER" = db-b ] && STANDBY=db-a
pass "leader is $LEADER"
wait_for "the app role can log in through HAProxy" 60 app_sql "SELECT 1"
pass "app role and database created by post-bootstrap; reachable through HAProxy"
[ "$(app_sql "SELECT rolsuper FROM pg_roles WHERE rolname = current_user")" = f ] && pass "app role is not a superuser" || fail "app role is a superuser"
ORDER="$(app_sql "SELECT string_agg(x, ' ' ORDER BY x) FROM (VALUES ('b'),('B'),('a'),('_z'),('A')) v(x)")"
[ "$ORDER" = "A B _z a b" ] && pass "text sorts by code point, as the old Alpine database did ($ORDER)" || fail "sort order changed: $ORDER"

echo "== 2. writes replicate synchronously"
wait_for "the standby is streaming" 90 bash -c "[ \"\$($DC exec -T $LEADER psql -U postgres -Atqc \"SELECT count(*) FROM pg_stat_replication WHERE sync_state = 'sync'\")\" = 1 ]"
pass "$STANDBY is the synchronous standby"
app_sql "CREATE TABLE audit_probe (id serial PRIMARY KEY, note text)"
app_sql "INSERT INTO audit_probe (note) SELECT 'before failover ' || g FROM generate_series(1, 500) g"
[ "$(node_sql "$STANDBY" "SELECT count(*) FROM audit_probe")" = 500 ] && pass "all 500 rows already on $STANDBY" || fail "standby is missing rows"

echo "== 3. kill the leader ($LEADER)"
START=$SECONDS
$DC kill "$LEADER" > /dev/null 2>&1
wait_for "$STANDBY becomes leader" 90 bash -c "[ \"\$($(declare -f leader); DC='$DC'; leader $STANDBY)\" = $STANDBY ]"
pass "$STANDBY promoted after $((SECONDS - START))s"
wait_for "HAProxy routes writes to the new leader" 30 app_sql "INSERT INTO audit_probe (note) VALUES ('after failover')"
pass "writes work through HAProxy again after $((SECONDS - START))s"
[ "$(app_sql "SELECT count(*) FROM audit_probe WHERE note LIKE 'before failover %'")" = 500 ] && pass "no committed row lost (500/500)" || fail "rows lost in failover"

echo "== 4. the old leader comes back"
$DC start "$LEADER" > /dev/null 2>&1
wait_for "$LEADER rejoins as a replica" 120 bash -c "[ \"\$($DC exec -T $LEADER curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8008/replica)\" = 200 ]"
pass "$LEADER rejoined as a replica of $STANDBY"
wait_for "$LEADER has caught up" 60 bash -c "[ \"\$($DC exec -T $LEADER psql -U kamilora_user -d kamilora_db -Atqc 'SELECT count(*) FROM audit_probe')\" = 501 ]"
pass "$LEADER has all 501 rows"
echo "== all checks passed"
