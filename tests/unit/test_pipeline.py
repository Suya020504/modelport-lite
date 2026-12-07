"""SPEC.md section 6 — the 8 mandatory pipeline scenarios (+ fail-closed extras).

All data is synthetic. Sensitive-looking strings are assembled at runtime so
secret scanners never see a literal key in the repository.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from app.gateway.config import Settings
from app.gateway.main import estimate_prompt_tokens
from app.gateway.store import BudgetExceeded, money

from ..conftest import TEST_ADMIN_KEY

pytestmark = pytest.mark.anyio

FRONTIER_PER_TOKEN = Decimal("3.00") / Decimal(1_000_000)
SLLM_PER_TOKEN = Decimal("0.40") / Decimal(1_000_000)

# (case id, prompt, expected pii type, the sensitive substring that must never persist)
_SK = "sk-" + "demo" * 5  # synthetic OpenAI-style key, built at runtime
_AKIA = "AKIA" + "IOSFODNN7EXAMPLE"  # AWS documentation example id (synthetic)
PII_CASES = [
    ("rrn", "내 주민번호는 900101-1234567 입니다. 요약해줘", "rrn", "900101-1234567"),
    ("phone", "고객 연락처 010-1234-5678 로 안내문 작성", "phone", "010-1234-5678"),
    ("email", "send the report to test.user@example.com today", "email", "test.user@example.com"),
    ("card", "결제 카드 4111-1111-1111-1111 승인 문구", "card", "4111-1111-1111-1111"),
    ("openai_key", f"debug this config: OPENAI={_SK}", "api_key", _SK),
    ("aws_key", f"aws id {_AKIA} leaked?", "api_key", _AKIA),
    ("fullwidth_phone", "번호 ０１０-９８７６-５４３２ 저장", "phone", "０１０-９８７６-５４３２"),
]


def _metric_value(text: str, line_prefix: str) -> float:
    for line in text.splitlines():
        if line.startswith(line_prefix):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


# ---------------------------------------------------------------------------
# 1. Normal flow -> 200, audit row written, spent updated
# ---------------------------------------------------------------------------
async def test_1_normal_flow_200_audit_and_spent(build_gateway):
    gw = build_gateway()
    r = await gw.chat(gw.key("mkt"), "2026 하반기 마케팅 캠페인 아이디어 3개")
    assert r.status_code == 200, r.text
    body = r.json()
    assert r.headers["X-ModelPort-Cache"] == "MISS"
    assert body["modelport"]["fallback"] is False
    assert body["modelport"]["model_used"] == "frontier"
    assert body["choices"][0]["message"]["content"].startswith("[mock-frontier]")

    cost = Decimal(str(body["modelport"]["mock_cost_usd"]))
    assert cost > 0
    expected = money(body["usage"]["total_tokens"] * FRONTIER_PER_TOKEN)
    assert money(cost) == expected

    budget = gw.store.get_budget("mkt")
    assert budget.spent_usd == expected
    assert budget.reserved_usd == 0  # reservation fully released after settlement

    rows = gw.store.audit_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["event_type"] == "completion" and row["status_code"] == 200
    assert Decimal(row["mock_cost_usd"]) == expected
    assert "prompt" not in row  # schema has no prompt column at all
    assert "캠페인".encode() not in gw.persisted_bytes()  # raw prompt never persisted


# ---------------------------------------------------------------------------
# 2. Repeat prompt, same dept -> HIT, cost $0
# ---------------------------------------------------------------------------
async def test_2_repeat_prompt_cache_hit_zero_cost(build_gateway):
    gw = build_gateway()
    first = await gw.chat(gw.key("mkt"), "분기 보고서 요약 템플릿")
    assert first.status_code == 200 and first.headers["X-ModelPort-Cache"] == "MISS"
    spent_after_first = gw.store.get_budget("mkt").spent_usd

    # whitespace differences normalise to the same exact-match key
    second = await gw.chat(gw.key("mkt"), "  분기 보고서   요약 템플릿 ")
    assert second.status_code == 200
    assert second.headers["X-ModelPort-Cache"] == "HIT"
    assert second.headers["X-ModelPort-Cost-USD"] == "0.000000000"
    body = second.json()
    assert body["modelport"]["mock_cost_usd"] == 0.0
    assert body["modelport"]["mock_saved_usd"] > 0
    assert body["choices"][0]["message"]["content"] == first.json()["choices"][0]["message"]["content"]

    budget = gw.store.get_budget("mkt")
    assert budget.spent_usd == spent_after_first  # HIT costs nothing
    hit_rows = [r for r in gw.store.audit_rows() if r["event_type"] == "cache_hit"]
    assert len(hit_rows) == 1 and int(hit_rows[0]["cache_hit"]) == 1
    assert Decimal(hit_rows[0]["mock_cost_usd"]) == 0

    metrics = (await gw.client.get("/metrics")).text
    assert _metric_value(metrics, 'modelport_cache_hits_total{dept="mkt"}') == 1.0
    assert _metric_value(metrics, 'modelport_mock_saved_usd_total{dept="mkt"}') > 0


# ---------------------------------------------------------------------------
# 3. Same prompt, different dept -> MISS (tenant isolation)
# ---------------------------------------------------------------------------
async def test_3_same_prompt_other_dept_is_cache_miss(build_gateway):
    gw = build_gateway()
    prompt = "신규 입사자 온보딩 체크리스트"
    assert (await gw.chat(gw.key("mkt"), prompt)).headers["X-ModelPort-Cache"] == "MISS"
    assert (await gw.chat(gw.key("mkt"), prompt)).headers["X-ModelPort-Cache"] == "HIT"

    other = await gw.chat(gw.key("dev"), prompt)
    assert other.status_code == 200
    assert other.headers["X-ModelPort-Cache"] == "MISS"  # dev never sees mkt's cache
    # model is part of the key too
    assert (await gw.chat(gw.key("mkt"), prompt, model="sllm")).headers["X-ModelPort-Cache"] == "MISS"

    keys = sorted(k.decode() for k in gw.redis.keys("mp:v1:*"))
    assert len(keys) == 3
    assert any(":mkt:frontier:p1:" in k for k in keys)
    assert any(":dev:frontier:p1:" in k for k in keys)
    assert any(":mkt:sllm:p1:" in k for k in keys)
    assert gw.store.get_budget("dev").spent_usd > 0  # dev paid for its own MISS


# ---------------------------------------------------------------------------
# 4. PII -> 422, zero raw prompt in Redis / DB / logs, nothing forwarded
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case,prompt,pii_type,secret", PII_CASES, ids=[c[0] for c in PII_CASES])
async def test_4_pii_blocked_422_and_never_stored(build_gateway, caplog, case, prompt, pii_type, secret):
    caplog.set_level(logging.DEBUG)
    gw = build_gateway()
    r = await gw.chat(gw.key("mkt"), prompt)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "pii_detected"
    assert pii_type in err["pii_types"]
    assert secret not in r.text  # matched value is never echoed back

    # Redis: nothing cached at all
    assert gw.redis.dbsize() == 0
    # DB: only {dept_id, pii_type, timestamp}-style audit row, no raw prompt bytes anywhere
    rows = gw.store.audit_rows()
    assert len(rows) == 1
    assert rows[0]["event_type"] == "pii_blocked" and rows[0]["dept_id"] == "mkt"
    assert pii_type in rows[0]["pii_type"]
    blob = gw.persisted_bytes()
    assert secret.encode("utf-8") not in blob
    assert prompt.encode("utf-8") not in blob
    # Logs: never contain the prompt or the matched value
    assert secret not in caplog.text and prompt not in caplog.text
    # Nothing was forwarded / charged
    budget = gw.store.get_budget("mkt")
    assert budget.spent_usd == 0 and budget.reserved_usd == 0
    metrics = (await gw.client.get("/metrics")).text
    assert "modelport_upstream_requests_total{" not in metrics
    assert _metric_value(metrics, f'modelport_pii_blocked_total{{dept="mkt",type="{pii_type}"}}') == 1.0


async def test_4b_pii_check_runs_before_cache(build_gateway):
    """Even a prompt that was cached before cannot be served once it carries PII."""
    gw = build_gateway()
    assert (await gw.chat(gw.key("mkt"), "주간 회의록 정리")).status_code == 200
    r = await gw.chat(gw.key("mkt"), "주간 회의록 정리 담당자 010-2222-3333")
    assert r.status_code == 422
    assert gw.redis.dbsize() == 1  # only the earlier clean prompt


# ---------------------------------------------------------------------------
# 5. 20 concurrent requests vs tight budget -> never overspends
# ---------------------------------------------------------------------------
async def test_5_concurrent_budget_never_overspends(build_gateway):
    prompts = [f"동시성 예산 테스트 요청 #{i:02d}" for i in range(20)]
    reserve = money((estimate_prompt_tokens(prompts[0]) + 256) * FRONTIER_PER_TOKEN)
    assert all(money((estimate_prompt_tokens(p) + 256) * FRONTIER_PER_TOKEN) == reserve for p in prompts)
    budget_usd = money(reserve * 5 + reserve / 2)  # room for exactly 5 in-flight reservations

    # 1s upstream latency keeps the first reservations in flight while the rest arrive
    gw = build_gateway(budgets={"mkt": budget_usd}, frontier_latency_ms=1000, frontier_timeout_s=5.0)

    # Record (spent + reserved) right after every successful reservation commit.
    committed: list[Decimal] = []
    original_reserve = gw.store.reserve

    def tracking_reserve(dept_id, amount):
        b = original_reserve(dept_id, amount)
        committed.append(b.spent_usd + b.reserved_usd)
        return b

    gw.store.reserve = tracking_reserve

    responses = await asyncio.gather(*(gw.chat(gw.key("mkt"), p) for p in prompts))
    codes = [r.status_code for r in responses]
    assert set(codes) <= {200, 429}, codes
    assert codes.count(200) >= 5, codes  # the budget really admits 5 concurrent calls
    assert codes.count(429) >= 1, codes  # ...and rejects the overflow
    for r in responses:
        if r.status_code == 429:
            assert r.json()["error"]["type"] == "budget_exceeded"

    # Invariant at every commit point: spent + reserved never exceeded the budget
    assert committed and max(committed) <= budget_usd
    final = gw.store.get_budget("mkt")
    assert final.reserved_usd == 0
    assert final.spent_usd <= budget_usd  # NEVER overspends
    # every 200 was billed exactly once (no unbilled model call)
    billed = sum(money(r.json()["modelport"]["mock_cost_usd"]) for r in responses if r.status_code == 200)
    assert money(billed) == final.spent_usd
    blocked = [r for r in gw.store.audit_rows() if r["event_type"] == "budget_blocked"]
    assert len(blocked) == codes.count(429)


def test_5b_store_reservation_is_atomic_under_20_threads(tmp_path):
    """Raw store contract: 20 OS threads released simultaneously by a barrier."""
    from app.gateway.store import SQLiteStore

    store = SQLiteStore(str(tmp_path / "race.sqlite3"))
    amount = Decimal("0.001")
    store.seed_demo({"fin": Decimal("0.0075")})  # fits exactly 7 reservations
    barrier = threading.Barrier(20)

    def worker(_):
        barrier.wait()
        try:
            store.reserve("fin", amount)
            return "ok"
        except BudgetExceeded:
            return "blocked"

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(worker, range(20)))

    assert results.count("ok") == 7
    assert results.count("blocked") == 13
    b = store.get_budget("fin")
    assert b.reserved_usd == Decimal("0.007")
    assert b.spent_usd + b.reserved_usd <= b.monthly_budget_usd


# ---------------------------------------------------------------------------
# 6. mock-frontier 503 -> single automatic fallback to mock-sllm
# ---------------------------------------------------------------------------
async def test_6_frontier_503_falls_back_to_sllm(build_gateway):
    gw = build_gateway()
    gw.frontier.force_503 = True
    r = await gw.chat(gw.key("mkt"), "장애 상황 고객 공지문 초안")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["modelport"]["fallback"] is True
    assert body["modelport"]["model_used"] == "sllm"
    assert body["modelport"]["fallback_reason"] == "http_503"
    assert r.headers["X-ModelPort-Fallback"] == "true"
    assert body["choices"][0]["message"]["content"].startswith("[mock-sllm]")

    # billed at the cheaper sLLM price, reservation released
    expected = money(body["usage"]["total_tokens"] * SLLM_PER_TOKEN)
    budget = gw.store.get_budget("mkt")
    assert budget.spent_usd == expected and budget.reserved_usd == 0
    row = gw.store.audit_rows()[-1]
    assert int(row["fallback"]) == 1 and row["model_used"] == "sllm"

    metrics = (await gw.client.get("/metrics")).text
    assert _metric_value(metrics, 'modelport_fallback_total{dept="mkt"}') == 1.0
    assert _metric_value(metrics, 'modelport_upstream_requests_total{model="frontier",outcome="http_503"}') == 1.0

    # fallback answers are not cached under the frontier key
    gw.frontier.force_503 = False
    again = await gw.chat(gw.key("mkt"), "장애 상황 고객 공지문 초안")
    assert again.headers["X-ModelPort-Cache"] == "MISS"
    assert again.json()["modelport"]["model_used"] == "frontier"


async def test_6b_frontier_timeout_falls_back_once(build_gateway):
    gw = build_gateway(frontier_latency_ms=3000, frontier_timeout_s=0.3)
    r = await gw.chat(gw.key("dev"), "타임아웃 폴백 검증")
    assert r.status_code == 200
    assert r.json()["modelport"]["fallback"] is True
    assert r.json()["modelport"]["fallback_reason"] == "timeout"


async def test_6c_both_upstreams_down_502_and_reservation_released(build_gateway):
    gw = build_gateway()
    gw.frontier.force_503 = True
    gw.sllm.force_503 = True
    r = await gw.chat(gw.key("mkt"), "양쪽 모델 모두 장애")
    assert r.status_code == 502
    assert r.json()["error"]["attempts"] == ["frontier:http_503", "sllm:http_503"]  # exactly one retry
    budget = gw.store.get_budget("mkt")
    assert budget.reserved_usd == 0 and budget.spent_usd == 0
    assert gw.store.audit_rows()[-1]["event_type"] == "upstream_failed"


# ---------------------------------------------------------------------------
# 7. Redis down -> graceful degradation (200, cache bypassed)
# ---------------------------------------------------------------------------
async def test_7_redis_down_graceful_degradation(build_gateway):
    gw = build_gateway()
    gw.redis_server.connected = False  # unplug Redis

    r1 = await gw.chat(gw.key("fin"), "레디스 장애 중 요청")
    r2 = await gw.chat(gw.key("fin"), "레디스 장애 중 요청")
    for r in (r1, r2):
        assert r.status_code == 200, r.text
        assert r.headers["X-ModelPort-Cache"] == "BYPASS"
    assert gw.store.get_budget("fin").spent_usd > 0  # billed normally via PostgreSQL path

    metrics = (await gw.client.get("/metrics")).text
    assert _metric_value(metrics, "modelport_redis_errors_total") >= 2

    # liveness stays green, readiness reports the dependency
    assert (await gw.client.get("/healthz")).status_code == 200
    ready = await gw.client.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"]["redis"] == "down"

    gw.redis_server.connected = True  # recovery: cache works again
    assert (await gw.chat(gw.key("fin"), "레디스 장애 중 요청")).headers["X-ModelPort-Cache"] == "MISS"
    assert (await gw.chat(gw.key("fin"), "레디스 장애 중 요청")).headers["X-ModelPort-Cache"] == "HIT"


# ---------------------------------------------------------------------------
# 8. Key rotation -> old key 401 immediately, new key 200
# ---------------------------------------------------------------------------
async def test_8_key_rotation_old_401_new_200(build_gateway, caplog):
    caplog.set_level(logging.DEBUG)
    gw = build_gateway()
    old_key = gw.key("mkt")
    assert (await gw.chat(old_key, "로테이션 전 요청")).status_code == 200

    denied = await gw.client.post("/admin/keys/mkt/rotate")
    assert denied.status_code == 401
    rot = await gw.client.post("/admin/keys/mkt/rotate", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert rot.status_code == 200, rot.text
    assert rot.headers["Cache-Control"] == "no-store"
    new_key = rot.json()["api_key"]
    assert rot.json()["revoked_keys"] == 1 and new_key != old_key

    old = await gw.chat(old_key, "로테이션 후 구 키")
    assert old.status_code == 401
    assert (await gw.chat(new_key, "로테이션 후 신 키")).status_code == 200
    assert (await gw.chat(gw.key("dev"), "다른 부서 영향 없음")).status_code == 200
    assert new_key not in caplog.text  # new key is never logged
    assert any(r["event_type"] == "key_rotated" for r in gw.store.audit_rows())
    assert (await gw.client.post("/admin/keys/zzz/rotate",
                                 headers={"X-Admin-Key": TEST_ADMIN_KEY})).status_code == 404


# ---------------------------------------------------------------------------
# Extras: fail-closed DB, liveness independence, auth order, metrics, admin
# ---------------------------------------------------------------------------
async def test_db_down_fail_closed_503_and_no_model_call(build_gateway):
    gw = build_gateway()
    gw.store.simulate_outage = True
    r = await gw.chat(gw.key("mkt"), "DB 장애 시 요청")
    assert r.status_code == 503
    assert r.json()["error"]["type"] == "store_unavailable"
    metrics = (await gw.client.get("/metrics")).text
    assert "modelport_upstream_requests_total{" not in metrics  # never an unbilled model call
    assert (await gw.client.get("/healthz")).status_code == 200  # liveness independent of DB
    assert (await gw.client.get("/readyz")).status_code == 503


async def test_auth_runs_before_body_validation(build_gateway):
    gw = build_gateway()
    r = await gw.client.post("/v1/chat/completions", headers={"X-API-Key": "mp_demo_mkt_wrong"},
                             content=b"not-json")
    assert r.status_code == 401
    r = await gw.client.post("/v1/chat/completions", content=b"{}")
    assert r.status_code == 401
    r = await gw.client.post("/v1/chat/completions", headers={"X-API-Key": gw.key("mkt")},
                             json={"model": "gpt-x", "prompt": "hi"})
    assert r.status_code == 400
    metrics = (await gw.client.get("/metrics")).text
    assert _metric_value(metrics, "modelport_auth_failures_total") == 2.0


async def test_metrics_exposition_is_promql_compatible(build_gateway):
    gw = build_gateway()
    await gw.chat(gw.key("mkt"), "메트릭 노출 확인")
    text = (await gw.client.get("/metrics")).text
    assert 'http_requests_total{method="POST",path="/v1/chat/completions",status="200"} 1.0' in text
    assert any(
        line.startswith("http_request_duration_seconds_bucket{")
        and 'le="0.5"' in line and 'path="/v1/chat/completions"' in line
        for line in text.splitlines()
    )
    for name in (
        "modelport_cache_hits_total", "modelport_cache_misses_total", "modelport_pii_blocked_total",
        "modelport_budget_blocked_total", "modelport_fallback_total", "modelport_mock_cost_usd_total",
        "modelport_mock_saved_usd_total", "modelport_dept_budget_ratio", "modelport_auth_failures_total",
        "modelport_redis_errors_total",
    ):
        assert f"# TYPE {name.removesuffix('_total')}" in text, name
    assert 'modelport_dept_budget_ratio{dept="mkt"}' in text
    # unknown paths collapse into one label
    await gw.client.get("/wp-admin/../etc/passwd")
    assert 'path="other"' in (await gw.client.get("/metrics")).text


async def test_admin_summary_requires_key_and_reports(build_gateway):
    gw = build_gateway()
    await gw.chat(gw.key("mkt"), "요약 리포트")
    await gw.chat(gw.key("mkt"), "요약 리포트")
    await gw.chat(gw.key("mkt"), "전화 010-1111-2222")
    assert (await gw.client.get("/admin/summary")).status_code == 401
    assert (await gw.client.get("/admin/summary", headers={"X-Admin-Key": "wrong"})).status_code == 401
    r = await gw.client.get("/admin/summary", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert r.status_code == 200
    data = r.json()
    mkt = next(d for d in data["departments"] if d["dept_id"] == "mkt")
    assert mkt["requests_served"] == 2 and mkt["cache_hits"] == 1 and mkt["cache_hit_rate"] == 0.5
    assert mkt["pii_blocked"] == 1
    assert mkt["mock_saved_usd"] > 0 and 0 < mkt["budget_used_ratio"] < 1
    assert {d["dept_id"] for d in data["departments"]} == {"mkt", "dev", "fin", "hr"}


async def test_admin_disabled_without_admin_key(build_gateway):
    import httpx

    from app.gateway.main import create_app

    gw = build_gateway()
    settings = Settings(node_name="n", admin_key=None, store_backend="sqlite", cache_enabled=False)
    app = create_app(settings, store=gw.store, cache=None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
        assert (await c.get("/admin/summary", headers={"X-Admin-Key": ""})).status_code == 403
    await app.state.upstream.aclose()


async def test_console_served_with_strict_csp(build_gateway):
    gw = build_gateway()
    r = await gw.client.get("/")
    assert r.status_code == 200 and "ModelPort" in r.text
    csp = r.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
