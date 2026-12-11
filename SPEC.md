# ModelPort Lite — Technical Specification (Single Source of Truth)

> **Course**: Dankook Univ. 2026-2 Infrastructure Design & Implementation Final Assignment  
> **Deadline**: 2026-12-14 12:00 KST (Canvas `[학번]` folder zip + Public GitHub `+2pt`)  
> **Target Cloud**: Solid Cloud 2.0 (Apache CloudStack, Zone `DKU`, Account Quota `8 vCPU / 16 GiB`)  
> **Public GitHub**: `https://github.com/Suya020504/modelport-lite`  
> **Final Submission Topology (v2)**: **5-VM HA** (`Medium×3 + Small×2 = 8 vCPU / 16 GiB / 100 GiB`, PG16 Primary `.20` → Async Hot Standby `.21`) *(v1 4-VM `5C/10G` archive preserved in `evidence/4vm_baseline_archive/`)*  
> **Rule**: All data is 100% synthetic. Zero real secrets or real PII anywhere in code, tests, docs, or git history.

---

## 1. Product Goal & Priorities
- **One-liner**: Enterprise AI Budget Efficiency (FinOps), PII Guardrail, and Fault-Tolerant AI Gateway + Grafana AX Operations Portal.
- **Priority #1**: Security & Compliance (API key auth, regex PII Fail-Closed blocking before cache, private data tier via `ufw`, secret isolation, OPA/Trivy/Gitleaks).
- **Priority #2**: Cost Efficiency / FinOps (per-department monthly mock budget with concurrency-safe reservation, exact-match Redis prompt cache isolated by `dept_id + model + policy_ver`, low-cost sLLM fallback).
- **Secondary**: High Availability (Edge/App 2-node redundancy, `mock-frontier` -> `mock-sllm` automatic fallback, Redis failure graceful degradation, PostgreSQL backup/restore RPO & RTO verification).

---

## 2. Exact Solid Cloud 5-VM HA Topology (8 vCPU / 16 GiB — v2 Final Submission Baseline)

> *Archived v1 baseline (4-VM `Small×3 + Medium×1 = 5 vCPU / 10 GiB`, commit `508118d`) is preserved under `evidence/4vm_baseline_archive/`.*

| VM Name | Offering | vCPU / RAM | Role & Services | Exposed Ports (`ufw`) |
|---|---|---:|---|---|
| `edge-app-1` | `Medium` | 2 / 4 GiB | Nginx (TLS + LB) + Keepalived VIP (Master `.100`) + FastAPI `modelport` #1 + `node_exporter` | 22(VPN), 80, 443, VRRP(112), 9100(ops only), 8000(LB/ops only) |
| `edge-app-2` | `Medium` | 2 / 4 GiB | Nginx (TLS + LB) + Keepalived VIP (Backup `.100`) + FastAPI `modelport` #2 + `node_exporter` | 22(VPN), 80, 443, VRRP(112), 9100(ops only), 8000(LB/ops only) |
| `data-core-1` | `Small` | 1 / 2 GiB | PostgreSQL 16 Primary (`wal_level=replica`, `modelport_repl`) + Redis 7 + Exporters + Backup Cron (`pg_dump`) | 22(VPN), 5432(`edge-1/2`, `data-core-2`, `ops`), 6379(`edge-1/2`, `ops`), 9100/9187/9121(`ops`) |
| `data-core-2` | `Small` | 1 / 2 GiB | PostgreSQL 16 Async Hot Standby (`pg_basebackup -Fp -Xs -R`) + `postgres_exporter` + `node_exporter` | 22(VPN), 5432(`edge-1/2`, `data-core-1`, `ops`), 9100/9187(`ops`) |
| `model-ops-1` | `Medium` | 2 / 4 GiB | `mock-frontier` (:8001) + `mock-sllm` (:8002) + Prometheus (:9090, 13 targets) + Grafana (:3000, 29 panels) + k6 | 22(VPN), 3000(VPN), 9090(subnet), 8001/8002(`edge-1/2` only) |

> **Solid Cloud Verified Rules (from W03–W14 Labs)**:
> - Provider: `cloudstack/cloudstack` version `~> 0.5.0`, `api_url = "https://dku.kloud.zone/client/api"`.
> - Template regex anchor: `^Ubuntu_24.04$`, `root_disk_size = 20`, **`expunge = true`**.
> - `securitygroupsenabled = false` on Solid Cloud -> **each VM's `ufw` is the sole East-West firewall** (`network_mode: host`).
> - SSH hardening: `/etc/ssh/sshd_config.d/00-modelport-hardening.conf` (first-match-wins before `50-cloud-init.conf`, `PasswordAuthentication no`, `PermitRootLogin no`) verified via `sshd -T` on 5/5 VMs.
> - `/healthz` MUST NOT check external Redis/DB so a cache outage does not cascade-kill healthy gateway instances. `/readyz` exposes both `checks` and actual connected `backends`.

---

## 3. Fixed 5-Step Request Pipeline (Exact Order & Semantics)

Endpoint: `POST /v1/chat/completions`
Headers: `X-API-Key: <dept_synthetic_key>`
Body: `{ "model": "frontier" | "sllm", "prompt": "..." }`

1. **Step 1 — Department API Key Auth**:
   - Look up key hash (SHA-256) in PostgreSQL `departments` / `api_keys` (`is_active = true`).
   - Invalid or revoked key -> immediately return `401 Unauthorized` (increment `modelport_auth_failures_total`).
2. **Step 2 — PII Regex Guardrail (MUST precede Cache)**:
   - Detect synthetic Korean RRN (`\d{6}-[1-4]\d{6}`), phone (`01[016789]-?\d{3,4}-?\d{4}`), email, 16-digit card (`\d{4}-\d{4}-\d{4}-\d{4}`), and synthetic API key patterns (`sk-[A-Za-z0-9]{16,}`, `AKIA[0-9A-Z]{16}`).
   - On match: **DO NOT store raw prompt anywhere** (not in Redis, not in DB, not in logs!). Record only `{dept_id, pii_type, timestamp}` in `audit_logs`, increment `modelport_pii_blocked_total{dept,type}`, return `422 Unprocessable Entity`.
3. **Step 3 — Redis Exact-Match Prompt Cache**:
   - Key: `mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(normalized_prompt)}`.
   - On HIT: record audit log with `cache_hit=true, mock_cost_usd=0.0`, increment `modelport_cache_hits_total{dept}`, return `200 OK` with header `X-ModelPort-Cache: HIT`.
   - On Redis connection/timeout error: log warning, increment `modelport_redis_errors_total`, **bypass cache (Graceful Degradation)** and continue to Step 4.
4. **Step 4 — PostgreSQL Concurrency-Safe Budget Reservation (MUST precede Model Call)**:
   - Mock Pricing Table (explicitly synthetic):
     - `frontier`: `$3.00 / 1M tokens` (`$0.000003 / token`)
     - `sllm`: `$0.40 / 1M tokens` (`$0.0000004 / token`)
   - Estimate reserved max tokens (e.g., `prompt_tokens + 256` max completion tokens -> `reserved_cost_usd`).
   - Inside PostgreSQL transaction (`SELECT ... FOR UPDATE` on `departments` row):
     - If `spent_usd + reserved_usd + this_reserve > monthly_budget_usd`: rollback, increment `modelport_budget_blocked_total{dept}`, return `429 Too Many Requests`.
     - Else: `reserved_usd += this_reserve`, commit.
   - On PostgreSQL outage: **Fail-Closed** -> return `503 Service Unavailable` (never allow unbounded unbilled calls).
5. **Step 5 — Upstream Mock Model Call + Automatic Fallback + Settlement**:
   - Call `mock-frontier` (`timeout=1.5s`).
   - If `mock-frontier` returns `503` or times out -> retry **once** against `mock-sllm` (`fallback=true`, increment `modelport_fallback_total{dept}`).
   - Compute actual mock cost (`actual_tokens * model_unit_price`), release reservation and add actual cost to `spent_usd` in PostgreSQL (`UPDATE departments SET reserved_usd = GREATEST(0, reserved_usd - :res), spent_usd = spent_usd + :act`), insert `audit_logs` row (never raw prompt!), write response to Redis cache (`TTL=600s` if Redis available).
   - If both upstream models fail: release reservation (`reserved_usd -= :res`), return `502 Bad Gateway`.

---

## 4. API & UI Scope (Keep Strictly Minimal)

### Gateway (`app/gateway/`)
- `POST /v1/chat/completions` — 5-step pipeline above
- `GET /healthz` — fast liveness (`200 {"status":"ok","node":"..."}`, NO DB/Redis dependency)
- `GET /readyz` — checks PG + Redis connectivity (`200` / `503`)
- `GET /metrics` — Prometheus exposition format (`http_requests_total`, `http_request_duration_seconds` histogram, `modelport_cache_hits_total`, `modelport_cache_misses_total`, `modelport_pii_blocked_total`, `modelport_budget_blocked_total`, `modelport_fallback_total`, `modelport_mock_cost_usd_total`, `modelport_mock_saved_usd_total`, `modelport_dept_budget_ratio`)
- `GET /admin/summary` (requires `X-Admin-Key`) — per-department budget, spent, reserved, cache hit rate, PII blocked, fallback counts
- `POST /admin/keys/{dept_id}/rotate` (requires `X-Admin-Key`) — immediately revokes old synthetic key and returns new key (for S4 Security Incident response)
- `GET /` — lightweight single-file static HTML test console (no React/npm build!) letting user test all 5 scenarios interactively and view `/admin/summary` live

### Mock LLM Servers (`app/mock_llm/`)
- Single lightweight FastAPI app parameterized by env vars (`MODEL_NAME`, `BASE_LATENCY_MS`, `JITTER_MS`, `FAIL_RATE`, `FORCE_503`, `UNIT_PRICE_PER_1M`):
  - `mock-frontier` (`:8001`, default `BASE_LATENCY_MS=350`, `$3.00/1M`)
  - `mock-sllm` (`:8002`, default `BASE_LATENCY_MS=180`, `$0.40/1M`)
  - `POST /admin/fault` — toggle `force_503` or `latency_ms` at runtime for deterministic S1 fault injection!
  - `GET /healthz`, `POST /generate`

---

## 5. Strict Directory & AI Ownership Map (1-File-1-AI Rule)

```text
modelport-lite/
├─ SPEC.md                    # Owner: Gemini (Orchestrator)
├─ CLAUDE.md / AGENTS.md      # Owner: Gemini
├─ .claude/settings.json      # Owner: Gemini (W14 AIOps Harness)
├─ ai-log.md / THIRD_PARTY.md # Owner: Gemini
├─ terraform/                 # Owner: Gemini (CloudStack ~> 0.5.0, 5-VM HA modules, cloud-init)
├─ policy/                    # Owner: Gemini (OPA Conftest Rego rules + 5-VM valid & violation fixtures)
├─ .github/workflows/         # Owner: Gemini (CI: gitleaks, fmt/validate/tflint/trivy/conftest/promtool, multi-stage image, pytest 80, PG16 2)
├─ app/                       # Owner: Opus 5.5 (Antigravity)
│  ├─ gateway/                # FastAPI gateway, PG16 multi-host read-write, PII, cache, budget, Ops Hub, PydanticAI HITL, SEED v3 console
│  └─ mock_llm/               # Parameterized mock-frontier & mock-sllm FastAPI app
├─ config/                    # Owner: Opus 5.5 (Antigravity)
│  ├─ nginx/                  # Reverse proxy, TLS, upstream LB, passive healthcheck
│  ├─ keepalived/             # VRRP + dual vrrp_script healthcheck templates
│  ├─ prometheus/             # prometheus.yml (13 targets) + W13 21 rules (Fast+Slow burn-rate/p95)
│  └─ grafana/                # Provisioned datasource + AX Operations Portal dashboard JSON (29 panels)
├─ docker-compose.yml         # Owner: Opus 5.5 (local all-in-one dev/test stack)
├─ docker-compose.edge.yml    # Owner: Opus 5.5 (for edge-app-1 & edge-app-2)
├─ docker-compose.data.yml    # Owner: Opus 5.5 (for data-core-1 PG16 Primary + Redis 7)
├─ docker-compose.data-standby.yml # Owner: Opus 5.5 (for data-core-2 PG16 Async Hot Standby)
├─ docker-compose.ops.yml     # Owner: Opus 5.5 (for model-ops-1)
├─ scripts/                   # Owner: Shared (Opus: backup/restore; Gemini: verify/analysis)
└─ tests/                     # Owner: Opus 5.5 (pytest unit/concurrency + k6 load scripts)
```

---

## 6. Acceptance Criteria (Done Definition)
1. **Docker Security (W10)**: Fixed base tags (`python:3.12-slim`), non-root numeric UID (`USER 10001`), `.dockerignore`, `service_healthy`, DB/Redis ports not exposed publicly.
2. **Unit & Concurrency Tests (`pytest`)**:
   - Normal flow -> `200`, DB audit & spent updated.
   - Repeat prompt same dept -> `200` + `X-ModelPort-Cache: HIT` + cost `$0`.
   - Same prompt different dept -> cache MISS (tenant isolation).
   - PII prompt (RRN/phone/email/card/synthetic key) -> `422`, zero raw prompt in Redis/DB.
   - Concurrent budget test (e.g., 20 simultaneous requests against tight budget) -> NEVER overspends `monthly_budget_usd`!
   - `mock-frontier` 503 -> automatic single fallback to `mock-sllm` (`fallback=true`).
   - Redis down -> graceful degradation (`200` bypassing cache).
   - Key rotation -> old key immediately `401`, new key `200`.
3. **IaC & Policy Gates**: `terraform fmt -check`, `terraform validate`, `trivy config`, `conftest test` (pass valid + block intentional violation), `gitleaks detect` = 0 findings.
