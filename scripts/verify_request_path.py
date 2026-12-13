"""Local demonstration of an employee app calling Suya AI Desk over HTTP.

No external service, subscription, administrator credentials or persistent state.
Observe actual calls at both model endpoints, independently of the UI counters.
"""

from __future__ import annotations

import logging
import secrets
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import httpx
from prometheus_client.parser import text_string_to_metric_families

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from app.mock_llm.main import MockState
from scripts.run_live_local import _LocalTTLRedisClient, _demo_model, _loopback_server


def model_calls(client: httpx.Client, address: str) -> int:
    metrics = client.get(address + "/metrics").raise_for_status().text
    return int(sum(
        sample.value
        for family in text_string_to_metric_families(metrics)
        for sample in family.samples
        if sample.name == "mock_llm_requests_total"
    ))


def verify() -> None:
    logging.basicConfig(level=logging.WARNING)
    token = secrets.token_urlsafe(24)
    with (
        tempfile.TemporaryDirectory(prefix="suya-verify-") as temp,
        _demo_model(MockState(base_latency_ms=20, jitter_ms=0), token) as primary,
        _demo_model(MockState(model_name="mock-sllm", unit_price_per_1m=0.40), token) as secondary,
        httpx.Client(trust_env=False, timeout=8) as client,
    ):
        db = SQLiteStore(str(Path(temp) / "example.sqlite3"))
        # Only this verification uses a smaller test budget to force one refusal.
        db.seed_demo({"hr": Decimal("0.000001")})
        settings = Settings(
            store_backend="sqlite", upstream_mode="mock", agent_model="deterministic",
            admin_key=secrets.token_urlsafe(24),
            mock_frontier_url=primary, mock_sllm_url=secondary, mock_fault_token=token,
            soft_budget_downgrade=False,
        )
        gateway = create_app(
            settings=settings, store=db, cache=RedisCache(_LocalTTLRedisClient()),
            upstream_transport=httpx.AsyncHTTPTransport(trust_env=False),
        )
        same = "팀 주간 회의 안내문을 요약해 줘."
        cases = [
            ("mkt", same, "first", 200, "MISS", 1),
            ("mkt", same, "repeat", 200, "HIT", 0),
            ("mkt", "메일 수신자 example@example.org", "privacy", 422, "pii_detected", 0),
            ("dev", same, "other_team", 200, "MISS", 1),
            ("hr", same, "budget", 429, "budget_exceeded", 0),
        ]
        with _loopback_server(gateway, "request path") as desk:
            print("Local HTTP client -> Suya AI Desk -> two mock model servers")
            print("Synthetic prices only. HR budget for this isolated test: USD 0.000001.")
            counts = (model_calls(client, primary), model_calls(client, secondary))
            assert counts == (0, 0)
            for dept, prompt, kind, status, expected, calls in cases:
                headers = {"Authorization": "Bearer " + demo_key(dept)}
                response = client.post(
                    desk + "/v1/chat/completions", headers=headers,
                    json={"model": "frontier", "messages": [{"role": "user", "content": prompt}]},
                )
                observed = (model_calls(client, primary), model_calls(client, secondary))
                increment = sum(observed) - sum(counts)
                assert (response.status_code, increment) == (status, calls), kind
                outcome = (response.headers["x-modelport-cache"] if status == 200
                           else response.json()["error"]["type"])
                assert outcome == expected, kind
                cost = Decimal(response.headers.get("x-modelport-cost-usd", "0"))
                assert (cost > 0) == (calls == 1)
                print(f"{kind:12} team={dept:3} HTTP {status} {outcome:16} model_calls={increment} USD={cost:.6f}")
                counts = observed
            assert counts == (2, 0)
            usage = client.get(
                desk + "/v1/usage/month", headers={"X-API-Key": demo_key("mkt")}
            ).raise_for_status().json()
            row, = usage["departments"]
            assert row["dept_id"] == "mkt"
            assert (row["requests_served"], row["cache_hits"], row["pii_blocked"]) == (2, 1, 1)
            assert row["reuse_estimate_usd"] == row["spent_usd"] > 0
            print("PASS: 5 requests, 2 primary calls, 0 secondary calls.")
            print("Marketing view: 2 answers (1 reused), 1 privacy block, 1 paid mock call.")


if __name__ == "__main__":
    verify()
