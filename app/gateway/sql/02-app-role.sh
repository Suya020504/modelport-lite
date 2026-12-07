#!/bin/sh
# ModelPort Lite — least-privilege application role (runs once after 01-init.sql).
# Mounted as /docker-entrypoint-initdb.d/02-app-role.sh in the postgres container.
#
# The gateway connects as `modelport_app`, NOT as the superuser:
#   * departments : SELECT, UPDATE (budget columns only)
#   * api_keys    : SELECT, INSERT, UPDATE (is_active / revoked_at only — rotation)
#   * audit_logs  : SELECT, INSERT only  -> append-only, the app cannot rewrite history
# The password comes from the PG_APP_PASSWORD environment variable (never committed).
# NOTE: sourced by the postgres entrypoint (no `set -u` to avoid leaking options into it).

if [ -z "${PG_APP_PASSWORD:-}" ]; then
    echo "02-app-role.sh: PG_APP_PASSWORD is required (inject via .env, never commit it)" >&2
    exit 1
fi

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v app_pw="$PG_APP_PASSWORD" <<'EOSQL'
CREATE ROLE modelport_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO modelport_app;
GRANT SELECT ON departments, api_keys, audit_logs TO modelport_app;
GRANT UPDATE (spent_usd, reserved_usd, updated_at) ON departments TO modelport_app;
GRANT INSERT ON api_keys TO modelport_app;
GRANT UPDATE (is_active, revoked_at) ON api_keys TO modelport_app;
GRANT INSERT ON audit_logs TO modelport_app;
GRANT USAGE ON SEQUENCE api_keys_id_seq, audit_logs_id_seq TO modelport_app;
EOSQL

# Read-only monitoring role for postgres-exporter (built-in pg_monitor role only).
if [ -n "${PG_MONITOR_PASSWORD:-}" ]; then
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
         -v mon_pw="$PG_MONITOR_PASSWORD" <<'EOSQL'
CREATE ROLE modelport_monitor LOGIN PASSWORD :'mon_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT pg_monitor TO modelport_monitor;
EOSQL
fi
