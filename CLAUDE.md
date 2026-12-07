# AI Working Rules & AIOps Harness (ModelPort Lite)

Read `SPEC.md` completely before editing any file.

## 1. Strict Security Guardrails (Non-Negotiable — `-10pt` Penalty Prevention)
- **NEVER** write, read, commit, log, or paste real API keys, passwords, `terraform.tfvars`, `*.tfstate`, `.env`, private keys, or real personal information.
- **ALWAYS** use synthetic dummy keys (`mp_demo_mkt_...`) and synthetic data only.
- **NEVER** store raw prompts in PostgreSQL, Redis, or application logs when PII is detected.
- **NEVER** create cloud resources manually in web console; all Solid Cloud VMs must be provisioned via `terraform/`.

## 2. File Ownership (1-File-1-AI Boundary)
- **Antigravity / Opus 5.5 (Implementation Lead)**: `app/`, `config/`, `docker-compose*.yml`, `scripts/backup.sh`, `scripts/restore.sh`, `tests/`
- **Gemini (Orchestrator / IaC / QA)**: `SPEC.md`, `CLAUDE.md`, `AGENTS.md`, `.claude/`, `terraform/`, `policy/`, `.github/`, `docs/`, `ai-log.md`, `THIRD_PARTY.md`
- Do not modify files outside your assigned directories without coordinating first.

## 3. Code & Infrastructure Quality Gates
- **Docker (W10 standard)**: Pin image tags (`python:3.12-slim`, `postgres:16-alpine`, `redis:7-alpine`), run app containers as numeric non-root UID (`USER 10001`), include `.dockerignore`, use `condition: service_healthy`.
- **Healthcheck (W14 standard)**: `/healthz` must NOT depend on Redis/PostgreSQL (prevent cascading failure). Put dependency checks in `/readyz`.
- **PromQL Compatibility (W13 standard)**: Expose standard `http_requests_total{method,path,status}` and `http_request_duration_seconds_bucket` histograms so course SLO PromQL queries work out of the box.
- **Terraform (W09 standard)**: `cloudstack/cloudstack ~> 0.5.0`, `expunge = true`, `^Ubuntu_24.04$`, `variables.tf` + `outputs.tf` + `terraform.tfvars.example`.

## 4. Verification Before Reporting Done
- App changes: run `pytest -v` and verify all 8 required behaviors pass (including concurrency budget lock & PII non-persistence).
- Terraform changes: run `terraform fmt -check`, `terraform validate`, `trivy config`, `conftest test`.
- Security check: confirm no secret values exist in tracked files (`gitleaks` / grep check).
- Log any AI mistakes caught during review in `ai-log.md` (required for rubric ⑥ AI Usage).
