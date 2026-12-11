#!/usr/bin/env bash
# Weekly (the Friday drive swap): copies everything on the backup drive onto
# the off-site drive, checks the copy, then locks the off-site drive so it can
# be unplugged and taken away.
#
#   kamilora-backup-mirror.sh [--eject]
#
# Before running: plug in the off-site drive and unlock it, e.g.
#   sudo cryptsetup open /dev/disk/by-label/KAMILORA-OFFSITE-2 kamilora-offsite
#   sudo mount /dev/mapper/kamilora-offsite /mnt/offsite
# --eject unmounts and locks it again afterwards (needs sudo rights for
# umount and cryptsetup).
#
# Settings: BACKUP_ROOT (default /mnt/backup), OFFSITE_ROOT (default /mnt/offsite),
# OFFSITE_MAPPER (default kamilora-offsite), KUMA_PUSH_URL_MIRROR, from
# $CONF_DIR/mirror.conf if it exists.
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
# shellcheck source=../lib.sh
. "$HERE/../lib.sh"

CONF="${CONF_DIR:-/etc/kamilora-backup}/mirror.conf"
# shellcheck source=/dev/null
[ -r "$CONF" ] && . "$CONF"
BACKUP_ROOT="${BACKUP_ROOT:-/mnt/backup}"
OFFSITE_ROOT="${OFFSITE_ROOT:-/mnt/offsite}"
OFFSITE_MAPPER="${OFFSITE_MAPPER:-kamilora-offsite}"
# shellcheck disable=SC2034  # read by kuma_push in lib.sh
KUMA_PUSH_URL="${KUMA_PUSH_URL_MIRROR:-}"
EJECT=0; [ "${1:-}" = --eject ] && EJECT=1

on_exit() { local rc=$?; [ "$rc" -eq 0 ] || kuma_push down "off-site mirror failed"; }
trap on_exit EXIT

if [ "${ALLOW_UNMOUNTED:-0}" != 1 ]; then
  mountpoint -q "$BACKUP_ROOT" || die "$BACKUP_ROOT (the backup drive) is not mounted"
  mountpoint -q "$OFFSITE_ROOT" || die "$OFFSITE_ROOT is not mounted: plug in and unlock the off-site drive first"
fi
[ "${ALLOW_UNMOUNTED:-0}" = 1 ] || [ "$(stat -c %d "$BACKUP_ROOT")" != "$(stat -c %d "$OFFSITE_ROOT")" ] || die "both paths are the same drive"

# Wait for any running backup jobs, so the copy is never taken mid-write.
for lock in "$BACKUP_ROOT"/db/*/.lock "$BACKUP_ROOT"/uploads/*/.lock; do
  [ -e "$lock" ] || continue
  exec 8>"$lock"; flock -w 3600 8 || die "a backup job held $lock for over an hour"; exec 8>&-
done

# The mirror deletes what the source no longer has. If the backup drive was
# wiped or swapped for an empty one, that would wipe the off-site copy too, so
# refuse when the source holds far fewer dumps than the copy.
SRC_N="$({ find "$BACKUP_ROOT/db" -name '*.dump' 2>/dev/null || true; } | wc -l)"
DST_N="$({ find "$OFFSITE_ROOT/db" -name '*.dump' 2>/dev/null || true; } | wc -l)"
if [ "$SRC_N" -lt $((DST_N / 2)) ] && [ "${FORCE:-0}" != 1 ]; then
  die "the backup drive has $SRC_N dumps but the off-site drive has $DST_N; refusing to mirror (FORCE=1 to override after checking why)"
fi

# Check every database dump against its checksum: on the backup drive BEFORE
# copying (so a damaged file never replaces a good off-site copy), and on the
# off-site drive after.
verify_dumps() {
  local root="$1" bad=0 sum
  while IFS= read -r -d '' sum; do
    (cd "$(dirname "$sum")" && sha256sum --quiet -c "$(basename "$sum")") || { log "checksum failed: $sum"; bad=1; }
  done < <(find "$root/db" -name '*.sha256' -print0 2>/dev/null)
  return "$bad"
}

START=$SECONDS
verify_dumps "$BACKUP_ROOT" || die "the backup drive has damaged dumps; nothing was copied. Fix or remove them first"
log "mirroring $BACKUP_ROOT -> $OFFSITE_ROOT"
rsync -aH --delete-after --exclude '.lock' --exclude '*.partial' "$BACKUP_ROOT/" "$OFFSITE_ROOT/"
verify_dumps "$OFFSITE_ROOT" || die "the off-site copy has damaged files; do not take this drive away"

date -u +%Y-%m-%dT%H:%M:%SZ > "$OFFSITE_ROOT/MIRRORED_AT"
sync
log "ok: off-site copy verified in $((SECONDS - START))s"
kuma_push up "off-site mirror ok"

if [ "$EJECT" = 1 ]; then
  sudo umount "$OFFSITE_ROOT"
  sudo cryptsetup close "$OFFSITE_MAPPER"
  log "off-site drive locked; safe to unplug"
else
  log "unmount and lock it before unplugging: sudo umount $OFFSITE_ROOT && sudo cryptsetup close $OFFSITE_MAPPER"
fi
