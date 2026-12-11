#!/bin/bash
# Run by Patroni once, right after it creates a brand-new cluster (never on a
# replica). Creates the application's role and database from the same
# POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB the old postgres container
# used, so DATABASE_URL and the backup scripts keep working unchanged.
#
# The role owns its database and may create databases (the restore runbook
# drops and recreates it), but unlike the old container it is NOT a superuser:
# nothing in the app or its migrations needs that. Anything that ever does
# (CREATE EXTENSION, for example) runs as the `postgres` superuser.
set -euo pipefail
psql "$1" -v ON_ERROR_STOP=1 -v app_user="$POSTGRES_USER" -v app_pass="$POSTGRES_PASSWORD" -v app_db="$POSTGRES_DB" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN CREATEDB PASSWORD %L', :'app_user', :'app_pass') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'app_db', :'app_user') \gexec
SQL
