"""Unit tests for PydanticAI HITL AIOps SRE Agent, Self-Service Usage API & Live Multi-Vendor Adapter.

All unit tests run deterministically with 0 external API keys and $0 cost:
- PydanticAI Agent runs its real `Agent` + `@agent.tool(requires_approval=True)` +
  `DeferredToolRequests` + `DeferredToolResults` + `UsageLimits` loop via `FunctionModel`.
- OpenAI/Anthropic upstream adapters are tested against an in-process `httpx.MockTransport`.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key, hash_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from tests.conftest import TEST_ADMIN_KEY
from tests.fakes import FakeRedis, FakeServer


@pytest.mark.anyio
async def test_self_service_usage_me_and_openai_bearer_auth(build_gateway):
    gw = build_gateway()

    # OpenAI SDK style Authorization: Bearer works identically to X-API-Key
    r_chat = await gw.client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {gw.key('mkt')}"},
        json={"model": "frontier", "messages": [{"role": "user", "content": "사내 보안 점검 체크리스트"}]},
    )
    assert r_chat.status_code == 200

    # /v1/usage/me returns ONLY the caller's own department usage (no admin key needed!)
    r_me = await gw.client.get("/v1/usage/me", headers={"Authorization": f"Bearer {gw.key('mkt')}"})
    assert r_me.status_code == 200
    data = r_me.json()
    assert data["dept_id"] == "mkt"
    assert data["requests_served"] == 1
    assert data["total_tokens"] > 0
    assert data["spent_usd"] > 0
    assert data["remaining_usd"] < data["monthly_budget_usd"]
    assert len(data["recent_events"]) == 1
    # Zero raw prompts ever returned in recent_events
    assert "prompt" not in data["recent_events"][0]

    # /v1/models OpenAI-compatible catalog
    r_models = await gw.client.get("/v1/models")
    assert r_models.status_code == 200
    ids = [m["id"] for m in r_models.json()["data"]]
    assert ids == ["frontier", "sllm"]


@pytest.mark.anyio
async def test_pydantic_ai_agent_read_only_diagnosis(build_gateway):
    gw = build_gateway()
    r = await gw.client.post(
        "/admin/agent/diagnose",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"question": "전사 클러스터와 팀별 예산 상태를 종합 진단해줘"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["harness"] == "pydantic-ai"
    assert body["status"] == "completed"
    called = [t["tool"] for t in body["tools_called"]]
    assert "inspect_cluster_health" in called
    assert "inspect_finops_ledger" in called
    assert "inspect_security_signals" in called
    assert body["usage"]["tool_calls"] >= 3
    assert body["usage"]["requests"] <= body["usage"]["limits"]["request_limit"]
    assert "PydanticAI SRE" in body["diagnosis"]


@pytest.mark.anyio
async def test_pydantic_ai_hitl_approval_pause_and_approve_reaps_reservation(tmp_path):
    now = [datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)]
    db_path = tmp_path / "hitl_approve.sqlite3"
    store = SQLiteStore(str(db_path), clock=lambda: now[0])
    store.seed_demo(budgets={"hr": Decimal("0.01")})

    # Create a crash-orphaned expired reservation on hr
    store.reserve("hr", Decimal("0.008"), request_id="orphan-hitl-1", ttl_s=10)
    now[0] += timedelta(seconds=20)
    assert store.get_budget("hr").reserved_usd == Decimal("0.008")

    settings = Settings(
        node_name="edge-hitl",
        admin_key=TEST_ADMIN_KEY,
        store_backend="sqlite",
        sqlite_path=str(db_path),
        cache_enabled=True,
        agent_model="deterministic",
    )
    app = create_app(settings, store=store, cache=RedisCache(FakeRedis(FakeServer()), breaker_s=0))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as client:
        # 1) Diagnose -> PydanticAI MUST pause on reap_expired_reservations (requires_approval=True)
        r1 = await client.post(
            "/admin/agent/diagnose",
            headers={"X-Admin-Key": TEST_ADMIN_KEY},
            json={"question": "인사팀 예산 점유 이상을 점검해줘"},
        )
        assert r1.status_code == 200, r1.text
        b1 = r1.json()
        assert b1["status"] == "awaiting_approval"
        assert b1["harness"] == "pydantic-ai"
        assert len(b1["pending_approvals"]) == 1
        pending = b1["pending_approvals"][0]
        assert pending["tool_name"] == "reap_expired_reservations"
        # CRITICAL: Reservation MUST NOT be reaped yet before operator approval!
        assert store.get_budget("hr").reserved_usd == Decimal("0.008")

        # 2) Operator approves -> PydanticAI resumes via DeferredToolResults and executes reap!
        r2 = await client.post(
            f"/admin/agent/runs/{b1['run_id']}/decide",
            headers={"X-Admin-Key": TEST_ADMIN_KEY},
            json={"approvals": {pending["tool_call_id"]: True}},
        )
        assert r2.status_code == 200, r2.text
        b2 = r2.json()
        assert b2["status"] == "completed"
        assert b2["actions_executed"][0]["total_reaped"] == 1
        assert store.get_budget("hr").reserved_usd == Decimal("0")
    await app.state.upstream.aclose()


@pytest.mark.anyio
async def test_pydantic_ai_hitl_reject_prevents_key_rotation(build_gateway):
    gw = build_gateway()
    orig_hash = hash_key(gw.key("mkt"))

    r1 = await gw.client.post(
        "/admin/agent/diagnose",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"question": "마케팅팀(mkt) 키 유출 의심 — 키 교체 점검해줘"},
    )
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["status"] == "awaiting_approval"
    pending = b1["pending_approvals"][0]
    assert pending["tool_name"] == "rotate_compromised_api_key"
    assert pending["args"]["dept_id"] == "mkt"

    # Operator REJECTS the key rotation -> key MUST remain active!
    r2 = await gw.client.post(
        f"/admin/agent/runs/{b1['run_id']}/decide",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"approvals": {pending["tool_call_id"]: False}},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["status"] == "completed"
    assert b2["actions_executed"] == []
    assert gw.store.authenticate(orig_hash) == "mkt"


@pytest.mark.anyio
async def test_live_multi_vendor_openai_to_anthropic_failover_and_genai_prices(tmp_path):
    """Verify real OpenAI -> Anthropic Claude cross-vendor failover + genai-prices costing via MockTransport."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "api.openai.com" in str(request.url):
            # First call succeeds; second call returns 503 to trigger Anthropic failover
            if len(calls) == 1:
                return httpx.Response(
                    200,
                    json={
                        "id": "chatcmpl-oa-1",
                        "model": "gpt-4o-mini",
                        "choices": [{"message": {"role": "assistant", "content": "OpenAI 실응답 완료"}}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 15},
                    },
                )
            return httpx.Response(503, json={"error": "openai overloaded"})
        if "api.anthropic.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "id": "msg-anth-1",
                    "model": "claude-haiku-5-5",
                    "content": [{"type": "text", "text": "Anthropic Claude 백업 실응답 완료"}],
                    "usage": {"input_tokens": 20, "output_tokens": 18},
                },
            )
        return httpx.Response(404)

    db_path = tmp_path / "live_adapter.sqlite3"
    store = SQLiteStore(str(db_path))
    store.seed_demo()
    settings = Settings(
        node_name="edge-live",
        admin_key=TEST_ADMIN_KEY,
        store_backend="sqlite",
        sqlite_path=str(db_path),
        cache_enabled=True,
        upstream_mode="live",
        openai_api_key="sk-test-synthetic-openai-key",
        openai_model="gpt-4o-mini",
        anthropic_api_key="sk-ant-test-synthetic-key",
        anthropic_model="claude-haiku-5-5",
        frontier_timeout_s=5.0,
        sllm_timeout_s=5.0,
    )
    app = create_app(
        settings,
        store=store,
        cache=RedisCache(FakeRedis(FakeServer()), breaker_s=0),
        upstream_transport=httpx.MockTransport(handler),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as client:
        # 1) Normal live OpenAI call
        r1 = await client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": demo_key("mkt")},
            json={"model": "frontier", "prompt": "클라우드 비용 절감 팁"},
        )
        assert r1.status_code == 200, r1.text
        b1 = r1.json()
        assert b1["choices"][0]["message"]["content"] == "OpenAI 실응답 완료"
        assert b1["modelport"]["upstream"] == "gpt-4o-mini"
        assert b1["modelport"]["mock_cost_usd"] > 0

        # 2) OpenAI 503 -> automatic cross-vendor failover to Anthropic Claude!
        r2 = await client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": demo_key("mkt")},
            json={"model": "frontier", "prompt": "다른 질문으로 크로스벤더 폴백 검증"},
        )
        assert r2.status_code == 200, r2.text
        b2 = r2.json()
        assert r2.headers.get("X-ModelPort-Fallback") == "true"
        assert b2["choices"][0]["message"]["content"] == "Anthropic Claude 백업 실응답 완료"
        assert b2["modelport"]["upstream"] == "claude-haiku-5-5"
        assert b2["modelport"]["model_used"] == "sllm"
    await app.state.upstream.aclose()


@pytest.mark.anyio
async def test_live_openai_gpt6_uses_max_completion_tokens_and_low_reasoning_effort(tmp_path):
    """GPT-6 reasoning series must send max_completion_tokens (>=512) + reasoning_effort=low, never max_tokens."""
    captured_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-gpt6-1",
                "model": "gpt-6.2-sol",
                "choices": [{"message": {"role": "assistant", "content": "GPT-6.2-sol 정상 응답"}}],
                "usage": {"prompt_tokens": 18, "completion_tokens": 12},
            },
        )

    db_path = tmp_path / "gpt6_adapter.sqlite3"
    store = SQLiteStore(str(db_path))
    store.seed_demo()
    settings = Settings(
        node_name="edge-gpt6",
        admin_key=TEST_ADMIN_KEY,
        store_backend="sqlite",
        sqlite_path=str(db_path),
        cache_enabled=True,
        upstream_mode="live",
        openai_api_key="sk-test-synthetic-openai-key",
        openai_model="gpt-6.2-sol",
        frontier_timeout_s=5.0,
    )
    app = create_app(
        settings,
        store=store,
        cache=RedisCache(FakeRedis(FakeServer()), breaker_s=0),
        upstream_transport=httpx.MockTransport(handler),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as client:
        r = await client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": demo_key("dev")},
            json={"model": "frontier", "prompt": "GPT-6 파라미터 테스트", "max_tokens": 256},
        )
        assert r.status_code == 200, r.text
        assert r.json()["modelport"]["upstream"] == "gpt-6.2-sol"
        assert len(captured_payloads) == 1
        sent = captured_payloads[0]
        assert sent["model"] == "gpt-6.2-sol"
        assert "max_tokens" not in sent
        assert sent["max_completion_tokens"] >= 512
        assert sent["reasoning_effort"] == "low"
    await app.state.upstream.aclose()


def test_agent_resolves_openai_responses_model_for_gpt6_series():
    """PydanticAI must select OpenAIResponsesModel + low reasoning effort for GPT-6 tool calling."""
    from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel

    from app.gateway.agent import SREAgentController

    ctrl_gpt6 = SREAgentController(
        Settings(
            agent_model="auto",
            openai_api_key="sk-test-synthetic-openai-key",
            openai_model="gpt-6.2-sol",
        )
    )
    model6, settings6, label6 = ctrl_gpt6._resolve_model()
    assert isinstance(model6, OpenAIResponsesModel)
    assert label6 == "openai-responses:gpt-6.2-sol"
    assert settings6 is not None and settings6.get("openai_reasoning_effort") == "low"

    ctrl_legacy = SREAgentController(
        Settings(
            agent_model="openai:gpt-4o-mini",
            openai_api_key="sk-test-synthetic-openai-key",
            openai_model="gpt-4o-mini",
        )
    )
    model4, settings4, label4 = ctrl_legacy._resolve_model()
    assert isinstance(model4, OpenAIChatModel)
    assert label4 == "openai:gpt-4o-mini"
    assert settings4 is None


@pytest.mark.anyio
async def test_openai_sse_streaming_enforces_guardrails_redaction_and_cache_hit(build_gateway):
    """stream=true must emit spec-compliant OpenAI SSE chunks AFTER PII guardrail, redaction & caching."""
    gw = build_gateway()

    # 1) Input PII must still be blocked with 422 BEFORE streaming starts
    r_pii = await gw.client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {gw.key('mkt')}"},
        json={"model": "frontier", "stream": True, "messages": [{"role": "user", "content": "고객 연락처 010-1234-5678"}]},
    )
    assert r_pii.status_code == 422

    # 2) Normal stream=true call -> text/event-stream with chat.completion.chunk + [DONE]
    req_body = {"model": "frontier", "stream": True, "messages": [{"role": "user", "content": "스트리밍 캐시 검증 질문"}]}
    r1 = await gw.client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {gw.key('mkt')}"},
        json=req_body,
    )
    assert r1.status_code == 200
    assert r1.headers["content-type"].startswith("text/event-stream")
    assert r1.headers["X-ModelPort-Cache"] == "MISS"
    assert r1.headers.get("X-Accel-Buffering") == "no"
    events = [line[6:] for line in r1.text.splitlines() if line.startswith("data: ")]
    assert events[-1] == "[DONE]"
    parsed = [json.loads(e) for e in events[:-1]]
    assert all(p["object"] == "chat.completion.chunk" for p in parsed)
    reconstructed = "".join(p["choices"][0]["delta"].get("content", "") for p in parsed)
    assert len(reconstructed) > 0
    assert parsed[-1]["choices"][0]["finish_reason"] == "stop"
    assert parsed[-1]["modelport"]["cache"] == "MISS"

    # 3) Second identical stream=true request -> Cache HIT $0 still streamed cleanly!
    r2 = await gw.client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {gw.key('mkt')}"},
        json=req_body,
    )
    assert r2.status_code == 200
    assert r2.headers["content-type"].startswith("text/event-stream")
    assert r2.headers["X-ModelPort-Cache"] == "HIT"
    assert float(r2.headers["X-ModelPort-Cost-USD"]) == 0.0
    events2 = [line[6:] for line in r2.text.splitlines() if line.startswith("data: ")]
    assert events2[-1] == "[DONE]"
    reconstructed2 = "".join(json.loads(e)["choices"][0]["delta"].get("content", "") for e in events2[:-1])
    assert reconstructed2 == reconstructed


@pytest.mark.anyio
async def test_monthly_view_is_scoped_and_has_no_raw_questions(build_gateway):
    gw = build_gateway()
    url = "/v1/usage/month"
    one = {"X-API-Key": gw.key("mkt")}
    assert (await gw.client.get(url)).status_code == 401
    assert (await gw.client.get(url, headers={"X-Admin-Key": "not-authorized"})).status_code == 401
    prompt = "발표 결과를 세 줄로 정리해 주세요"
    for dept in ("mkt", "mkt", "dev"):
        resp = await gw.client.post(
            "/v1/chat/completions", headers={"X-API-Key": gw.key(dept)},
            json={"model": "frontier", "prompt": prompt},
        )
        assert resp.status_code == 200
    resp = await gw.client.post(
        "/v1/chat/completions", headers=one,
        json={"model": "frontier", "prompt": "사용자 test@example.com에게 알려 줘"},
    )
    assert resp.status_code == 422
    report = await gw.client.get(url + "?dept_id=dev&scope=fleet", headers=one)
    assert report.status_code == 200 and report.headers["cache-control"] == "no-store"
    assert prompt not in report.text and "test@example.com" not in report.text
    assert report.json()["scope"] == "mkt" and report.json()["timezone"] == "UTC"
    mkt, = report.json()["departments"]
    assert (mkt["dept_id"], mkt["requests_served"], mkt["cache_hits"], mkt["pii_blocked"]) == ("mkt", 2, 1, 1)
    assert mkt["reuse_estimate_usd"] == mkt["spent_usd"] > 0
    assert mkt["model_estimate_usd"] == 0
    all_teams = await gw.client.get(url, headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert all_teams.json()["scope"] == "fleet"
    teams = {d["dept_id"]: d for d in all_teams.json()["departments"]}
    assert set(teams) == {"dev", "fin", "mkt", "hr"}
    assert teams["dev"]["requests_served"] == 1 and teams["dev"]["cache_hits"] == 0
    assert teams["fin"]["average_response_ms"] is None
    gw.store.simulate_outage = True
    try:
        failed = await gw.client.get(url, headers={"X-Admin-Key": TEST_ADMIN_KEY})
        assert failed.status_code == 503 and "departments" not in failed.json()
    finally:
        gw.store.simulate_outage = False


def test_monthly_dashboard_uses_both_utc_boundaries_and_ignores_stale_spend(tmp_path):
    from app.gateway.store import AuditRecord

    asof = datetime(2026, 12, 20, tzinfo=timezone.utc)
    store = SQLiteStore(str(tmp_path / "monthly.sqlite3"), clock=lambda: asof)
    store.seed_demo()
    cases = [
        ("2026-11-30 23:59:59", "completion", 900, "0.02"),
        ("2026-12-01 00:00:00", "completion", 120, "0.003"),
        ("2026-12-08 12:00:00", "budget_blocked", 12, "0"),
        ("2026-12-08 12:00:01", "pii_blocked", 3, "0"),
        ("2026-12-08 12:00:02", "upstream_failed", 1900, "0"),
        ("2026-12-31 23:59:59", "cache_hit", 10, "0.004"),
        ("2027-01-01 00:00:00", "completion", 800, "0.06"),
    ]
    for i, (ts, kind, delay, saving) in enumerate(cases):
        audit = AuditRecord(f"month-{i}", "fin", kind, 200, latency_ms=delay,
                            saved_usd=Decimal(saving), fallback=kind == "completion")
        store.insert_audit(audit)
        with store._tx() as conn:
            conn.execute("UPDATE audit_logs SET ts=? WHERE request_id=?", (ts, audit.request_id))
    with store._tx() as conn:
        conn.execute("UPDATE departments SET budget_month='2026-11', spent_usd='2', "
                     "reserved_usd='0.1' WHERE dept_id='fin'")
    result = store.monthly_usage("fin")
    assert result["month"] == "2026-12"
    row, = result["departments"]
    assert row["requests_served"] == 2 and row["cache_hits"] == 1
    assert row["fallbacks"] == row["pii_blocked"] == row["budget_blocked"] == row["upstream_failed"] == 1
    assert row["average_response_ms"] == 65
    assert row["reuse_estimate_usd"] == 0.004 and row["model_estimate_usd"] == 0.003
    assert row["spent_usd"] == row["reserved_usd"] == row["budget_used_ratio"] == 0
    assert row["remaining_usd"] == row["monthly_budget_usd"]
    with store._tx(write=False) as conn:
        assert conn.execute("SELECT budget_month FROM departments WHERE dept_id='fin'").fetchone()[0] == "2026-11"
    asof = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert store.monthly_usage("fin")["departments"][0]["average_response_ms"] == 800
