#!/usr/bin/env bash
# Weekly: proves the newest dump of a region actually restores. Runs on the
# backup machine (systemd timer kamilora-restore-test@<region>.timer).
#
#   kamilora-restore-test.sh <region> [dump-file]
#
# Restores into a throwaway postgres container (same image as production),
# then checks against the .meta recorded when the dump was taken:
#   - pg_restore finishes with no errors
#   - same number of tables
#   - same Alembic revision
#   - users and companies are not empty
# Every run appends one line to $BACKUP_ROOT/restore-tests.log: that file is
# the record of tested restores the validation docs ask for.
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
# shellcheck source=../lib.sh
. "$HERE/../lib.sh"

REGION="${1:-}"
check_region "$REGION"
CONF="${CONF_DIR:-/etc/kamilora-backup}/$REGION.conf"
[ -r "$CONF" ] || die "missing $CONF"
# shellcheck source=/dev/null
. "$CONF"
: "${BACKUP_ROOT:?BACKUP_ROOT not set in $CONF}"
PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"
# shellcheck disable=SC2034  # read by kuma_push in lib.sh
KUMA_PUSH_URL="${KUMA_PUSH_URL_RESTORE:-}"

DUMP="${2:-$({ ls -1t "$BACKUP_ROOT/db/$REGION/daily/$REGION"-*.dump 2>/dev/null || true; } | head -n 1)}"
if [ -z "$DUMP" ] || [ ! -r "$DUMP" ]; then die "no dump found for $REGION under $BACKUP_ROOT/db/$REGION/daily"; fi
META="${DUMP%.dump}.meta"
[ -r "$META" ] || die "missing $META"
meta() { awk -F'\t' -v k="$1" '$1==k{print $2}' "$META"; }

NAME="kamilora-restoretest-$REGION-$$"
RESULT="FAIL"; DETAIL="did not finish"; START=$SECONDS
on_exit() {
  local rc=$?
  docker rm -f "$NAME" > /dev/null 2>&1 || true
  [ "$rc" -eq 0 ] || RESULT="FAIL"
  printf '%s\t%s\t%s\t%s\t%ss\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$REGION" "$(basename "$DUMP")" \
    "$RESULT" "$((SECONDS - START))" "$DETAIL" >> "$BACKUP_ROOT/restore-tests.log"
  if [ "$RESULT" = PASS ]; then kuma_push up "kamilora-$REGION restore ok: $DETAIL"
  else kuma_push down "kamilora-$REGION restore FAILED: $DETAIL"; fi
}
trap on_exit EXIT

# sha256 first: a dump that changed on the drive is corrupt, whatever it restores to.
SUM="${DUMP%.dump}.sha256"
if [ -r "$SUM" ]; then
  (cd "$(dirname "$DUMP")" && sha256sum --quiet -c "$(basename "$SUM")") \
    || { DETAIL="checksum mismatch"; die "$DUMP does not match its checksum"; }
fi

log "restoring $(basename "$DUMP") into a throwaway $PG_IMAGE container"
docker run -d --name "$NAME" -e POSTGRES_USER=restore -e POSTGRES_PASSWORD=restore \
  -e POSTGRES_DB=restore "$PG_IMAGE" > /dev/null
for _ in $(seq 1 60); do
  docker exec "$NAME" pg_isready -U restore -d restore -q 2>/dev/null && break
  sleep 1
done
# The entrypoint restarts postgres once after init; wait for a real query.
for _ in $(seq 1 30); do
  docker exec "$NAME" psql -U restore -d restore -Atqc 'SELECT 1' > /dev/null 2>&1 && break
  sleep 1
done

ERRFILE="$(mktemp)"
if ! docker exec -i "$NAME" pg_restore -U restore -d restore --no-owner --no-privileges --exit-on-error < "$DUMP" 2> "$ERRFILE"; then
  DETAIL="pg_restore error: $(head -c 300 "$ERRFILE" | tr '\n' ' ')"
  rm -f "$ERRFILE"
  die "$DETAIL"
fi
rm -f "$ERRFILE"

q() { docker exec "$NAME" psql -U restore -d restore -X -Atqc "$1"; }
TABLES="$(q "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
ALEMBIC="$(q "SELECT coalesce(string_agg(version_num, ',' ORDER BY version_num), '') FROM alembic_version")"
USERS="$(q "SELECT count(*) FROM users")"
COMPANIES="$(q "SELECT count(*) FROM companies")"

problems=()
[ "$TABLES" = "$(meta tables)" ] || problems+=("tables $TABLES, expected $(meta tables)")
[ "$ALEMBIC" = "$(meta alembic_version)" ] || problems+=("alembic $ALEMBIC, expected $(meta alembic_version)")
[ "$USERS" -gt 0 ] || problems+=("users table is empty")
[ "$COMPANIES" -gt 0 ] || problems+=("companies table is empty")

if [ "${#problems[@]}" -gt 0 ]; then
  DETAIL="$(printf '%s; ' "${problems[@]}")"; DETAIL="${DETAIL%; }"
  die "$DETAIL"
fi
RESULT="PASS"
DETAIL="$TABLES tables, alembic $ALEMBIC, $USERS users, $COMPANIES companies"
log "ok: $DETAIL"
