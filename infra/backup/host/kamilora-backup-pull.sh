#!/usr/bin/env bash
# Nightly: pulls one region's database dump onto the backup drive. Runs on the
# backup machine (systemd timer kamilora-backup@<region>.timer).
#
#   kamilora-backup-pull.sh <region>
#
# Settings come from $CONF_DIR/<region>.conf (default /etc/kamilora-backup), see
# kamilora-backup.conf.example. Layout on the drive:
#
#   $BACKUP_ROOT/db/<region>/daily/<region>-<stamp>.{dump,meta,sha256}
#   $BACKUP_ROOT/db/<region>/monthly/<region>-<YYYY-MM>.{dump,meta,sha256}   (hard links)
#
# The VM is reached over SSH with a key that can only run kamilora-db-dump.sh,
# so this machine pulls backups and the VMs have no way to reach the drive.
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
# shellcheck source=../lib.sh
. "$HERE/../lib.sh"

REGION="${1:-}"
check_region "$REGION"
CONF="${CONF_DIR:-/etc/kamilora-backup}/$REGION.conf"
[ -r "$CONF" ] || die "missing $CONF (copy kamilora-backup.conf.example)"
# shellcheck source=/dev/null
. "$CONF"
: "${SSH_TARGET:?SSH_TARGET not set in $CONF}" "${BACKUP_ROOT:?BACKUP_ROOT not set in $CONF}"
RETENTION_DAYS="${RETENTION_DAYS:-35}"
RETENTION_MONTHS="${RETENTION_MONTHS:-12}"
PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"
# shellcheck disable=SC2034  # read by kuma_push in lib.sh
KUMA_PUSH_URL="${KUMA_PUSH_URL_BACKUP:-}"

if [ "$RETENTION_MONTHS" -lt 1 ] || [ "$RETENTION_DAYS" -lt 1 ]; then die "RETENTION_DAYS and RETENTION_MONTHS must be at least 1"; fi

BASE=""
on_exit() {
  local rc=$?
  [ -n "$BASE" ] && rm -f "$BASE".*.partial
  [ "$rc" -eq 0 ] || kuma_push down "kamilora-$REGION backup failed (journalctl -u kamilora-backup@$REGION)"
}
trap on_exit EXIT

if [ "${ALLOW_UNMOUNTED:-0}" != 1 ] && ! mountpoint -q "$BACKUP_ROOT"; then
  die "$BACKUP_ROOT is not mounted: is the backup drive plugged in and unlocked?"
fi

DIR="$BACKUP_ROOT/db/$REGION"
mkdir -p "$DIR/daily" "$DIR/monthly"
exec 9>"$DIR/.lock"
flock -n 9 || die "another backup of $REGION is still running"
umask 077

# Fetch over SSH from $TARGET; TARGET=local runs the VM script on this machine
# instead (for testing against a local stack only).
fetch() {
  if [ "$TARGET" = local ]; then
    "$HERE/../vm/kamilora-db-dump.sh" "$REGION" "$1"
  else
    ssh -o BatchMode=yes -o ConnectTimeout=20 ${SSH_KEY:+-i "$SSH_KEY"} "$TARGET" "$REGION $1"
  fi
}

# SSH_TARGET may list several VMs, space-separated: on a high-availability
# region, the Failover then the Main. The first that answers is used for both
# the facts and the dump, so a backup still happens with either VM down (and a
# dump from the standby puts no load on the live database).
TARGET=""
for t in $SSH_TARGET; do
  if TARGET="$t" fetch meta > /dev/null 2>&1; then TARGET="$t"; break; fi
  log "warning: $t did not answer; trying the next target"
done
[ -n "$TARGET" ] || die "none of SSH_TARGET answered: $SSH_TARGET"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BASE="$DIR/daily/$REGION-$STAMP"
START=$SECONDS

fetch meta > "$BASE.meta.partial"
fetch dump > "$BASE.dump.partial"

# Verify before keeping it: pg_restore must be able to read the whole archive.
docker run --rm -i "$PG_IMAGE" pg_restore --list < "$BASE.dump.partial" > /dev/null \
  || die "pg_restore could not read the dump from $TARGET"
mv "$BASE.meta.partial" "$BASE.meta"
mv "$BASE.dump.partial" "$BASE.dump"
(cd "$DIR/daily" && sha256sum "$(basename "$BASE.dump")" > "$(basename "$BASE.sha256")")

# The first good dump of each month is also the monthly archive. Hard links:
# no extra space, and deleting the daily copy later leaves the monthly intact.
MONTH="$(date -u +%Y-%m)"
if [ ! -e "$DIR/monthly/$REGION-$MONTH.dump" ]; then
  for ext in dump meta; do ln "$BASE.$ext" "$DIR/monthly/$REGION-$MONTH.$ext"; done
  # Its own checksum file: the daily one names the daily file, which retention deletes.
  sed "s|  .*\$|  $REGION-$MONTH.dump|" "$BASE.sha256" > "$DIR/monthly/$REGION-$MONTH.sha256"
  log "kept as the $MONTH monthly archive"
fi

# Retention. Daily by age; monthly by count, oldest first.
find "$DIR/daily" -maxdepth 1 -type f -name "$REGION-*" -mtime +"$RETENTION_DAYS" -delete
mapfile -t old < <(find "$DIR/monthly" -maxdepth 1 -name "$REGION-*.dump" | sort | head -n -"$RETENTION_MONTHS")
for f in "${old[@]}"; do rm -f "$f" "${f%.dump}.meta" "${f%.dump}.sha256"; done

SIZE="$(human_size "$(stat -c %s "$BASE.dump")")"
log "ok: $BASE.dump from $TARGET ($SIZE in $((SECONDS - START))s)"
kuma_push up "kamilora-$REGION $STAMP $SIZE"
