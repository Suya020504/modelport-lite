#!/usr/bin/env bash
# ModelPort Lite — verified restore + RPO/RTO report (W14 B4~B6)
#
# usage: scripts/restore.sh [options] BACKUP.sql.gz
#   --target-db NAME   database to restore into          (default: modelport_restore)
#   --replace          allow DROP + re-CREATE of an existing target (e.g. --target-db modelport
#                      on a rebuilt data-core; stop the gateways first)
#   --t0 ISO8601       incident time T0 (else $T0, else file T0 next to the backup, else now)
#   --report FILE      also write the report to FILE
#
# Connection: same as backup.sh (PGHOST/PGPORT/PGUSER[/PGPASSWORD] or PG_CONTAINER=<name>).
#
# W14 drill:
#   date -u +%FT%TZ | tee ~/dr-backup/T0           # incident (data-core lost)
#   terraform ... destroy/apply data-core; docker compose -f docker-compose.data.yml up -d
#   scripts/restore.sh --target-db modelport --replace ~/dr-backup/modelport-<UTC>.sql.gz
#   -> checksum OK, row counts + content hashes match, prints T0, T1, RPO, RTO
#
# Exit codes: 0 ok · 2 checksum/meta problem · 3 restored data does not match the backup
set -euo pipefail

TARGET_DB="modelport_restore"
REPLACE=0
T0_ARG="${T0:-}"
REPORT=""
PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-modelport}"
PG_CONTAINER="${PG_CONTAINER:-}"
export PGHOST PGPORT PGUSER

usage() { sed -n '2,20p' "$0"; exit "${1:-0}"; }
die() { printf '[restore] ERROR: %s\n' "$1" >&2; exit "${2:-1}"; }
log() { printf '[restore %s] %s\n' "$(date -u +%FT%TZ)" "$*"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target-db) TARGET_DB="$2"; shift 2 ;;
    --replace) REPLACE=1; shift ;;
    --t0) T0_ARG="$2"; shift 2 ;;
    --report) REPORT="$2"; shift 2 ;;
    -h|--help) usage 0 ;;
    -*) die "unknown option $1" ;;
    *) BACKUP="$1"; shift ;;
  esac
done
[[ -n "${BACKUP:-}" ]] || usage 1
[[ "$TARGET_DB" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "invalid --target-db name"

pg() {  # pg <tool> <db> [args...]
  local tool="$1" db="$2"; shift 2
  if [[ -n "$PG_CONTAINER" ]]; then
    docker exec -i ${PGPASSWORD:+-e PGPASSWORD} "$PG_CONTAINER" "$tool" -U "$PGUSER" -d "$db" "$@"
  else
    "$tool" -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$db" "$@"
  fi
}
epoch() { date -u -d "$1" +%s; }
human() { local s=$1 sign=""; (( s < 0 )) && { sign="-"; s=$(( -s )); }
          printf '%s%dh %02dm %02ds' "$sign" $(( s / 3600 )) $(( s % 3600 / 60 )) $(( s % 60 )); }

BACKUP="$(cd "$(dirname "$BACKUP")" && pwd)/$(basename "$BACKUP")"
DIR="$(dirname "$BACKUP")"
BASE="$(basename "$BACKUP" .sql.gz)"
META="$DIR/$BASE.meta"
SUMS="$DIR/$BASE.sha256"
[[ -f "$BACKUP" && -f "$META" && -f "$SUMS" ]] || die "need $BASE.sql.gz + .sha256 + .meta in $DIR" 2

# ---- T0 (incident time) --------------------------------------------------------------
if [[ -z "$T0_ARG" && -f "$DIR/T0" ]]; then T0_ARG="$(tr -d '[:space:]' < "$DIR/T0")"; fi
if [[ -z "$T0_ARG" ]]; then
  T0_ARG="$(date -u +%FT%TZ)"
  log "WARN no T0 given (--t0 / \$T0 / $DIR/T0): using now -> RTO covers the restore only"
fi
T0_EPOCH="$(epoch "$T0_ARG")" || die "cannot parse T0=$T0_ARG" 2

# ---- 1. integrity: checksum BEFORE touching any database -----------------------------
log "verifying checksum $BASE.sha256"
( cd "$DIR" && sha256sum -c --quiet "$BASE.sha256" ) || die "CHECKSUM MISMATCH — backup is corrupt or tampered; aborting" 2
gzip -t "$BACKUP" || die "gzip stream is corrupt" 2

meta() { sed -n "s/^$1=//p" "$META" | head -1; }
BACKUP_UTC="$(meta backup_utc)"
ROW_COUNTS="$(meta row_counts)"
[[ -n "$BACKUP_UTC" && -n "$ROW_COUNTS" ]] || die "meta file incomplete (backup_utc/row_counts)" 2
BACKUP_EPOCH="$(epoch "$BACKUP_UTC")"

# ---- 2. target database ----------------------------------------------------------------
EXISTS="$(pg psql postgres -At -c "SELECT 1 FROM pg_database WHERE datname = '${TARGET_DB}'")"
if [[ "$EXISTS" == "1" ]]; then
  (( REPLACE )) || die "database ${TARGET_DB} exists; pass --replace to drop and recreate it"
  log "dropping existing database ${TARGET_DB} (--replace)"
  pg psql postgres -v ON_ERROR_STOP=1 -q -c "DROP DATABASE \"${TARGET_DB}\" WITH (FORCE)"
fi
pg psql postgres -v ON_ERROR_STOP=1 -q -c "CREATE DATABASE \"${TARGET_DB}\""

# ---- 3. restore --------------------------------------------------------------------------
log "restoring $BASE.sql.gz -> ${TARGET_DB}"
gunzip -c "$BACKUP" | pg psql "$TARGET_DB" -v ON_ERROR_STOP=1 -q -X >/dev/null

# ---- 4. verify row counts + content hashes against the meta file -----------------------
FAIL=0
REPORT_ROWS=""
IFS=',' read -r -a PAIRS <<< "$ROW_COUNTS"
for pair in "${PAIRS[@]}"; do
  t="${pair%%:*}"; expected="${pair##*:}"
  [[ "$t" =~ ^[a-z_][a-z0-9_]*$ ]] || die "bad table name in meta: $t" 2
  actual="$(pg psql "$TARGET_DB" -At -c "SELECT count(*) FROM public.${t}")"
  exp_hash="$(meta "table_sha256.${t}")"
  act_hash="$(pg psql "$TARGET_DB" -At -X -c "COPY public.${t} TO STDOUT" | LC_ALL=C sort | sha256sum | awk '{print $1}')"
  status="OK"
  [[ "$actual" == "$expected" ]] || status="ROWS_MISMATCH"
  [[ -z "$exp_hash" || "$act_hash" == "$exp_hash" ]] || { status="${status/OK/}"; status="${status:+$status,}HASH_MISMATCH"; }
  [[ "$status" == "OK" ]] || FAIL=1
  REPORT_ROWS+="$(printf '  %-12s expected=%-8s restored=%-8s hash=%s  %s' "$t" "$expected" "$actual" "${act_hash:0:12}" "$status")"$'\n'
done

T1="$(date -u +%FT%TZ)"
T1_EPOCH="$(epoch "$T1")"
RPO=$(( T0_EPOCH - BACKUP_EPOCH ))
RTO=$(( T1_EPOCH - T0_EPOCH ))

OUT="$(cat <<EOF
==================== ModelPort Lite restore report ====================
backup        : $BASE.sql.gz  (sha256 verified)
target db     : ${TARGET_DB}
backup_utc    : ${BACKUP_UTC}
T0 (incident) : ${T0_ARG}
T1 (restored) : ${T1}
RPO = T0 - backup_utc : ${RPO}s  ($(human "$RPO"))   <- writes after backup_utc are lost
RTO = T1 - T0         : ${RTO}s  ($(human "$RTO"))
row counts / content hashes (backup vs restored):
${REPORT_ROWS}result        : $([[ $FAIL -eq 0 ]] && echo "PASS — restored data matches the backup" || echo "FAIL — mismatch detected")
=======================================================================
EOF
)"
printf '%s\n' "$OUT"
[[ -n "$REPORT" ]] && printf '%s\n' "$OUT" > "$REPORT"
(( RPO >= 0 )) || log "WARN T0 is earlier than backup_utc — check the T0 value"
[[ $FAIL -eq 0 ]] || exit 3
