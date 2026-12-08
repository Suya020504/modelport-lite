#!/usr/bin/env bash
# ModelPort Lite — Turnkey Solid Cloud 4-VM Deploy & Live Verification Suite
# Run from Git Bash / WSL AFTER connecting to DKU OpenVPN (10.8.0.0/24).
#
# Usage:
#   ./scripts/run_solidcloud_all.sh [path/to/ssh_key]
#   Example: ./scripts/run_solidcloud_all.sh ~/.ssh/modelport_ed25519
#
# What this script automates end-to-end (zero secrets written to evidence/):
#   1. OpenVPN & SSH connectivity check + sshd/ufw hardening audit on all 4 VMs
#   2. Ephemeral synthetic password generation & 4-VM deployment (deploy_to_vms.sh)
#   3. Smoke check (/healthz, /readyz, VIP .100, Prometheus targets, Grafana health)
#   4. k6 Load Test: Baseline (1 app, CACHE_ENABLED=false) vs Improved (2 apps, CACHE_ENABLED=true)
#      + FinOps sensitivity table update (scripts/analyze_finops.py)
#   5. S1 Fault Drill: 1s curl probe during edge-app-1 halt + mock-frontier 503 + Redis halt
#   6. S4 Security Drill: tests/load/s4_attack.js + auto key rotation + 0-raw-prompt DB/Redis check + Egress test
#   7. W14 Backup/Restore Drill: backup.sh -> canary insert -> restore.sh (RPO/RTO + tamper exit 2)

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/terraform"
EV_DIR="${ROOT_DIR}/evidence"
SSH_KEY="${1:-${HOME}/.ssh/modelport_ed25519}"

mkdir -p "${EV_DIR}"

SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o BatchMode=yes)
if [[ -f "${SSH_KEY}" ]]; then
  SSH_OPTS+=(-i "${SSH_KEY}")
fi

NAT_IP="$(terraform -chdir="${TF_DIR}" output -raw source_nat_ip)"
VIP_IP="$(terraform -chdir="${TF_DIR}" output -raw vip_address)"
DATA_IP="$(terraform -chdir="${TF_DIR}" output -raw data_core_ip)"
OPS_IP="$(terraform -chdir="${TF_DIR}" output -raw model_ops_ip)"

echo "================================================================="
echo " ModelPort Lite Solid Cloud Verification Runner"
echo " NAT=${NAT_IP}  VIP=${VIP_IP}  DATA=${DATA_IP}  OPS=${OPS_IP}"
echo "================================================================="

# ------------------------------------------------------------------------------
# 1. OpenVPN & SSH preflight + UFW / sshd hardening capture
# ------------------------------------------------------------------------------
echo "[1/7] Checking DKU OpenVPN reachability to ${NAT_IP}:2201 ..."
if ! ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "echo SSH_OK" >/dev/null 2>&1; then
  echo "ERROR: Cannot reach ubuntu@${NAT_IP}:2201 over SSH." >&2
  echo "       Please connect DKU OpenVPN (10.8.0.0/24) first and retry." >&2
  exit 1
fi

{
  echo "# ModelPort Lite 4-VM Hardening Verification (cloud-init · sshd · ufw)"
  echo "captured_utc=$(date -u +%FT%TZ)"
  for pair in "2201:edge-app-1" "2202:edge-app-2" "2203:data-core-1" "2204:model-ops-1"; do
    IFS=':' read -r port name <<< "${pair}"
    echo ""
    echo "=== ${name} (SSH port ${port}) ==="
    ssh "${SSH_OPTS[@]}" -p "${port}" "ubuntu@${NAT_IP}" "
      echo '--- cloud-init ---'
      cloud-init status --wait || true
      echo '--- sshd effective policy ---'
      sudo sshd -T | grep -Ei '^(passwordauthentication|permitrootlogin|pubkeyauthentication) '
      echo '--- ufw status ---'
      sudo ufw status numbered
    "
  done
} | tee "${EV_DIR}/vm_hardening_ufw_sshd.log"

# ------------------------------------------------------------------------------
# 2. Deploy all 4 VMs with fresh ephemeral synthetic credentials
# ------------------------------------------------------------------------------
echo "[2/7] Generating ephemeral synthetic credentials & deploying 4 VMs ..."
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 24)}"
export PG_APP_PASSWORD="${PG_APP_PASSWORD:-$(openssl rand -hex 24)}"
export PG_MONITOR_PASSWORD="${PG_MONITOR_PASSWORD:-$(openssl rand -hex 24)}"
export REDIS_PASSWORD="${REDIS_PASSWORD:-$(openssl rand -hex 24)}"
export ADMIN_KEY="${ADMIN_KEY:-$(openssl rand -hex 24)}"
export GRAFANA_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-$(openssl rand -hex 24)}"
export MOCK_FAULT_TOKEN="${MOCK_FAULT_TOKEN:-$(openssl rand -hex 16)}"
export KA_AUTH_PASS="${KA_AUTH_PASS:-mpvrrp51}"

bash "${ROOT_DIR}/scripts/deploy_to_vms.sh" "${SSH_KEY}"

# ------------------------------------------------------------------------------
# 3. Smoke & readiness verification
# ------------------------------------------------------------------------------
echo "[3/7] Waiting for /readyz on edge-app-1 & edge-app-2 + Prometheus/Grafana ..."
for attempt in $(seq 1 20); do
  if curl -skf "https://${NAT_IP}/readyz" >/dev/null && curl -skf "https://${NAT_IP}:8443/readyz" >/dev/null; then
    break
  fi
  sleep 3
done

{
  echo "# ModelPort Lite Live Smoke & Readiness Check"
  echo "captured_utc=$(date -u +%FT%TZ)"
  echo "edge-app-1 /healthz: $(curl -sk "https://${NAT_IP}/healthz")"
  echo "edge-app-1 /readyz:  $(curl -sk "https://${NAT_IP}/readyz")"
  echo "edge-app-2 /healthz: $(curl -sk "https://${NAT_IP}:8443/healthz")"
  echo "edge-app-2 /readyz:  $(curl -sk "https://${NAT_IP}:8443/readyz")"
  echo "grafana /api/health: $(curl -sf "http://${NAT_IP}:3000/api/health")"
  echo "--- Keepalived VIP owner check ---"
  ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "ip -4 addr show ens3 | grep '${VIP_IP}' || echo 'VIP not on edge-app-1'"
  ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "curl -sk https://${VIP_IP}/healthz && echo ''"
  echo "--- Prometheus active targets ---"
  ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "curl -sf http://127.0.0.1:9090/api/v1/targets | python3 -c 'import sys,json; d=json.load(sys.stdin)[\"data\"][\"activeTargets\"]; print(\"\\n\".join(f\"{t[\"labels\"].get(\"job\")}:{t[\"scrapeUrl\"]} -> {t[\"health\"]}\" for t in d))'"
} | tee "${EV_DIR}/live_smoke_check.log"

# ------------------------------------------------------------------------------
# 4. k6 Load Test: Baseline (1 App + Cache OFF) vs Improved (2 Apps + Cache ON)
# ------------------------------------------------------------------------------
echo "[4/7] Running k6 Baseline (1 App + CACHE_ENABLED=false) ..."
ssh "${SSH_OPTS[@]}" -p 2202 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.edge.yml stop gateway"
ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "
  cd /opt/modelport
  sed -i 's/^CACHE_ENABLED=.*/CACHE_ENABLED=false/' .env
  docker compose -f docker-compose.edge.yml up -d gateway
"
sleep 5

ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "
  cd /opt/modelport
  mkdir -p /tmp/k6-out && chmod 777 /tmp/k6-out
  docker run --rm --network host \
    -v /opt/modelport/tests/load:/scripts:ro \
    -v /tmp/k6-out:/out \
    -e BASE_URL=https://${VIP_IP} \
    -e MODE=full \
    -e REPEAT_RATIO=0.35 \
    -e SUMMARY_PATH=/out/k6_baseline.json \
    grafana/k6:0.53.0 run /scripts/k6_load.js || true
" | tee "${EV_DIR}/k6_baseline_stdout.log"

echo "[4/7] Restoring 2 Apps + CACHE_ENABLED=true and running k6 Improved ..."
ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "
  cd /opt/modelport
  sed -i 's/^CACHE_ENABLED=.*/CACHE_ENABLED=true/' .env
  docker compose -f docker-compose.edge.yml up -d gateway
"
ssh "${SSH_OPTS[@]}" -p 2202 "ubuntu@${NAT_IP}" "
  cd /opt/modelport
  sed -i 's/^CACHE_ENABLED=.*/CACHE_ENABLED=true/' .env
  docker compose -f docker-compose.edge.yml up -d gateway
"
sleep 5

ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "
  cd /opt/modelport
  docker run --rm --network host \
    -v /opt/modelport/tests/load:/scripts:ro \
    -v /tmp/k6-out:/out \
    -e BASE_URL=https://${VIP_IP} \
    -e MODE=full \
    -e REPEAT_RATIO=0.35 \
    -e SUMMARY_PATH=/out/k6_improved.json \
    grafana/k6:0.53.0 run /scripts/k6_load.js || true
" | tee "${EV_DIR}/k6_improved_stdout.log"

scp "${SSH_OPTS[@]}" -P 2204 "ubuntu@${NAT_IP}:/tmp/k6-out/k6_baseline.json" "${EV_DIR}/k6_baseline.json"
scp "${SSH_OPTS[@]}" -P 2204 "ubuntu@${NAT_IP}:/tmp/k6-out/k6_improved.json" "${EV_DIR}/k6_improved.json"

python3 "${ROOT_DIR}/scripts/analyze_finops.py" \
  --baseline "${EV_DIR}/k6_baseline.json" \
  --improved "${EV_DIR}/k6_improved.json" \
  --out "${ROOT_DIR}/docs/finops_analysis.md" || \
python "${ROOT_DIR}/scripts/analyze_finops.py" \
  --baseline "${EV_DIR}/k6_baseline.json" \
  --improved "${EV_DIR}/k6_improved.json" \
  --out "${ROOT_DIR}/docs/finops_analysis.md"

# ------------------------------------------------------------------------------
# 5. S1 Fault Injection Drill (VIP failover + frontier 503 fallback + Redis down)
# ------------------------------------------------------------------------------
echo "[5/7] Running S1 3-layer fault drill (VIP failover, frontier 503, Redis down) ..."
ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" \
  "nohup bash /opt/modelport/scripts/verify_s1_curl_probe.sh 'https://${VIP_IP}/healthz' 45 /tmp/s1_curl_probe.log >/dev/null 2>&1 &"
sleep 6

echo "  -> Halting full edge-app-1 stack (nginx + gateway + keepalived) to trigger VIP failover ..."
ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "sudo systemctl stop keepalived && cd /opt/modelport && docker compose -f docker-compose.edge.yml stop"
sleep 18

echo "  -> Restoring full edge-app-1 stack ..."
ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.edge.yml start && sudo systemctl start keepalived"
sleep 25
for attempt in $(seq 1 15); do
  if curl -skf "https://${NAT_IP}/healthz" >/dev/null; then break; fi
  sleep 2
done
scp "${SSH_OPTS[@]}" -P 2204 "ubuntu@${NAT_IP}:/tmp/s1_curl_probe.log" "${EV_DIR}/s1_curl_probe.log"

{
  echo "# ModelPort Lite S1 App Fallback & Redis Graceful Degradation Drill"
  echo "captured_utc=$(date -u +%FT%TZ)"
  echo "--- Injecting mock-frontier force_503=true ---"
  curl -sk -X POST "https://${NAT_IP}/admin/upstream-fault" \
    -H "Content-Type: application/json" -H "X-Admin-Key: ${ADMIN_KEY}" \
    -d '{"target":"frontier","force_503":true}'
  echo ""
  echo "--- Calling /v1/chat/completions during frontier 503 (expect 200 + Fallback: true + Model: sllm) ---"
  curl -sk -i -X POST "https://${NAT_IP}/v1/chat/completions" \
    -H "Content-Type: application/json" -H "X-API-Key: mp_demo_dev_0000000001" \
    -d "{\"model\":\"frontier\",\"prompt\":\"S1 fallback live probe $(date +%s)\"}" | grep -Ei '^(HTTP/|x-modelport-|{"id")'
  echo ""
  echo "--- Restoring mock-frontier force_503=false ---"
  curl -sk -X POST "https://${NAT_IP}/admin/upstream-fault" \
    -H "Content-Type: application/json" -H "X-Admin-Key: ${ADMIN_KEY}" \
    -d '{"target":"frontier","force_503":false}'
  echo ""
  echo "--- Stopping Redis on data-core-1 (expect 200 + Cache: BYPASS) ---"
  ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.data.yml stop redis"
  sleep 2
  curl -sk -i -X POST "https://${NAT_IP}/v1/chat/completions" \
    -H "Content-Type: application/json" -H "X-API-Key: mp_demo_dev_0000000001" \
    -d "{\"model\":\"frontier\",\"prompt\":\"S1 redis bypass probe $(date +%s)\"}" | grep -Ei '^(HTTP/|x-modelport-)'
  echo "--- Restarting Redis on data-core-1 ---"
  ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.data.yml start redis"
} | tee "${EV_DIR}/s1_app_redis_drill.log"

# ------------------------------------------------------------------------------
# 6. S4 Security Drill (s4_attack.js + auto-rotation + 0 raw prompts + Egress)
# ------------------------------------------------------------------------------
echo "[6/7] Running S4 Security Incident Drill (k6 s4_attack.js + DB/Redis 0-prompt proof + Egress) ..."
ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "
  docker run --rm --network host \
    -v /opt/modelport/tests/load:/scripts:ro \
    -e BASE_URL=https://${VIP_IP} \
    -e ADMIN_KEY='${ADMIN_KEY}' \
    -e ROTATE_AT=20 \
    -e DURATION=45 \
    grafana/k6:0.53.0 run /scripts/s4_attack.js || true
" | tee "${EV_DIR}/s4_attack_output.log"

{
  echo "# ModelPort Lite S4 Zero-Raw-Prompt & Egress Enforcement Proof"
  echo "captured_utc=$(date -u +%FT%TZ)"
  echo "--- PostgreSQL audit_logs schema (no prompt column) & PII summary ---"
  ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "
    docker exec modelport-data-postgres-1 psql -U modelport -d modelport -c '\\d audit_logs'
    docker exec modelport-data-postgres-1 psql -U modelport -d modelport -c \"SELECT dept_id, status_code, pii_type, count(*) FROM audit_logs GROUP BY 1,2,3 ORDER BY 1,2;\"
  "
  echo "--- Redis key pattern check (SHA-256 hashed keys only, 0 PII strings) ---"
  ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "
    docker exec modelport-data-redis-1 sh -c 'redis-cli --no-auth-warning --scan --pattern \"mp:*\" | head -n 10'
    docker exec modelport-data-redis-1 sh -c 'redis-cli --no-auth-warning --scan | xargs -r -n1 redis-cli --no-auth-warning GET | grep -cE \"900101-1234567|4111-1111|010-1234-5678|leak.test\" || true'
  "
  echo "--- Egress Firewall enforcement (allowed 443 vs blocked non-whitelist port 25/8443) ---"
  ssh "${SSH_OPTS[@]}" -p 2201 "ubuntu@${NAT_IP}" "
    curl -sI --connect-timeout 4 https://github.com | head -n 1 || echo 'HTTPS_443_CHECK'
    if timeout 4 bash -c '</dev/tcp/1.1.1.1/25' 2>/dev/null; then echo 'UNEXPECTED_PORT_25_OPEN'; else echo 'BLOCKED_OK: TCP 25 egress dropped by CloudStack egress firewall'; fi
  "
} | tee "${EV_DIR}/s4_db_zero_raw_prompt.log"

# ------------------------------------------------------------------------------
# 7. W14 Backup & Restore RPO/RTO Drill + Tamper Integrity Failure Test
# ------------------------------------------------------------------------------
echo "[7/7] Running W14 PostgreSQL Backup / Restore (RPO/RTO + Tamper exit 2) ..."
ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "
  set -euo pipefail
  sudo mkdir -p /var/backups/modelport && sudo chown ubuntu:ubuntu /var/backups/modelport
  PG_CONTAINER=modelport-data-postgres-1 bash /opt/modelport/scripts/backup.sh /var/backups/modelport
  LATEST=\$(ls -1t /var/backups/modelport/modelport-*.sql.gz | head -1)
  sleep 2
  # Insert canary row AFTER backup snapshot to demonstrate exact RPO
  docker exec modelport-data-postgres-1 psql -U modelport -d modelport -c \"INSERT INTO audit_logs (dept_id, request_id, event_type, model_requested, model_used, status_code, cache_hit, fallback, mock_cost_usd) VALUES ('dev','canary-after-backup','completion','frontier','frontier',200,false,false,0);\" >/dev/null
  T0=\$(date -u +%FT%TZ)
  PG_CONTAINER=modelport-data-postgres-1 bash /opt/modelport/scripts/restore.sh --target-db modelport_restore --replace --t0 \"\${T0}\" --report /tmp/s1_backup_restore.log \"\${LATEST}\"

  echo '' >> /tmp/s1_backup_restore.log
  echo '--- Negative Test: Tampered backup archive must exit 2 ---' >> /tmp/s1_backup_restore.log
  TAMPER_DIR=\$(mktemp -d)
  cp \"\${LATEST}\" \"\${LATEST%.sql.gz}.sha256\" \"\${LATEST%.sql.gz}.meta\" \"\${TAMPER_DIR}/\"
  BASE=\$(basename \"\${LATEST}\")
  printf 'TAMPER' >> \"\${TAMPER_DIR}/\${BASE}\"
  set +e
  PG_CONTAINER=modelport-data-postgres-1 bash /opt/modelport/scripts/restore.sh --target-db modelport_restore --replace \"\${TAMPER_DIR}/\${BASE}\" >> /tmp/s1_backup_restore.log 2>&1
  RC=\$?
  set -e
  echo \"tamper_exit_code=\${RC} (expected 2)\" >> /tmp/s1_backup_restore.log
  rm -rf \"\${TAMPER_DIR}\"
"
scp "${SSH_OPTS[@]}" -P 2203 "ubuntu@${NAT_IP}:/tmp/s1_backup_restore.log" "${EV_DIR}/s1_backup_restore.log"

echo ""
echo "================================================================="
echo " ALL 7 SOLID CLOUD LIVE VERIFICATION STAGES COMPLETE!"
echo " Evidence saved under: ${EV_DIR}"
echo " Next: Capture masked Grafana screenshots -> update REPORT.md"
echo "       -> run 'python scripts/build_report_pdf.py'"
echo "================================================================="
