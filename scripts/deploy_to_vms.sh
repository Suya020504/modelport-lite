#!/usr/bin/env bash
# ModelPort Lite — 4-VM Solid Cloud Deployment Helper (Git Bash / WSL after `terraform apply`)
# Aligns 100% with config/env.example, config/keepalived/keepalived.conf.tmpl, and config/nginx/gen-selfsigned.sh.
#
# Usage:
#   export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
#   export PG_APP_PASSWORD="$(openssl rand -hex 24)"
#   export PG_MONITOR_PASSWORD="$(openssl rand -hex 24)"
#   export REDIS_PASSWORD="$(openssl rand -hex 24)"
#   export ADMIN_KEY="$(openssl rand -hex 24)"
#   export GRAFANA_ADMIN_PASSWORD="$(openssl rand -hex 24)"
#   export KA_AUTH_PASS="mpvrrp51"   # <= 8 chars
#   ./scripts/deploy_to_vms.sh [path/to/ssh_key]

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/terraform"
SSH_KEY="${1:-}"
SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)
if [[ -n "${SSH_KEY}" ]]; then
  SSH_OPTS+=(-i "${SSH_KEY}")
fi

for var in POSTGRES_PASSWORD PG_APP_PASSWORD PG_MONITOR_PASSWORD REDIS_PASSWORD ADMIN_KEY GRAFANA_ADMIN_PASSWORD KA_AUTH_PASS; do
  if [[ -z "${!var:-}" ]]; then
    echo "ERROR: Required env var ${var} is unset. Generate synthetic values with 'openssl rand -hex 24'." >&2
    exit 1
  fi
done

NAT_IP="$(terraform -chdir="${TF_DIR}" output -raw source_nat_ip)"
VIP_IP="$(terraform -chdir="${TF_DIR}" output -raw vip_address)"
DATA_IP="$(terraform -chdir="${TF_DIR}" output -raw data_core_ip)"
OPS_IP="$(terraform -chdir="${TF_DIR}" output -raw model_ops_ip)"
EDGE1_IP="192.168.10.10"
EDGE2_IP="192.168.10.11"

echo "=== Solid Cloud NAT IP: ${NAT_IP} | VIP=${VIP_IP} | EDGE=${EDGE1_IP},${EDGE2_IP} | DATA=${DATA_IP} | OPS=${OPS_IP} ==="

# Package clean deployment archive (strictly excluding .terraform, tfstate, tfvars, .env, .git)
TAR_FILE="$(mktemp /tmp/modelport-deploy-XXXXXX.tar.gz)"
trap 'rm -f "${TAR_FILE}"' EXIT
tar -czf "${TAR_FILE}" -C "${ROOT_DIR}" \
  app config docker-compose.edge.yml docker-compose.data.yml docker-compose.ops.yml scripts tests/load

sync_and_env() {
  local port="$1"
  local node_name="$2"

  echo "--- Syncing ${node_name} (port ${port}) ---"
  ssh "${SSH_OPTS[@]}" -p "${port}" "ubuntu@${NAT_IP}" "cloud-init status --wait >/dev/null || true; mkdir -p /opt/modelport"
  scp "${SSH_OPTS[@]}" -P "${port}" "${TAR_FILE}" "ubuntu@${NAT_IP}:/tmp/modelport.tar.gz"
  ssh "${SSH_OPTS[@]}" -p "${port}" "ubuntu@${NAT_IP}" "tar -xzf /tmp/modelport.tar.gz -C /opt/modelport && rm -f /tmp/modelport.tar.gz && find /opt/modelport -type f \( -name '*.sh' -o -name '*.sql' -o -name '*.conf' -o -name '*.tmpl' -o -name '*.yml' \) -exec sed -i 's/\r$//' {} + && find /opt/modelport -type f -name '*.sh' -exec chmod +x {} +"

  ssh "${SSH_OPTS[@]}" -p "${port}" "ubuntu@${NAT_IP}" "umask 077 && cat > /opt/modelport/.env && chmod 600 /opt/modelport/.env" <<EOF
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
PG_APP_PASSWORD=${PG_APP_PASSWORD}
PG_MONITOR_PASSWORD=${PG_MONITOR_PASSWORD}
REDIS_PASSWORD=${REDIS_PASSWORD}
ADMIN_KEY=${ADMIN_KEY}
GRAFANA_ADMIN_PASSWORD=${GRAFANA_ADMIN_PASSWORD}
MOCK_FAULT_TOKEN=${MOCK_FAULT_TOKEN:-}
EDGE_APP_1_IP=${EDGE1_IP}
EDGE_APP_2_IP=${EDGE2_IP}
DATA_CORE_IP=${DATA_IP}
MODEL_OPS_IP=${OPS_IP}
VIP=${VIP_IP}
NODE_NAME=${node_name}
POLICY_VER=p1
CACHE_ENABLED=true
EOF
}

# 1. Data Core (VM3 - port 2203)
sync_and_env 2203 "data-core-1"
ssh "${SSH_OPTS[@]}" -p 2203 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.data.yml up -d && sudo mkdir -p /var/backups/modelport && sudo chown ubuntu:ubuntu /var/backups/modelport && sudo touch /var/log/modelport-backup.log && sudo chown ubuntu:ubuntu /var/log/modelport-backup.log && echo '*/15 * * * * ubuntu PG_CONTAINER=modelport-data-postgres-1 /opt/modelport/scripts/backup.sh >>/var/log/modelport-backup.log 2>&1' | sudo tee /etc/cron.d/modelport-backup >/dev/null && sudo chmod 0644 /etc/cron.d/modelport-backup"

# 2. Model & Ops (VM4 - port 2204) — build shared mock-llm image once to avoid Docker 29 parallel-tag race
sync_and_env 2204 "model-ops-1"
ssh "${SSH_OPTS[@]}" -p 2204 "ubuntu@${NAT_IP}" "cd /opt/modelport && docker compose -f docker-compose.ops.yml build mock-frontier && docker compose -f docker-compose.ops.yml up -d --no-build"

# 3. Edge App 1 & 2 (VM1 - 2201, VM2 - 2202)
for pair in "2201:edge-app-1:${EDGE1_IP}:${EDGE2_IP}:MASTER:110" "2202:edge-app-2:${EDGE2_IP}:${EDGE1_IP}:BACKUP:100"; do
  IFS=':' read -r port node self_ip peer_ip state prio <<< "${pair}"
  sync_and_env "${port}" "${node}"
  ssh "${SSH_OPTS[@]}" -p "${port}" "ubuntu@${NAT_IP}" "
    set -euo pipefail
    cd /opt/modelport
    bash config/nginx/gen-selfsigned.sh '${NAT_IP}' '${VIP_IP}' '${EDGE1_IP}' '${EDGE2_IP}'
    docker compose -f docker-compose.edge.yml up -d --build
    KA_ROUTER_ID='${node}' \
    KA_STATE='${state}' \
    KA_PRIORITY='${prio}' \
    KA_INTERFACE='ens3' \
    KA_VRID='51' \
    KA_VIP='${VIP_IP}/32' \
    KA_AUTH_PASS='${KA_AUTH_PASS}' \
    KA_SELF_IP='${self_ip}' \
    KA_PEER_IP='${peer_ip}' \
      envsubst < config/keepalived/keepalived.conf.tmpl | sudo tee /etc/keepalived/keepalived.conf >/dev/null
    sudo chmod 600 /etc/keepalived/keepalived.conf
    sudo systemctl enable --now keepalived
    sudo systemctl restart keepalived
  "
done

echo "=== Deployment Complete! ==="
echo "HTTPS Gateway (edge-app-1): https://${NAT_IP}"
echo "HTTPS Gateway (edge-app-2): https://${NAT_IP}:8443"
echo "Internal VIP (inside VPC):  https://${VIP_IP}"
echo "Grafana AX Portal:          http://${NAT_IP}:3000"
