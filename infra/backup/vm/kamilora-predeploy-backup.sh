#!/usr/bin/env bash
# Takes a verified database dump on the region VM itself, before a deploy runs
# its migrations. This is the undo for a bad migration: restore it with
# infra/backup/README.md "Undo a bad deploy".
#
#   kamilora-predeploy-backup.sh <region> [label]
#
# Keeps the newest $KEEP dumps (default 5) in $BACKUP_DIR
# (default /opt/kamilora/<region>/backups/predeploy). These stay on the VM's own
# disk, so they are an undo button, not a backup: the nightly copy on the
# backup drive is the backup.
#
# A region whose postgres container isn't running yet (a first deploy) is
# skipped with a warning instead of failing the deploy.
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
# shellcheck source=../lib.sh
. "$HERE/../lib.sh"

REGION="${1:-}"; LABEL="${2:-manual}"
check_region "$REGION"
[[ "$LABEL" =~ ^[A-Za-z0-9._-]{1,40}$ ]] || die "label may use letters, digits, '.', '_' and '-' only"
CONTAINER="${PG_CONTAINER:-kamilora-$REGION-postgres}"
BACKUP_DIR="${BACKUP_DIR:-${KAMILORA_ROOT:-/opt/kamilora}/$REGION/backups/predeploy}"
KEEP="${KEEP:-5}"

if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" != true ]; then
  log "warning: $CONTAINER is not running; nothing to back up (first deploy?)"
  exit 0
fi

umask 077
mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BASE="$BACKUP_DIR/$REGION-$STAMP-$LABEL"

PG_CONTAINER="$CONTAINER" "$HERE/kamilora-db-dump.sh" "$REGION" meta > "$BASE.meta"
DB_BYTES="$(awk -F'\t' '$1=="db_size_bytes"{print $2}' "$BASE.meta")"
FREE_BYTES="$(df -PB1 "$BACKUP_DIR" | awk 'NR==2{print $4}')"
# A compressed dump is normally far smaller than the live database; requiring
# free space of at least the database's size leaves a wide margin.
if [ -n "$DB_BYTES" ] && [ "$FREE_BYTES" -lt "$DB_BYTES" ]; then
  rm -f "$BASE.meta"
  die "only $(human_size "$FREE_BYTES") free in $BACKUP_DIR; the database is $(human_size "$DB_BYTES")"
fi

log "dumping $REGION ($(human_size "${DB_BYTES:-0}")) to $BASE.dump"
PG_CONTAINER="$CONTAINER" "$HERE/kamilora-db-dump.sh" "$REGION" dump > "$BASE.dump.partial"

# A dump that pg_restore can't list is not a backup.
docker exec -i "$CONTAINER" pg_restore --list < "$BASE.dump.partial" > /dev/null \
  || { rm -f "$BASE.dump.partial" "$BASE.meta"; die "pg_restore could not read the new dump"; }
mv "$BASE.dump.partial" "$BASE.dump"
(cd "$BACKUP_DIR" && sha256sum "$(basename "$BASE.dump")" > "$(basename "$BASE.sha256")")

# Keep the newest $KEEP.
# Names start with a sortable UTC stamp, so name order is age order.
mapfile -t old < <(find "$BACKUP_DIR" -maxdepth 1 -name "$REGION-*.dump" | sort -r | tail -n +"$((KEEP + 1))")
for f in "${old[@]}"; do rm -f "$f" "${f%.dump}.meta" "${f%.dump}.sha256"; done

log "ok: $BASE.dump ($(human_size "$(stat -c %s "$BASE.dump")"))"
