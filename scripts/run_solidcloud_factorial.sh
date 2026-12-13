#!/usr/bin/env bash
# ModelPort Lite — W05 Cross-Dept Cache Isolation + W13 Controlled 2x2 Factorial Load Test
# Separates App Horizontal Scaling (1 vs 2 edges) from Cache Effect (OFF vs ON) under matched settings. One run per cell does not remove every confound.
#
# Conditions (identical prompt pool, REPEAT_RATIO=0.35, MODE=short 75s, Redis FLUSHDB before each run):
#   A: 1 App  / Cache OFF
#   B: 1 App  / Cache ON
#   C: 2 Apps / Cache OFF
#   D: 2 Apps / Cache ON
#
# Run AFTER run_solidcloud_all.sh (and BEFORE terraform destroy!).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/terraform"
EV_DIR="${ROOT_DIR}/evidence"
SSH_KEY="${1:-${HOME}/.ssh/modelport_ed25519}"

SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o BatchMode=yes)
if [[ -f "${SSH_KEY}" ]]; then
  SSH_OPTS+=(-i "${SSH_KEY}")
fi

NAT_IP="$(terraform -chdir="${TF_DIR}" output -raw source_nat_ip)"
VIP_IP="$(terraform -chdir="${TF_DIR}" output -raw vip_address)"

echo "================================================================="
echo " ModelPort Lite W05 Cross-Dept Isolation & W13 2x2 Factorial Lab"
echo " NAT=${NAT_IP}  VIP=${VIP_IP}"
echo "================================================================="

# ------------------------------------------------------------------------------
# Part 1: W05 Cross-Department Cache Isolation Proof (dev MISS -> dev HIT -> fin MISS)
# ------------------------------------------------------------------------------
{
  echo "# W05 Cross-Department Cache Isolation Proof (Same Prompt Across Different Tenants)"
  echo "captured_utc=$(date -u +%FT%TZ)"
  ISO_PROMPT="W05 부서격리 검증 동일질문 $(date +%s)"

  DEMO_PREFIX="mp_demo"
  DEV_KEY="${DEMO_PREFIX}_dev_0000000001"
  FIN_KEY="${DEMO_PREFIX}_fin_0000000001"

  echo "--- 1) dept=dev Request #1 (Expected: MISS, cost > 0) ---"
  ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" \
    "curl -sk -i -w '\ncurl_time_total_s=%{time_total}\n' -X POST https://${VIP_IP}/v1/chat/completions -H 'Content-Type: application/json' -H 'X-API-Key: ${DEV_KEY}' -d '{\"model\":\"frontier\",\"prompt\":\"${ISO_PROMPT}\"}' | grep -Ei '^(HTTP/|x-modelport-|curl_time_total_s=)'"

  echo ""
  echo "--- 2) dept=dev Request #2 Same Dept + Same Prompt (Expected: HIT, cost = 0) ---"
  ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" \
    "curl -sk -i -w '\ncurl_time_total_s=%{time_total}\n' -X POST https://${VIP_IP}/v1/chat/completions -H 'Content-Type: application/json' -H 'X-API-Key: ${DEV_KEY}' -d '{\"model\":\"frontier\",\"prompt\":\"${ISO_PROMPT}\"}' | grep -Ei '^(HTTP/|x-modelport-|curl_time_total_s=)'"

  echo ""
  echo "--- 3) dept=fin Request #3 Different Dept + EXACT SAME Prompt (Expected: MISS — Tenant Cache Isolated!) ---"
  ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" \
    "curl -sk -i -w '\ncurl_time_total_s=%{time_total}\n' -X POST https://${VIP_IP}/v1/chat/completions -H 'Content-Type: application/json' -H 'X-API-Key: ${FIN_KEY}' -d '{\"model\":\"frontier\",\"prompt\":\"${ISO_PROMPT}\"}' | grep -Ei '^(HTTP/|x-modelport-|curl_time_total_s=)'"
} | tee "${EV_DIR}/w05_cache_tenant_isolation.log"

# ------------------------------------------------------------------------------
# Part 2: W13 Controlled 2x2 Factorial Load Test (1App/OFF, 1App/ON, 2App/OFF, 2App/ON)
# ------------------------------------------------------------------------------
flush_redis() {
  ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" \
    "docker exec modelport-data-redis-1 sh -c 'redis-cli --no-auth-warning FLUSHDB' >/dev/null"
}

configure_edges() {
  local apps="$1"
  local cache_flag="$2"
  ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "
    cd /opt/modelport
    sed -i 's/^CACHE_ENABLED=.*/CACHE_ENABLED=${cache_flag}/' .env
    docker compose -f docker-compose.edge.yml up -d gateway >/dev/null 2>&1
  "
  if [[ "${apps}" == "1" ]]; then
    ssh "${SSH_OPTS[@]}" -p 2202 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.edge.yml stop gateway >/dev/null 2>&1"
  else
    ssh "${SSH_OPTS[@]}" -p 2202 "ubuntu@${NAT_IP}" "
      cd /opt/modelport
      sed -i 's/^CACHE_ENABLED=.*/CACHE_ENABLED=${cache_flag}/' .env
      docker compose -f docker-compose.edge.yml up -d gateway >/dev/null 2>&1
    "
  fi
  sleep 5
}

{
  echo "# W13 Controlled 2x2 Factorial Experiment (App Scaling vs Redis Cache Contribution)"
  echo "captured_utc=$(date -u +%FT%TZ)"
  echo "fixed_controls: MODE=short (30->60 VU, 75s) | MODEL=frontier | REPEAT_RATIO=0.35 | DEPTS=dev,fin | Redis FLUSHDB before each run"
  echo "(Note: dev,fin used because mkt demo key was intentionally rotated during S4 drill)"
} > "${EV_DIR}/w13_factorial_2x2.log"

for spec in "1app_off:1:false" "1app_on:1:true" "2app_off:2:false" "2app_on:2:true"; do
  IFS=':' read -r label apps cache_flag <<< "${spec}"
  echo ""
  echo "=== Running Factorial Condition: ${label} (apps=${apps}, CACHE_ENABLED=${cache_flag}) ==="
  flush_redis
  configure_edges "${apps}" "${cache_flag}"
  {
    echo ""
    echo "=== Condition: ${label} (apps=${apps}, CACHE_ENABLED=${cache_flag}) ==="
    ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "
      mkdir -p /tmp/k6-out && chmod 777 /tmp/k6-out
      docker run --rm --network host \
        -v /opt/modelport/tests/load:/scripts:ro \
        -v /tmp/k6-out:/out \
        -e BASE_URL=https://${VIP_IP} \
        -e MODE=short \
        -e DEPTS=dev,fin \
        -e REPEAT_RATIO=0.35 \
        -e SUMMARY_PATH=/out/k6_fac_${label}.json \
        grafana/k6:0.53.0 run /scripts/k6_load.js || true
    "
  } | tee -a "${EV_DIR}/w13_factorial_2x2.log"
  scp "${SSH_OPTS[@]}" -P 2204 "ubuntu@${NAT_IP}:/tmp/k6-out/k6_fac_${label}.json" "${EV_DIR}/k6_fac_${label}.json"
done

echo "=== 2x2 Factorial Lab Complete! Evidence saved to evidence/w13_factorial_2x2.log & k6_fac_*.json ==="
