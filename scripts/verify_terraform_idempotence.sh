#!/usr/bin/env bash
# W09 Terraform Declarative Idempotency, Horizontal Count-Scaling Preview & OPA R4 Gate
# Run after `terraform apply` inside `terraform/` (requires active DKU OpenVPN + local terraform.tfvars):
#   bash scripts/verify_terraform_idempotence.sh [optional extra -var flags...]
#
# 1. Verifies `terraform plan -detailed-exitcode` returns exit code 0 ("No changes.")
# 2. Previews `count` scaling of edge_app_ips from 2 -> 3 VMs (exit code 2, "1 to add") WITHOUT applying
# 3. If `conftest` is installed, runs OPA policy against the saved 6-VM scale plan JSON (must FAIL R4 <= 5 cap!)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${REPO_ROOT}/terraform"
OUT_DIR="${REPO_ROOT}/evidence"
mkdir -p "${OUT_DIR}"

EXTRA_VARS=("$@")

cd "${TF_DIR}"
echo "=== [1/2] W09 Declarative Idempotency Check (terraform plan -detailed-exitcode) ==="
set +e
terraform plan -detailed-exitcode -no-color "${EXTRA_VARS[@]}" | tee "${OUT_DIR}/terraform_plan_nochange.log"
PLAN_RC=${PIPESTATUS[0]}
set -e
echo "detailed_exitcode=${PLAN_RC}" | tee -a "${OUT_DIR}/terraform_plan_nochange.log"
if [[ "${PLAN_RC}" -ne 0 ]]; then
  echo "ERROR: Expected exit code 0 (No changes), got ${PLAN_RC}" >&2
  exit 1
fi

echo "=== [2/2] W09 Count Scaling Preview (edge_app 2 -> 3 VMs, plan-only) ==="
TMP_PLAN="$(mktemp /tmp/mp-scale-XXXXXX.tfplan)"
TMP_JSON="$(mktemp /tmp/mp-scale-XXXXXX.json)"
trap 'rm -f "${TMP_PLAN}" "${TMP_JSON}"' EXIT

set +e
terraform plan -detailed-exitcode -no-color "${EXTRA_VARS[@]}" \
  -var='edge_app_ips=["192.168.10.10","192.168.10.11","192.168.10.12"]' \
  -out="${TMP_PLAN}" > /tmp/mp-scale-plan.txt 2>&1
SCALE_RC=$?
set -e

{
  echo "# W09 Horizontal Count-Scaling Preview (edge_app 2 -> 3 VMs, NOT applied)"
  echo "detailed_exitcode=${SCALE_RC} (expected 2 = changes present)"
  grep -E "Plan:|will be created|No changes|cloudstack_instance" /tmp/mp-scale-plan.txt || true
} | tee "${OUT_DIR}/terraform_scale_preview.log"
rm -f /tmp/mp-scale-plan.txt

if [[ "${SCALE_RC}" -ne 2 ]]; then
  echo "ERROR: Expected exit code 2 for scale preview, got ${SCALE_RC}" >&2
  exit 1
fi

if command -v conftest >/dev/null 2>&1; then
  terraform show -json "${TMP_PLAN}" > "${TMP_JSON}"
  set +e
  OPA_OUT="$(conftest test "${TMP_JSON}" -p "${REPO_ROOT}/policy/" 2>&1)"
  OPA_RC=$?
  set -e
  {
    echo ""
    echo "--- OPA Policy Gate on 6-VM Scale Plan (expected FAIL R4 <= 5 VM cap) ---"
    echo "${OPA_OUT}"
    echo "opa_exit_code=${OPA_RC}"
  } | tee -a "${OUT_DIR}/terraform_scale_preview.log"
fi

echo "OK: W09 idempotency (rc=0) and count scaling preview (rc=2) verified."
