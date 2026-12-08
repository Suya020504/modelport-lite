#!/usr/bin/env bash
# ModelPort Lite — PostgreSQL backup (W14 B3): pg_dump -> .sql.gz + .sha256 + .meta
#
# usage: scripts/backup.sh [BACKUP_DIR]
#
# Connection (pick one):
#   * host tools : PGHOST / PGPORT / PGUSER / PGDATABASE (+ PGPASSWORD or ~/.pgpass)
#   * container  : PG_CONTAINER=modelport-data-postgres-1  (uses `docker exec`, unix socket)
# Options (env):
#   BACKUP_DIR    output directory                (default: /var/backups/modelport or arg 1)
#   RETAIN_DAYS   delete local backups older than N days (default: 7, 0 = keep all)
#   OFFSITE_DEST  optional scp target for the 3-2-1 off-cloud copy, e.g. user@pc:~/dr-backup/
#
# Cron on data-core (installed by deploy_to_vms.sh to /etc/cron.d/modelport-backup):
#   */15 * * * * root PG_CONTAINER=modelport-data-postgres-1 /opt/modelport/scripts/backup.sh >>/var/log/modelport-backup.log 2>&1
#
# Output (W14 format):
#   modelport-<UTC>.sql.gz   plain SQL dump (gzip -9)
#   modelport-<UTC>.sha256   `sha256sum -c` compatible
#   modelport-<UTC>.meta     backup_utc, row_counts, per-table content hashes, sizes
set -euo pipefail

BACKUP_DIR="${1:-${BACKUP_DIR:-/var/backups/modelport}}"
RETAIN_DAYS="${RETAIN_DAYS:-7}"
PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-modelport}"
PGDATABASE="${PGDATABASE:-modelport}"
PG_CONTAINER="${PG_CONTAINER:-}"
export PGHOST PGPORT PGUSER PGDATABASE

log() { printf '[backup %s] %s\n' "$(date -u +%FT%TZ)" "$*"; }
die() { printf '[backup] ERROR: %s\n' "$*" >&2; exit 1; }

pg() {  # pg <tool> [args...]  -> runs psql/pg_dump on the host or inside the container
  local tool="$1"; shift
  if [[ -n "$PG_CONTAINER" ]]; then
    docker exec -i ${PGPASSWORD:+-e PGPASSWORD} "$PG_CONTAINER" "$tool" -U "$PGUSER" -d "$PGDATABASE" "$@"
  else
    "$tool" -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" "$@"
  fi
}

pg_version() {  # --version must be the FIRST argument for PostgreSQL client tools
  if [[ -n "$PG_CONTAINER" ]]; then docker exec "$PG_CONTAINER" pg_dump --version 2>/dev/null | head -1 || true
  else pg_dump --version 2>/dev/null | head -1 || true; fi
}

for bin in gzip sha256sum awk sort; do command -v "$bin" >/dev/null || die "missing $bin"; done
if [[ -z "$PG_CONTAINER" ]]; then
  command -v pg_dump >/dev/null || die "pg_dump not found (install postgresql-client-16 or set PG_CONTAINER)"
fi

umask 077
mkdir -p "$BACKUP_DIR"
cd "$BACKUP_DIR"

# single-run lock (cron overlap protection)
if command -v flock >/dev/null; then
  exec 9>"$BACKUP_DIR/.backup.lock"
  flock -n 9 || die "another backup is running"
fi

pg psql -At -c 'SELECT 1' >/dev/null || die "cannot connect to PostgreSQL ${PG_CONTAINER:-$PGHOST:$PGPORT}/$PGDATABASE"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="modelport-${TS}"
WORK="$(mktemp -d "$BACKUP_DIR/.work.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# backup_utc = start of the dump: pg_dump takes one consistent snapshot when it starts,
# so every committed row before this instant is inside the dump (RPO reference point).
BACKUP_UTC="$(date -u +%FT%TZ)"
log "pg_dump ${PGDATABASE} -> ${NAME}.sql.gz (snapshot ~ ${BACKUP_UTC})"
pg pg_dump --no-owner --format=plain --encoding=UTF8 | gzip -9 > "$WORK/${NAME}.sql.gz"
FINISHED_UTC="$(date -u +%FT%TZ)"
gzip -t "$WORK/${NAME}.sql.gz" || die "gzip integrity check failed"

# Row counts + content hashes are derived FROM THE DUMP itself (same snapshot, exact).
# Content hash = sha256 of the table's COPY lines sorted bytewise; restore.sh recomputes it
# from the restored database with `COPY ... TO STDOUT` and must get the identical value.
mkdir -p "$WORK/tables"
gunzip -c "$WORK/${NAME}.sql.gz" | awk -v dir="$WORK/tables" '
  /^COPY [^ ]+ .* FROM stdin;$/ { t = $2; sub(/^public\./, "", t); gsub(/"/, "", t); f = dir "/" t; printf "" > f; incopy = 1; next }
  incopy && $0 == "\\." { close(f); incopy = 0; next }
  incopy { print > f }
'
ROW_COUNTS=""
HASH_LINES=""
for f in "$WORK"/tables/*; do
  [[ -e "$f" ]] || continue
  t="$(basename "$f")"
  n="$(wc -l < "$f" | tr -d ' ')"
  h="$(LC_ALL=C sort "$f" | sha256sum | awk '{print $1}')"
  ROW_COUNTS="${ROW_COUNTS:+$ROW_COUNTS,}${t}:${n}"
  HASH_LINES+="table_sha256.${t}=${h}"$'\n'
done
[[ -n "$ROW_COUNTS" ]] || die "dump contains no table data — refusing to publish an empty backup"

mv "$WORK/${NAME}.sql.gz" "./${NAME}.sql.gz"
sha256sum "${NAME}.sql.gz" > "${NAME}.sha256"
SIZE="$(wc -c < "${NAME}.sql.gz" | tr -d ' ')"
PGDUMP_VER="$(pg_version)"

{
  echo "backup_utc=${BACKUP_UTC}"
  echo "backup_finished_utc=${FINISHED_UTC}"
  echo "database=${PGDATABASE}"
  echo "source=${PG_CONTAINER:+container:$PG_CONTAINER}${PG_CONTAINER:-$PGHOST:$PGPORT}"
  echo "file=${NAME}.sql.gz"
  echo "size_bytes=${SIZE}"
  echo "sha256=$(awk '{print $1}' "${NAME}.sha256")"
  echo "pg_dump_version=${PGDUMP_VER}"
  echo "row_counts=${ROW_COUNTS}"
  printf '%s' "$HASH_LINES"
} > "${NAME}.meta"
chmod 600 "${NAME}.sql.gz" "${NAME}.sha256" "${NAME}.meta"

sha256sum -c --quiet "${NAME}.sha256" || die "checksum verification failed right after writing"
log "ok  ${BACKUP_DIR}/${NAME}.{sql.gz,sha256,meta}  size=${SIZE}B  rows=${ROW_COUNTS}"

# 3-2-1: optional off-cloud copy (otherwise pull from your PC: scp data-core:${BACKUP_DIR}/${NAME}.* ~/dr-backup/)
if [[ -n "${OFFSITE_DEST:-}" ]]; then
  scp -q "${NAME}.sql.gz" "${NAME}.sha256" "${NAME}.meta" "$OFFSITE_DEST" \
    && log "copied off-site -> ${OFFSITE_DEST}" || log "WARN off-site copy failed (local backup kept)"
fi

# retention
if [[ "$RETAIN_DAYS" =~ ^[0-9]+$ ]] && (( RETAIN_DAYS > 0 )); then
  find "$BACKUP_DIR" -maxdepth 1 -type f -name 'modelport-*.sql.gz' -mtime +"$RETAIN_DAYS" -print0 |
    while IFS= read -r -d '' old; do
      base="${old%.sql.gz}"
      rm -f -- "$old" "${base}.sha256" "${base}.meta"
      log "retention: removed $(basename "$base")"
    done
fi
