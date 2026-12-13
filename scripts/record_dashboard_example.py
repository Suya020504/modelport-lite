"""Reproduce the read-only example on the mock dashboard with local HTTP traffic.

Run from the repository root. No cloud, production data, persisted history or
live credentials are used. Repeated prompts are intentional and stay local.
"""
from __future__ import annotations

import json
import logging
import secrets
import sys
import tempfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from app.mock_llm.main import MockState
from scripts.run_live_local import _LocalTTLRedisClient, _demo_model, _loopback_server


def run() -> dict:
    logging.basicConfig(level=logging.WARNING)
    token = secrets.token_urlsafe(24)
    admin = secrets.token_urlsafe(24)
    with (
        tempfile.TemporaryDirectory(prefix="suya-example-") as tmp,
        _demo_model(MockState(base_latency_ms=12, jitter_ms=0), token) as primary,
        _demo_model(MockState("mock-sllm", base_latency_ms=8, jitter_ms=0, unit_price_per_1m=0.40), token) as small,
        httpx.Client(trust_env=False, timeout=10) as client,
    ):
        db = SQLiteStore(str(Path(tmp) / "sample.sqlite3"))
        db.seed_demo()
        app = create_app(
            settings=Settings(
                node_name="example", store_backend="sqlite", upstream_mode="mock",
                agent_model="deterministic", soft_budget_downgrade=False,
                mock_frontier_url=primary, mock_sllm_url=small, mock_fault_token=token, admin_key=admin,
            ),
            store=db, cache=RedisCache(_LocalTTLRedisClient()),
            upstream_transport=httpx.AsyncHTTPTransport(trust_env=False),
        )
        # New questions, repeated questions, synthetic email examples. The last
        # group exercises the lower HR ceiling. No refusals are forced in code.
        plan = {
            "mkt": (31, 13, 3, "분기별 행사 안내를 세 줄로 정리해 줘."),
            "dev": (42, 18, 1, "서비스 배포 전 확인 사항과 이전 버전으로 복구하는 순서를 적어 줘."),
            "fin": (12, 8, 2, "부서별 월간 예산 검토 회의의 순서를 정리해 줘."),
            "hr": (24, 6, 1, "신입 사원 교육 일정, 준비물과 참석 방법을 간결한 공지문으로 작성해 줘. " * 7),
        }
        submitted = 0
        with _loopback_server(app, "example") as desk:
            for team, (new, repeat, private, text) in plan.items():
                prompts = [f"{text} 안내문 {i + 1}번" for i in range(new)]
                examples = prompts + prompts[:repeat] + ["수신자 example@example.org"] * private
                for prompt in examples:
                    response = client.post(
                        desk + "/v1/chat/completions", headers={"X-API-Key": demo_key(team)},
                        json={"model": "frontier", "prompt": prompt},
                    )
                    assert response.status_code in (200, 422, 429)
                    submitted += 1
            result = client.get(
                desk + "/v1/usage/month", headers={"X-Admin-Key": admin},
            ).raise_for_status().json()
            rows = result["departments"]
            assert set(row["dept_id"] for row in rows) == set(plan)
            assert sum(row["requests_served"] + row["budget_blocked"] + row["pii_blocked"]
                       for row in rows) == submitted
            for row in rows:
                row.pop("average_response_ms")  # Timing varies by machine.
                assert 0 <= row["spent_usd"] <= row["monthly_budget_usd"]
                assert row["reserved_usd"] == 0
            return {"submitted": submitted, "departments": rows}


if __name__ == "__main__":
    actual = run()
    if "--check" in sys.argv:
        source = (ROOT / "app/gateway/static/console.html").read_text(encoding="utf8")
        sample = source.split("var recordedExample = ", 1)[1].split(";\n", 1)[0]
        assert json.loads(sample) == actual
        print(f"Dashboard example verified: {actual['submitted']} local requests across four teams.")
    else:
        print(json.dumps(actual, ensure_ascii=False, indent=2))
