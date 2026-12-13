# Suya AI Desk — AI Gateway & Mock LLM (`app/`)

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
| `GET /v1/usage/month` | 부서 키로 자기 부서만, 관리자 키로 전체 부서의 UTC 기준 이번 달 사용량과 예산을 조회 |
| `GET /v1/usage/exchange` | 인증한 사용자의 달러·원화 환산 정보와 기준일. 모의 실습의 고정값과 공개 API를 구분 |
| `GET /v1/usage/providers` | 관리자가 연결한 공급사별 부서 사용량과 비용. 부서 키로 전체 계정 조회 불가 |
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
# From the repository root or extracted student folder, using Python 3.12 or 3.13
python -m pip install -r app/gateway/requirements.txt -r app/mock_llm/requirements.txt -r tests/requirements.txt
python -m pytest -v tests/unit

# Isolated loopback demo at http://127.0.0.1:8000/ with two mock models,
# temporary SQLite and a local TTL cache. Ctrl+C ends the demo.
python scripts/run_live_local.py --demo
# Use --demo --live-fx for public USD/KRW rates without paid AI requests.
# For a busy port, use --demo --demo-port 8010, then open http://127.0.0.1:8010/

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


## 대시보드 월별 통계

대시보드는 `/v1/usage/month`를 사용합니다. 요청을 마치거나 탭을 바꿀 때, 화면이 활성 상태이면 15초마다 다시 조회합니다. 서버는 요청에 사용한 인증 정보로 조회 범위를 정합니다. 이전부터 제공하던 `/v1/usage/me`와 `/admin/summary`의 누적 건수는 별도입니다.

- 답변 수는 새 답변과 재사용을 합산합니다. 개인정보 차단, 예산 차단, 두 모델이 모두 응답하지 못한 경우는 분리합니다. 인증 전에 거절된 질문은 특정 부서의 사용량으로 집계하지 않습니다.
- 월 사용액은 해당 월에 확정한 금액입니다. 잔액은 월 한도에서 확정액과 아직 처리 중인 예상 비용을 빼서 계산합니다. 재사용 절감액은 기존 답변을 만드는 데 들었던 모의 비용입니다.
- [호출 경로 확인](../../scripts/verify_request_path.py)은 별도 HTTP 클라이언트로 질문을 보내고 모의 서버 두 대의 호출 횟수를 직접 셉니다. 실제 회사 계정, 외부 유료 AI, 파일 업로드 기능은 사용하지 않습니다.

## 토큰과 비용을 읽는 기준

[운영자 설정과 실습](../../docs/METERING.md)을 참고하세요. 입력·출력 토큰은 새 답변에만 더합니다. `cached_input_tokens`와 `cache_created_tokens`는 입력 토큰의 부분 집합입니다. `estimated_usage_calls`는 응답이 누락되거나 출처를 구분할 수 없는 이전 기록입니다.

- `spent_usd`는 부서 내부 예산에 반영한 달러 금액입니다. `token_cost_usd`는 사용량과 모델 단가로 계산한 비용이며, 예산 예약 상한을 적용하기 전의 금액입니다. 두 값이 다르면 요금 내역에 구분해 표시합니다.
- `price_source`는 모의 단가, 모델 가격표, 대체 단가 중 어느 기준을 사용했는지 알려 줍니다. `modelport_tokens_total`에 읽기와 쓰기를, `modelport_token_estimate_usd_total`에 공급사와 단가 출처별 추정액을 기록합니다.
- 공급사 보고서는 최근에 모두 수신한 월별 집계를 교체합니다. 조회가 실패하면 같은 달의 이전 자료에 표시를 붙이고, 권한 거부 시 자료를 비웁니다. 하나라도 불완전할 때는 통합 합계를 숨깁니다.
