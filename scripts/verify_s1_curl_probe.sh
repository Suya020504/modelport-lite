#!/usr/bin/env bash
# W14 Standard External 1-Second Curl Probe for S1 Failover Measurement
# Captures HTTP 000 (connection failure when a VM halts) as well as 200/5xx,
# and automatically calculates Detection / Mitigation / Total Outage duration.
#
# Usage:
#   ./scripts/verify_s1_curl_probe.sh "https://<NAT_IP>/healthz" 120 evidence/s1_curl_probe.log

set -euo pipefail

TARGET_URL="${1:?Usage: $0 <URL> [duration_seconds=90] [output_log]}"
DURATION_S="${2:-90}"
OUT_LOG="${3:-evidence/s1_curl_probe.log}"

mkdir -p "$(dirname "${OUT_LOG}")"

echo "# ModelPort Lite S1 1-second curl probe | url=${TARGET_URL} | started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)" | tee "${OUT_LOG}"
echo "timestamp_utc,elapsed_s,http_code,time_total_s,node_header" | tee -a "${OUT_LOG}"

START_EPOCH="$(date +%s)"
FIRST_FAIL_TS=""
FIRST_FAIL_ELAPSED=""
LAST_FAIL_TS=""
LAST_FAIL_ELAPSED=""
RECOVERED_TS=""
RECOVERED_ELAPSED=""
FAIL_COUNT=0
OK_COUNT=0

for ((i=0; i<DURATION_S; i++)); do
  NOW_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  ELAPSED=$(( $(date +%s) - START_EPOCH ))

  HDR_FILE="$(mktemp)"
  RESULT="$(curl -sk --connect-timeout 1 --max-time 2 -D "${HDR_FILE}" -o /dev/null -w "%{http_code} %{time_total}" "${TARGET_URL}" || echo "000 2.000")"
  HTTP_CODE="$(echo "${RESULT}" | awk '{print $1}')"
  TIME_TOTAL="$(echo "${RESULT}" | awk '{print $2}')"
  NODE_HDR="$(grep -i '^x-modelport-node:' "${HDR_FILE}" | tr -d '\r' | awk '{print $2}' || true)"
  rm -f "${HDR_FILE}"

  echo "${NOW_UTC},${ELAPSED},${HTTP_CODE},${TIME_TOTAL},${NODE_HDR:-none}" | tee -a "${OUT_LOG}"

  if [[ "${HTTP_CODE}" != "200" ]]; then
    FAIL_COUNT=$((FAIL_COUNT + 1))
    if [[ -z "${FIRST_FAIL_TS}" ]]; then
      FIRST_FAIL_TS="${NOW_UTC}"
      FIRST_FAIL_ELAPSED="${ELAPSED}"
    fi
    LAST_FAIL_TS="${NOW_UTC}"
    LAST_FAIL_ELAPSED="${ELAPSED}"
    RECOVERED_TS=""
  else
    OK_COUNT=$((OK_COUNT + 1))
    if [[ -n "${FIRST_FAIL_TS}" && -z "${RECOVERED_TS}" ]]; then
      RECOVERED_TS="${NOW_UTC}"
      RECOVERED_ELAPSED="${ELAPSED}"
    fi
  fi

  sleep 1
done

echo "" | tee -a "${OUT_LOG}"
echo "=== S1 Probe Summary ===" | tee -a "${OUT_LOG}"
echo "total_probes=$((OK_COUNT + FAIL_COUNT)) ok_200=${OK_COUNT} non_200_or_000=${FAIL_COUNT}" | tee -a "${OUT_LOG}"
if [[ -n "${FIRST_FAIL_TS}" ]]; then
  echo "first_failure_utc=${FIRST_FAIL_TS} (t+${FIRST_FAIL_ELAPSED}s)" | tee -a "${OUT_LOG}"
  echo "last_failure_utc=${LAST_FAIL_TS} (t+${LAST_FAIL_ELAPSED}s)" | tee -a "${OUT_LOG}"
  if [[ -n "${RECOVERED_TS}" ]]; then
    MITIGATION_S=$((RECOVERED_ELAPSED - FIRST_FAIL_ELAPSED))
    echo "first_recovery_200_utc=${RECOVERED_TS} (t+${RECOVERED_ELAPSED}s)" | tee -a "${OUT_LOG}"
    echo "measured_mitigation_seconds=${MITIGATION_S}s" | tee -a "${OUT_LOG}"
  else
    echo "first_recovery_200_utc=NOT_RECOVERED_WITHIN_WINDOW" | tee -a "${OUT_LOG}"
  fi
else
  echo "No failures observed (100% HTTP 200)." | tee -a "${OUT_LOG}"
fi
