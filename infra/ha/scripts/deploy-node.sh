#!/usr/bin/env bash
# Deploys the checked-out code on ONE VM of a high-availability region. The
# deploy workflow runs it on every database VM of the region (Failover first),
# and `make prod-deploy` runs it by hand. Run from /opt/kamilora/<region>/repo.
#
#   infra/ha/scripts/deploy-node.sh <region>             build, migrate, restart
#   infra/ha/scripts/deploy-node.sh <region> --restart   only re-apply a changed
#                                                        .env.production to the app
#
# What it does depends on what this VM is right now:
#
#   leader    pre-deploy backup -> build -> migrations -> new app -> /health
#             (migrations BEFORE the new code starts, so new code never meets
#             an old schema)
#   standby   build only. The images are ready, so if this VM is promoted the
#             role-watcher starts the same code the leader runs. A standby that
#             misses a deploy refuses to take over (role-watcher's version check).
#
# It never recreates the database layer (db, etcd, HAProxy): a rebuilt db image
# is picked up only by a deliberate rolling restart (README, "Rolling restart").
# It holds the HA lock, so the role-watcher waits instead of racing it.
set -euo pipefail
cd "$(git -C "$(dirname "$(readlink -f "$0")")" rev-parse --show-toplevel)"
# shellcheck source=ha-lib.sh
. infra/ha/scripts/ha-lib.sh
ha_init "${1:?usage: deploy-node.sh <region> [--restart]}"
RESTART_ONLY=0; [ "${2:-}" = --restart ] && RESTART_ONLY=1

[ "$(env_val HA_ENABLED)" = true ] || die "HA_ENABLED is not true in $ENV_FILE: this region deploys the normal way"
ROLE="$(patroni_role)"
[ "$ROLE" != unknown ] || die "this VM's Patroni is not answering ($PG): fix the database layer before deploying"
SHA="$(git rev-parse --short HEAD)"
log "deploying $SHA on $(hostname) ($ROLE)"

if [ "$RESTART_ONLY" = 0 ]; then
  if [ "$ROLE" = leader ]; then
    infra/backup/vm/kamilora-predeploy-backup.sh "$REGION" "before-$SHA"
  fi
  # One image at a time: building them together has run small hosts out of memory.
  for svc in backend celery-worker celery-beat frontend db; do
    $HA build "$svc"
  done
fi

ha_lock 1800
trap ha_unlock EXIT
# Make sure the database layer is up, but never recreate it from a deploy.
$HA up -d --no-recreate db etcd postgres

# The leader may have changed while we were building: ask again.
ROLE="$(patroni_role)"
if [ "$ROLE" != leader ]; then
  log "standby: nothing to start here; the app runs here only if this VM becomes leader"
  exit 0
fi

if [ "$RESTART_ONLY" = 0 ]; then
  log "migrating the database"
  $HA run --rm -T -e PYTHONPATH=/app/app backend alembic upgrade head
fi
log "starting $SHA"
# shellcheck disable=SC2086
$HA up -d $HA_APP_SERVICES
for _ in $(seq 1 30); do backend_healthy && break; sleep 3; done
backend_healthy || die "the backend is not healthy after the deploy (docker logs kamilora-$REGION-backend)"
log "ok: $SHA is live on $(hostname)"
