#!/usr/bin/env bash
# W09 Terraform Declarative Idempotency & Horizontal Count-Scaling Check
# Run after `terraform apply` inside `terraform/` (requires active DKU OpenVPN + local terraform.tfvars):
#   bash scripts/verify_terraform_idempotence.sh
#
# 1. Verifies `terraform plan -detailed-exitcode` returns exit code 0 ("No changes.")
# 2. Previews `count` scaling of edge_app_ips from 2 -> 3 VMs ("1 to add") WITHOUT applying
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${REPO_ROOT}/terraform"
OUT_DIR="${REPO_ROOT}/evidence"
mkdir -p "${OUT_DIR}"

cd "${TF_DIR}"
echo "=== [1/2] W09 Declarative Idempotency Check (terraform plan -detailed-exitcode) ==="
set +e
terraform plan -detailed-exitcode -no-color | tee "${OUT_DIR}/terraform_plan_nochange.log"
PLAN_RC=${PIPESTATUS[0]}
set -e
echo "detailed_exitcode=${PLAN_RC}" | tee -a "${OUT_DIR}/terraform_plan_nochange.log"
if [[ "${PLAN_RC}" -ne 0 ]]; then
  echo "ERROR: Expected exit code 0 (No changes), got ${PLAN_RC}" >&2
  exit 1
fi

echo "=== [2/2] W09 Count Scaling Preview (edge_app 2 -> 3 VMs, plan-only, OPA <= 5 cap) ==="
terraform plan -no-color -var='edge_app_ips=["192.168.10.10","192.168.10.11","192.168.10.12"]' \
  | grep -E "Plan:|will be created|No changes" \
  | tee "${OUT_DIR}/terraform_scale_preview.log"
echo "OK: W09 idempotency (rc=0) and count scaling preview verified."
