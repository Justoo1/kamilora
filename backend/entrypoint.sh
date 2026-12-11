#!/bin/sh
set -e

VERSIONS_DIR="/app/app/alembic/versions"

# Count migration files (excluding __init__.py)
MIGRATION_COUNT=$(find "$VERSIONS_DIR" -maxdepth 1 -name "*.py" ! -name "__init__.py" | wc -l)

if [ "$MIGRATION_COUNT" -eq 0 ]; then
    if [ "$APP_ENV" = "development" ]; then
        echo "No migrations found — generating initial schema..."
        alembic stamp base
        alembic revision --autogenerate -m "initial schema"
    else
        echo "ERROR: No migration files found. Commit migrations to git before deploying." >&2
        exit 1
    fi
fi

echo "Running alembic upgrade head..."
alembic upgrade head

exec "$@"
