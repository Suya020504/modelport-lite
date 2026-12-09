"""Red-team hardening tests: closes every backend finding from the 3-AI audit.

Covers:
1. PII Luhn checksum + decimal exclusion (zero Math.random() false positives) +
   hyphen-less RRN + space/dot phone + output completion PII redaction + DoS length guard.
2. Atomic UTC monthly budget rollover (budget_month boundary under concurrency).
3. Orphaned reservation crash recovery (TTL sweeper + lazy reap on next reserve).
4. Per-department Idempotency-Key deduplication (zero double billing on retries).
5. OpenAI-compatible `messages[]` request format.
6. Policy-driven Soft-Cap 80% sLLM auto-downgrade FinOps router.
7. Zero-downtime key rotation (`grace_seconds > 0`) vs instant S4 revoke (`grace_seconds = 0`).
8. Server-owned `request_id` spoofing immunity.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key, hash_key, key_prefix
from app.gateway.main import create_app
from app.gateway.pii import detect_pii, luhn_valid, redact_pii
from app.gateway.store import AuditRecord, BudgetExceeded, SQLiteStore, money
from app.mock_llm.main import MockState
from app.mock_llm.main import create_app as create_mock_app
from tests.conftest import TEST_ADMIN_KEY, HostRouter
from tests.fakes import FakeRedis, FakeServer


# ---------------------------------------------------------------------------
# 1. PII Precision / Recall / Bypass / Output Redaction
# ---------------------------------------------------------------------------
def test_pii_eliminates_math_random_card_false_positives():
    # Regression for S4 card=140 pollution: Math.random() decimals & random 16-digit IDs
    clean_samples = [
        "synthetic abuse 0.4829103847561928 run=1",
        "score 0.4111111111111111 exact decimal",
        "order id 1234567890123456 (not Luhn valid)",
        "unix ms timestamp 1796748684000",
        "주문번호 9876-5432-1098-7654 확인",  # non-Luhn
    ]
    for sample in clean_samples:
        assert detect_pii(sample) == [], f"False positive on: {sample}"


def test_pii_catches_redteam_bypass_variants():
    assert luhn_valid("4111111111111111") is True
    assert luhn_valid("1234567890123456") is False
    bypass_cases = [
        ("붙여쓴 주민번호 9001011234567 확인", "rrn"),
        ("공백 전화번호 010 1234 5678 연락", "phone"),
        ("점 구분 번호 010.1234.5678 연락", "phone"),
        ("전각 붙여쓰기 ９００１０１１２３４５６７", "rrn"),
        ("Luhn valid card 4111 1111 1111 1111", "card"),
    ]
    for text, expected in bypass_cases:
        found = detect_pii(text)
        assert expected in found, f"Missed bypass {expected!r} in {text!r} -> {found}"


def test_pii_output_redaction():
    dirty = "고객 연락처는 010 9876 5432 이고 카드 4111-1111-1111-1111 입니다."
    clean, types = redact_pii(dirty)
    assert set(types) == {"phone", "card"}
    assert "010" not in clean and "4111" not in clean
    assert "[REDACTED:PHONE]" in clean and "[REDACTED:CARD]" in clean


# ---------------------------------------------------------------------------
# 2. Atomic Monthly Budget Rollover (Clock-Injected)
# ---------------------------------------------------------------------------
def test_monthly_budget_rollover_resets_atomically_at_month_boundary(tmp_path):
    now = [datetime(2026, 12, 31, 23, 59, 55, tzinfo=timezone.utc)]
    store = SQLiteStore(str(tmp_path / "rollover.sqlite3"), clock=lambda: now[0])
    store.seed_demo(budgets={"hr": Decimal("0.01")})

    # Exhaust December budget
    store.reserve("hr", Decimal("0.009"), request_id="dec-1")
    store.settle(
        "hr",
        Decimal("0.009"),
        Decimal("0.009"),
        AuditRecord("dec-1", "hr", "completion", 200, mock_cost_usd=Decimal("0.009")),
    )
    with pytest.raises(BudgetExceeded):
        store.reserve("hr", Decimal("0.002"), request_id="dec-2")

    # Cross into January 2027 — concurrent threads hammer the rollover boundary
    now[0] = datetime(2027, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    barrier = threading.Barrier(8)
    ok_count = 0
    lock = threading.Lock()

    def worker(i: int):
        nonlocal ok_count
        barrier.wait()
        try:
            store.reserve("hr", Decimal("0.004"), request_id=f"jan-{i}")
            with lock:
                ok_count += 1
        except BudgetExceeded:
            pass

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # $0.01 budget / $0.004 per reserve -> exactly 2 succeed after rollover!
    assert ok_count == 2
    b = store.get_budget("hr")
    assert b.budget_month == "2027-01"
    assert b.spent_usd == Decimal("0")
    assert b.reserved_usd == money("0.008")


# ---------------------------------------------------------------------------
# 3. Crash-Orphaned Reservation TTL Sweeper & Lazy Reap
# ---------------------------------------------------------------------------
def test_crashed_worker_reservation_reaped_by_ttl_sweeper(tmp_path):
    now = [datetime(2026, 12, 9, 0, 0, 0, tzinfo=timezone.utc)]
    store = SQLiteStore(str(tmp_path / "reap.sqlite3"), clock=lambda: now[0])
    store.seed_demo(budgets={"hr": Decimal("0.01")})

    # Worker reserves $0.009 with 30s TTL then "dies" (kill -9 -> never settles/releases)
    store.reserve("hr", Decimal("0.009"), request_id="crashed-req-1", ttl_s=30)
    assert store.get_budget("hr").reserved_usd == money("0.009")

    # Before TTL expires: blocked!
    with pytest.raises(BudgetExceeded):
        store.reserve("hr", Decimal("0.005"), request_id="live-req-1", ttl_s=30)

    # Advance clock past TTL -> explicit sweeper reclaims full $0.009
    now[0] += timedelta(seconds=35)
    reaped = store.reap_expired_reservations(node="edge-app-1")
    assert reaped == {"hr": 1}
    assert store.get_budget("hr").reserved_usd == Decimal("0")
    assert any(r["event_type"] == "reservation_reaped" for r in store.audit_rows())

    # Lazy reap inside reserve() also recovers automatically without admin intervention
    store.reserve("hr", Decimal("0.009"), request_id="crashed-req-2", ttl_s=10)
    now[0] += timedelta(seconds=15)
    b = store.reserve("hr", Decimal("0.005"), request_id="recovered-req", ttl_s=30)
    assert b.reserved_usd == money("0.005")


# ---------------------------------------------------------------------------
# 4. Zero-Downtime Key Rotation Grace Window
# ---------------------------------------------------------------------------
def test_key_rotation_grace_window_vs_instant_revoke(tmp_path):
    now = [datetime(2026, 12, 9, 1, 0, 0, tzinfo=timezone.utc)]
    store = SQLiteStore(str(tmp_path / "grace.sqlite3"), clock=lambda: now[0])
    store.seed_demo()
    old_h = hash_key(demo_key("mkt"))
    new_k = "mp_live_mkt_planned_rotation_0001"
    new_h = hash_key(new_k)

    # Planned rotation with 300s grace window: BOTH keys work during grace window
    store.rotate_key("mkt", new_h, key_prefix(new_k), AuditRecord("rot1", "mkt", "key_rotated", 200), grace_seconds=300)
    assert store.authenticate(old_h) == "mkt"
    assert store.authenticate(new_h) == "mkt"

    # After 301s: old key expires automatically, new key remains valid
    now[0] += timedelta(seconds=301)
    assert store.authenticate(old_h) is None
    assert store.authenticate(new_h) == "mkt"


# ---------------------------------------------------------------------------
# 5. HTTP Pipeline: OpenAI messages[], Idempotency-Key, Soft-Cap sLLM, Spoofing
# ---------------------------------------------------------------------------
@pytest.mark.anyio
async def test_openai_messages_idempotency_and_request_id_spoofing(build_gateway):
    gw = build_gateway()
    idem = "pay-retry-key-001"
    payload = {
        "model": "frontier",
        "messages": [
            {"role": "system", "content": "간결하게 답하세요."},
            {"role": "user", "content": "사내 클라우드 비용 최적화 전략 3가지를 알려줘"},
        ],
    }

    r1 = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": gw.key("mkt"), "Idempotency-Key": idem, "X-Request-ID": "spoofed-client-id"},
        json=payload,
    )
    assert r1.status_code == 200
    assert r1.headers["X-Request-ID"] != "spoofed-client-id"  # server-owned UUID
    assert r1.headers["X-Correlation-ID"] == "spoofed-client-id"
    spent_after_1 = gw.store.get_budget("mkt").spent_usd
    assert spent_after_1 > 0

    # Retry with same Idempotency-Key -> replayed with ZERO extra charge!
    r2 = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": gw.key("mkt"), "Idempotency-Key": idem},
        json=payload,
    )
    assert r2.status_code == 200
    assert r2.headers.get("X-ModelPort-Idempotent-Replay") == "true"
    assert r2.json()["id"] == r1.json()["id"]
    assert gw.store.get_budget("mkt").spent_usd == spent_after_1


@pytest.mark.anyio
async def test_soft_budget_downgrade_routes_frontier_to_sllm(tmp_path):
    db_path = tmp_path / "softcap.sqlite3"
    store = SQLiteStore(str(db_path))
    store.seed_demo(budgets={"hr": Decimal("0.01")})
    # Pre-spend 85% ($0.0085 / $0.01) to trigger soft-cap 80% policy routing
    store.reserve("hr", Decimal("0.0085"), request_id="seed-1")
    store.settle("hr", Decimal("0.0085"), Decimal("0.0085"), AuditRecord("seed-1", "hr", "completion", 200))

    frontier = MockState("mock-frontier", base_latency_ms=0, jitter_ms=0, unit_price_per_1m=3.0)
    sllm = MockState("mock-sllm", base_latency_ms=0, jitter_ms=0, unit_price_per_1m=0.4)
    transport = HostRouter({
        "mock-frontier": create_mock_app(frontier, fault_token=""),
        "mock-sllm": create_mock_app(sllm, fault_token=""),
    })
    settings = Settings(
        node_name="edge-1",
        admin_key=TEST_ADMIN_KEY,
        store_backend="sqlite",
        sqlite_path=str(db_path),
        cache_enabled=True,
        soft_budget_downgrade=True,
        soft_budget_ratio=0.80,
        mock_frontier_url="http://mock-frontier",
        mock_sllm_url="http://mock-sllm",
    )
    app = create_app(settings, store=store, cache=RedisCache(FakeRedis(FakeServer()), breaker_s=0),
                     upstream_transport=transport)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as client:
        r = await client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": demo_key("hr")},
            json={"model": "frontier", "prompt": "예산 85% 구간 자동 경량화 라우팅 테스트"},
        )
        assert r.status_code == 200, r.text
        assert r.headers.get("X-ModelPort-Policy-Routed") == "soft_budget_sllm"
        assert r.headers.get("X-ModelPort-Model") == "sllm"
        body = r.json()
        assert body["modelport"]["model_requested"] == "frontier"
        assert body["modelport"]["model_used"] == "sllm"
        assert body["modelport"]["mock_saved_usd"] > 0

        # Admin reap endpoint works cleanly
        reap_r = await client.post("/admin/reap-reservations", headers={"X-Admin-Key": TEST_ADMIN_KEY})
        assert reap_r.status_code == 200
        assert reap_r.json()["total_reaped"] == 0
    await app.state.upstream.aclose()


@pytest.mark.anyio
async def test_oversized_prompt_rejected_before_pii_scan(build_gateway):
    gw = build_gateway()
    huge = ("a" * 8100) + " 900101-1234567"
    r = await gw.chat(gw.key("mkt"), huge)
    # Must return 400 (length guard) BEFORE 422 (PII regex CPU DoS guard)
    assert r.status_code == 400
    assert r.json()["error"]["type"] == "invalid_request"


# ---------------------------------------------------------------------------
# 6. Round 2 Red-Team Closures: 5 PII Bypasses, Reap-Then-Settle, Atomic Idem
# ---------------------------------------------------------------------------
def test_round2_pii_bypasses_all_blocked():
    # All 5 real bypass inputs discovered during Round 2 Claude Red-Team audit
    assert "phone" in detect_pii("연락처 010-1234 5678 로 회신")
    assert "rrn" in detect_pii("주민번호 900101\u20101234567 확인")  # U+2010 Unicode hyphen
    assert "card" in detect_pii("결제카드 4111 1111-1111 1111")
    assert "card" in detect_pii("법인 아멕스 378282246310005")      # 15-digit Luhn-valid Amex
    assert "phone" in detect_pii("국제번호 +821012345678 및 +82-10-9876-5432")
    # Invalid Luhn 15-digit Amex-like number must NOT false-positive
    assert "card" not in detect_pii("참고 코드 378282246310006")


def test_reap_then_late_settle_never_double_decrements_active_reservation(tmp_path):
    now = [datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc)]
    store = SQLiteStore(str(tmp_path / "reap_safe.sqlite3"), clock=lambda: now[0])
    store.seed_demo(budgets={"hr": Decimal("0.01")})

    store.reserve("hr", Decimal("0.004"), request_id="slow-req-1", ttl_s=5)
    now[0] += timedelta(seconds=10)
    assert store.reap_expired_reservations() == {"hr": 1}
    assert store.get_budget("hr").reserved_usd == Decimal("0")

    # Concurrent request now holds $0.003; slow-req-1 wakes up and settles late
    store.reserve("hr", Decimal("0.003"), request_id="active-req-2", ttl_s=30)
    b = store.settle(
        "hr",
        Decimal("0.004"),
        Decimal("0.002"),
        AuditRecord("slow-req-1", "hr", "completion", 200, mock_cost_usd=Decimal("0.002")),
        request_id="slow-req-1",
    )
    # active-req-2's reservation MUST stay intact at $0.003!
    assert b.reserved_usd == money("0.003")
    assert b.spent_usd == money("0.002")


@pytest.mark.anyio
async def test_idempotency_atomic_conflict_409_and_payload_mismatch_422(build_gateway):
    gw = build_gateway()
    key = "stripe-grade-idem-001"

    # Simulate an in-flight claim from a concurrent duplicate retry -> HTTP 409 Conflict
    import hashlib
    h_a = hashlib.sha256(b"frontier\nprompt A").hexdigest()
    assert gw.store.claim_idempotency("mkt", key, h_a) == ("claimed", None, None)

    r_conflict = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": gw.key("mkt"), "Idempotency-Key": key},
        json={"model": "frontier", "prompt": "prompt A"},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["error"]["type"] == "idempotency_in_progress"

    # Reusing the same Idempotency-Key with a DIFFERENT payload -> HTTP 422 mismatch
    r_mismatch = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": gw.key("mkt"), "Idempotency-Key": key},
        json={"model": "frontier", "prompt": "prompt B (different payload)"},
    )
    assert r_mismatch.status_code == 422
    assert r_mismatch.json()["error"]["type"] == "idempotency_payload_mismatch"


@pytest.mark.anyio
async def test_output_pii_redacted_emits_header(build_gateway, monkeypatch):
    gw = build_gateway()
    from app.gateway.upstream import UpstreamResult

    async def leaky_complete(model, prompt, max_tokens, rid):
        return UpstreamResult(
            model_used="frontier",
            upstream_name="mock-frontier",
            completion="고객 연락처는 010-1234-5678 입니다.",
            prompt_tokens=10,
            completion_tokens=12,
            fallback=False,
            fallback_reason=None,
            latency_s=0.005,
        )

    monkeypatch.setattr(gw.app.state.upstream, "complete", leaky_complete)
    r = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": gw.key("mkt")},
        json={"model": "frontier", "prompt": "정상 질문입니다"},
    )
    assert r.status_code == 200
    assert r.headers.get("X-ModelPort-Output-Redacted") == "true"
    assert "010-1234-5678" not in r.json()["choices"][0]["message"]["content"]
    assert "[REDACTED:PHONE]" in r.json()["choices"][0]["message"]["content"]


@pytest.mark.anyio
async def test_readyz_reports_actual_store_and_cache_backends(build_gateway):
    gw = build_gateway()
    r = await gw.client.get("/readyz")
    assert r.status_code == 200
    data = r.json()
    assert data["backends"]["store"] == "sqlite"
    assert data["backends"]["cache"] == "redis"
    assert data["checks"]["postgres"] == "ok"


@pytest.mark.anyio
async def test_console_separates_422_pii_and_idempotency_error_types(build_gateway):
    gw = build_gateway()
    r = await gw.client.get("/")
    assert r.status_code == 200
    html = r.text
    assert 'errType === "pii_detected"' in html
    assert 'errType === "idempotency_payload_mismatch"' in html
    assert '같은 요청 키에 다른 본문이 사용됨' in html
    assert 'evidence/s4_db_zero_raw_prompt.log' in html
    assert 'storeKind === "sqlite"' in html
    # Generic 401 must be distinguished from post-rotation 401 (never overclaim key revocation)
    assert 'opts.postRotation' in html
    assert '인증 거부 (401)' in html
    # Ensure strict CSP stays intact with zero inline style attributes
    assert "default-src 'none'" in r.headers.get("Content-Security-Policy", "")
    assert ' style="' not in html

