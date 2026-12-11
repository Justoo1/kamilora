#!/usr/bin/env bash
# Streams one region's database to stdout. Runs ON the region VM.
#
#   kamilora-db-dump.sh <region> dump   pg_dump custom format (-Fc) to stdout
#   kamilora-db-dump.sh <region> meta   key<TAB>value lines describing the database
#
# The backup machine calls it over SSH with a key that is locked to this
# script (authorized_keys `command="…kamilora-db-dump.sh",restrict`), so that key can
# take backups and do nothing else. In that mode the arguments arrive in
# SSH_ORIGINAL_COMMAND and are checked against the two actions above.
#
# Database name and user come from the postgres container's own environment
# (POSTGRES_USER / POSTGRES_DB), so the backup user never needs to read
# infra/.env.production and the secrets in it.
#
# Overrides, for local use only (an SSH session cannot pass them):
#   KAMILORA_ROOT      default /opt/kamilora (only used to report the deployed git SHA)
#   PG_CONTAINER  default kamilora-<region>-postgres (container_name in docker-compose.prod.yml)
set -euo pipefail
# shellcheck source=../lib.sh
. "$(dirname "$(readlink -f "$0")")/../lib.sh"

if [ $# -eq 0 ] && [ -n "${SSH_ORIGINAL_COMMAND:-}" ]; then
  read -r -a args <<<"$SSH_ORIGINAL_COMMAND"
  [ "${#args[@]}" -eq 2 ] || die "expected '<region> dump|meta'"
  set -- "${args[@]}"
  unset PG_CONTAINER
  KAMILORA_ROOT=/opt/kamilora
fi

REGION="${1:-}"; ACTION="${2:-}"
check_region "$REGION"
case "$ACTION" in dump|meta) ;; *) die "action must be 'dump' or 'meta' (got '$ACTION')" ;; esac

CONTAINER="${PG_CONTAINER:-kamilora-$REGION-postgres}"
[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" = true ] \
  || die "container $CONTAINER is not running"

case "$ACTION" in
  dump)
    # --no-owner/--no-privileges: restorable into any database and role,
    # which is what a restore test or a recovery database needs.
    exec docker exec "$CONTAINER" sh -c \
      'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges'
    ;;
  meta)
    printf 'region\t%s\n' "$REGION"
    printf 'taken_at\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'git_sha\t%s\n' "$(git -C "${KAMILORA_ROOT:-/opt/kamilora}/$REGION/repo" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    docker exec -i "$CONTAINER" sh -c \
      'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -X -At -F "	" -v ON_ERROR_STOP=1' <<'SQL'
SELECT 'server_version', current_setting('server_version')
UNION ALL SELECT 'db_size_bytes', pg_database_size(current_database())::text
UNION ALL SELECT 'tables', count(*)::text FROM information_schema.tables
          WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
UNION ALL SELECT 'alembic_version', coalesce((SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version), '')
UNION ALL SELECT 'users', (SELECT count(*) FROM users)::text
UNION ALL SELECT 'companies', (SELECT count(*) FROM companies)::text;
SQL
    ;;
esac
