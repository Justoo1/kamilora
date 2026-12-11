#!/usr/bin/env bash
# Nightly: downloads a region's uploaded files from Cloudflare R2 onto the
# backup drive. One way only, R2 -> drive: nothing is ever written to R2.
#
#   kamilora-uploads-pull.sh <region>
#
# R2 holds the only copy of the files users upload, and it is the live store,
# not a backup. `rclone copy` never deletes on the drive, so a file deleted from
# R2 stays in current/. A file overwritten in R2 keeps its old version under
# changed/<date>/ for RETENTION_MONTHS.
#
# Needs an rclone remote (RCLONE_REMOTE, default "r2") set up with a READ-ONLY
# R2 API token, and R2_BUCKET in the region's conf.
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
: "${BACKUP_ROOT:?BACKUP_ROOT not set in $CONF}" "${R2_BUCKET:?R2_BUCKET not set in $CONF}"
RCLONE_REMOTE="${RCLONE_REMOTE:-r2}"
RETENTION_MONTHS="${RETENTION_MONTHS:-12}"
# shellcheck disable=SC2034  # read by kuma_push in lib.sh
KUMA_PUSH_URL="${KUMA_PUSH_URL_UPLOADS:-}"

on_exit() { local rc=$?; [ "$rc" -eq 0 ] || kuma_push down "kamilora-$REGION uploads copy failed (journalctl -u kamilora-uploads@$REGION)"; }
trap on_exit EXIT

if [ "${ALLOW_UNMOUNTED:-0}" != 1 ] && ! mountpoint -q "$BACKUP_ROOT"; then
  die "$BACKUP_ROOT is not mounted: is the backup drive plugged in and unlocked?"
fi
command -v rclone > /dev/null || die "rclone is not installed"

DIR="$BACKUP_ROOT/uploads/$REGION"
mkdir -p "$DIR/current" "$DIR/changed"
exec 9>"$DIR/.lock"
flock -n 9 || die "another uploads copy of $REGION is still running"
umask 077

TODAY="$(date -u +%F)"
rclone copy "$RCLONE_REMOTE:$R2_BUCKET" "$DIR/current" \
  --backup-dir "$DIR/changed/$TODAY" \
  --transfers 8 --checkers 16 --fast-list --stats-one-line --stats 0 -v

# Old versions of overwritten files: keep RETENTION_MONTHS.
find "$DIR/changed" -mindepth 1 -maxdepth 1 -type d -mtime +"$((RETENTION_MONTHS * 31))" -exec rm -rf {} +
find "$DIR/changed" -mindepth 1 -maxdepth 1 -type d -empty -delete

COUNT="$(find "$DIR/current" -type f | wc -l)"
SIZE="$(du -sb "$DIR/current" | cut -f1)"
log "ok: $COUNT files, $(human_size "$SIZE") in $DIR/current"
kuma_push up "kamilora-$REGION uploads: $COUNT files, $(human_size "$SIZE")"
