# ModelPort Lite — AI Gateway & Mock LLM (`app/`)

> Owner: Antigravity / Opus (Wave 1). All departments, keys, prices and prompts are **synthetic**.

## Fixed 5-step pipeline — `POST /v1/chat/completions`

| # | Step | Failure behaviour |
|---|------|-------------------|
| 1 | Department key auth — `SHA-256(X-API-Key)` lookup in `api_keys` (`is_active`) | `401` (`modelport_auth_failures_total`); DB down → `503` fail-closed |
| 2 | PII regex guardrail **before cache** — RRN, phone, email, card, `sk-…`, `AKIA…`, `mp_*` keys (NFKC + zero-width stripped) | `422`; only `{dept_id, pii_type, ts}` audited — raw prompt never cached/stored/logged/forwarded |
| 3 | Redis exact-match cache `mp:v1:{dept}:{model}:{policy_ver}:{sha256(norm_prompt)}` | HIT → `200`, `$0`, `X-ModelPort-Cache: HIT`; Redis down → `BYPASS` (still `200`), 5 s circuit breaker |
| 4 | Budget reservation `(est_prompt_tokens + 256) × price`, `SELECT … FOR UPDATE` | `429` when `spent + reserved + this > budget`; DB down → `503` (no model call) |
| 5 | `mock-frontier` (timeout 1.5 s) → on 503/5xx/timeout/connect error **one** retry on `mock-sllm` (`fallback=true`) → settle `spent += actual`, `reserved -= reserve` + audit in one TX → cache write (TTL 600 s, never for fallback answers) | both down → reservation released, `502` |

Response headers: `X-ModelPort-Cache` (`HIT`/`MISS`/`BYPASS`/`OFF`), `X-ModelPort-Fallback`, `X-ModelPort-Model`,
`X-ModelPort-Cost-USD`, `X-ModelPort-Node`, `X-Request-ID`.

Synthetic pricing: `frontier` $3.00 / 1M tokens · `sllm` $0.40 / 1M tokens.

## Other endpoints

| Endpoint | Notes |
|---|---|
| `GET /healthz` | liveness only — **no DB/Redis calls** (Nginx/Keepalived never cascade on a data-tier outage) |
| `GET /readyz` | PostgreSQL + Redis checks → `200` / `503` |
| `GET /metrics` | `http_requests_total{method,path,status}`, `http_request_duration_seconds_bucket`, `modelport_*` |
| `GET /admin/summary` | `X-Admin-Key` — per-dept budget/spent/reserved, cache hit rate, PII, 429, fallbacks, saved $ |
| `POST /admin/keys/{dept_id}/rotate` | `X-Admin-Key` — revokes every active key of the dept, returns a new one **once** (S4) |
| `POST /admin/upstream-fault` | `X-Admin-Key` — proxies `{"target","force_503","latency_ms"}` to the mock (console fallback demo) |
| `GET /` | single-file test console (hash-based CSP, keys kept in `sessionStorage` only) |

Mock LLM (`app/mock_llm`, one image): `GET /healthz`, `POST /generate`, `GET|POST /admin/fault`
(`force_503`, `latency_ms`, `jitter_ms`, `fail_rate`; optional `FAULT_TOKEN`), `GET /metrics`.
Env: `MODEL_NAME`, `BASE_LATENCY_MS`, `JITTER_MS`, `FAIL_RATE`, `FORCE_503`, `UNIT_PRICE_PER_1M`, `PORT`.

## Synthetic demo departments & keys

Seeded by `sql/init.sql` (hashes only) and by the SQLite dev store. **Dummy values — rotate after any public deploy.**

| dept | budget (synthetic) | demo key |
|---|---:|---|
| `mkt` | $50.00 | `mp_demo_mkt_0000000001` |
| `dev` | $100.00 | `mp_demo_dev_0000000001` |
| `fin` | $30.00 | `mp_demo_fin_0000000001` |
| `hr` | $0.01 (tight → 429 demo) | `mp_demo_hr_0000000001` |

The gateway connects as the least-privilege role `modelport_app` (`sql/02-app-role.sh`): budget columns UPDATE only,
`audit_logs` INSERT/SELECT only (append-only). `audit_logs` has **no prompt column**.

## Configuration (env)

Secrets come only from the environment (`.env` from `config/env.example`, chmod 600): `PG_PASSWORD`
(required, fail-fast), `REDIS_PASSWORD`, `ADMIN_KEY` (unset → admin endpoints disabled), `MOCK_FAULT_TOKEN`.
Other knobs: `STORE_BACKEND` (`postgres`|`sqlite`), `PG_HOST/PORT/USER/DB`, `REDIS_HOST/PORT`, `CACHE_ENABLED`,
`CACHE_TTL_S`, `POLICY_VER`, `FRONTIER_TIMEOUT_S` (1.5), `SLLM_TIMEOUT_S` (3.0), `MAX_COMPLETION_TOKENS` (256),
`NODE_NAME`, `PRICE_FRONTIER_PER_1M`, `PRICE_SLLM_PER_1M`.

## Run

```bash
# unit tests (no PostgreSQL / Redis / Docker needed)
pip install -r tests/requirements.txt
python -m pytest -v

# local dev without Docker (SQLite store, Redis optional -> BYPASS)
cd app
STORE_BACKEND=sqlite ADMIN_KEY=dev-only MOCK_FRONTIER_URL=http://127.0.0.1:8001 MOCK_SLLM_URL=http://127.0.0.1:8002 \
  uvicorn --factory gateway.main:create_app --port 8000
MODEL_NAME=mock-frontier uvicorn --factory mock_llm.main:create_app --port 8001
MODEL_NAME=mock-sllm UNIT_PRICE_PER_1M=0.40 BASE_LATENCY_MS=180 uvicorn --factory mock_llm.main:create_app --port 8002

# full stack
cp config/env.example .env && chmod 600 .env   # fill secrets
bash config/nginx/gen-selfsigned.sh localhost
docker compose up -d --build                   # https://localhost:8443/
```

## Tests (`tests/`)

* `unit/test_pipeline.py` — the 8 SPEC §6 scenarios + fail-closed DB, auth-before-body, metrics, admin, CSP
* `unit/test_pii.py`, `unit/test_cache.py`, `unit/test_mock_llm.py`
* `prometheus/alerts_test.yml` — `promtool test rules` for burn-rate / p95 / PII alerts
* `load/k6_load.js` (10→30→60 VU, 35 % repeated prompts, cache OFF/ON) · `load/s4_attack.js` (S4 drill)
