"""Mock LLM server tests (mock-frontier / mock-sllm)."""

from __future__ import annotations

import httpx
import pytest

from app.mock_llm.main import MockState, create_app

pytestmark = pytest.mark.anyio


def _client(state: MockState, token: str = "") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state, fault_token=token)),
                             base_url="http://mock")


async def test_generate_is_deterministic_and_never_echoes_prompt():
    state = MockState("mock-frontier", base_latency_ms=0, jitter_ms=0)
    async with _client(state) as c:
        assert (await c.get("/healthz")).json() == {"status": "ok", "model": "mock-frontier"}
        prompt = "비공개 사내 문서 요약 요청"
        a = (await c.post("/generate", json={"prompt": prompt, "max_tokens": 256})).json()
        b = (await c.post("/generate", json={"prompt": prompt, "max_tokens": 256})).json()
        assert a["completion"] == b["completion"]
        assert prompt not in a["completion"]
        assert a["completion_tokens"] <= 256 and a["prompt_tokens"] >= 1
        capped = (await c.post("/generate", json={"prompt": prompt, "max_tokens": 5})).json()
        assert capped["completion_tokens"] == 5


async def test_runtime_fault_injection_toggle():
    state = MockState("mock-frontier", base_latency_ms=0, jitter_ms=0)
    async with _client(state) as c:
        assert (await c.post("/admin/fault", json={"force_503": True})).json()["force_503"] is True
        assert (await c.post("/generate", json={"prompt": "x"})).status_code == 503
        r = await c.post("/admin/fault", json={"force_503": False, "latency_ms": 10})
        assert r.json()["base_latency_ms"] == 10
        ok = await c.post("/generate", json={"prompt": "x"})
        assert ok.status_code == 200 and ok.json()["latency_ms"] >= 9
        metrics = (await c.get("/metrics")).text
        assert 'mock_llm_requests_total{model="mock-frontier",status="503"} 1.0' in metrics


async def test_fault_endpoint_can_require_token():
    state = MockState("mock-sllm", base_latency_ms=0, jitter_ms=0, unit_price_per_1m=0.4)
    async with _client(state, token="fault-demo-token") as c:
        assert (await c.post("/admin/fault", json={"force_503": True})).status_code == 401
        r = await c.post("/admin/fault", json={"force_503": True}, headers={"X-Fault-Token": "fault-demo-token"})
        assert r.status_code == 200 and state.force_503 is True


async def test_fail_rate_one_always_503():
    state = MockState("mock-frontier", base_latency_ms=0, jitter_ms=0, fail_rate=1.0)
    async with _client(state) as c:
        assert (await c.post("/generate", json={"prompt": "x"})).status_code == 503
