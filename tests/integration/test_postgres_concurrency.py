"""Real PostgreSQL 16 integration & concurrency tests (runs in GitHub Actions CI).

Validates the exact production `PostgresStore` path (`SELECT ... FOR UPDATE`,
`CHECK (spent_usd + reserved_usd <= monthly_budget_usd)`, atomic monthly rollover,
crash-orphaned reservation TTL reaping, idempotency deduplication, and zero-downtime
grace-window key rotation) against a real PostgreSQL 16 server.

Skipped locally when `TEST_PG_PASSWORD` is unset; executed automatically in CI.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key, hash_key, key_prefix
from app.gateway.store import AuditRecord, BudgetExceeded, PostgresStore, money

PG_PASSWORD = os.getenv("TEST_PG_PASSWORD")
pytestmark = pytest.mark.skipif(not PG_PASSWORD, reason="Set TEST_PG_PASSWORD to run live PostgreSQL 16 tests")

INIT_SQL = Path(__file__).resolve().parents[2] / "app" / "gateway" / "sql" / "init.sql"


def _make_pg_store(clock=None) -> PostgresStore:
    settings = Settings(
        node_name="ci-pg-test",
        store_backend="postgres",
        pg_host=os.getenv("TEST_PG_HOST", "127.0.0.1"),
        pg_port=int(os.getenv("TEST_PG_PORT", "5432")),
        pg_user=os.getenv("TEST_PG_USER", "modelport"),
        pg_password=PG_PASSWORD,
        pg_db=os.getenv("TEST_PG_DB", "modelport"),
        pg_pool_max=24,
    )
    return PostgresStore(settings, clock=clock) if clock else PostgresStore(settings)


def _reset_schema(store: PostgresStore) -> None:
    with store._tx() as conn:
        conn.execute("DROP TABLE IF EXISTS idempotency_records, budget_reservations, audit_logs, api_keys, departments CASCADE")
        conn.execute(INIT_SQL.read_text(encoding="utf-8"))


def test_real_postgres_20_thread_for_update_budget_invariant():
    store = _make_pg_store()
    try:
        _reset_schema(store)
        barrier = threading.Barrier(20)
        admitted = 0
        blocked = 0
        lock = threading.Lock()

        # hr budget = $0.01; each thread requests $0.0022 -> max 4 can ever succeed
        def worker(i: int):
            nonlocal admitted, blocked
            barrier.wait()
            rid = f"pg-conc-{i}"
            try:
                store.reserve("hr", Decimal("0.0022"), request_id=rid, ttl_s=30)
                store.settle(
                    "hr",
                    Decimal("0.0022"),
                    Decimal("0.0022"),
                    AuditRecord(rid, "hr", "completion", 200, mock_cost_usd=Decimal("0.0022")),
                    request_id=rid,
                )
                with lock:
                    admitted += 1
            except BudgetExceeded:
                with lock:
                    blocked += 1

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert admitted == 4
        assert blocked == 16
        b = store.get_budget("hr")
        assert b.spent_usd == money("0.0088")
        assert b.reserved_usd == Decimal("0")
        assert b.spent_usd + b.reserved_usd <= b.monthly_budget_usd
    finally:
        store.close()


def test_real_postgres_rollover_reap_idempotency_and_grace_rotation():
    now = [datetime(2026, 12, 31, 23, 59, 50, tzinfo=timezone.utc)]
    store = _make_pg_store(clock=lambda: now[0])
    try:
        _reset_schema(store)
        with store._tx() as conn:
            conn.execute("UPDATE departments SET budget_month = '2026-12' WHERE dept_id = 'hr'")

        # 1. Crash-orphaned reservation reaped on TTL expiry
        store.reserve("hr", Decimal("0.009"), request_id="pg-crash-1", ttl_s=10)
        now[0] += timedelta(seconds=15)
        # Note: now is 2027-01-01 00:00:05Z -> test reaping first at 23:59:59? Let's keep inside Dec!
        now[0] = datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
        store.reserve("hr", Decimal("0.0005"), request_id="pg-crash-2", ttl_s=1)
        now[0] = datetime(2027, 1, 1, 0, 0, 2, tzinfo=timezone.utc)
        reaped = store.reap_expired_reservations(node="ci-pg-test")
        assert reaped.get("hr", 0) >= 1
        assert store.get_budget("hr").reserved_usd == Decimal("0")

        # 2. Atomic monthly rollover into 2027-01
        b = store.reserve("hr", Decimal("0.005"), request_id="pg-jan-1", ttl_s=30)
        assert b.budget_month == "2027-01"
        assert b.spent_usd == Decimal("0")
        assert b.reserved_usd == money("0.005")

        # 3. Idempotency persistence
        store.save_idempotency("mkt", "idem-pg-1", 200, '{"id":"chatcmpl-pg-1"}', ttl_s=60)
        assert store.get_idempotency("mkt", "idem-pg-1") == (200, '{"id":"chatcmpl-pg-1"}')

        # 4. Zero-downtime grace-window key rotation
        old_h = hash_key(demo_key("mkt"))
        new_k = "mp_live_mkt_pg_grace_0001"
        new_h = hash_key(new_k)
        store.rotate_key("mkt", new_h, key_prefix(new_k), AuditRecord("pg-rot", "mkt", "key_rotated", 200), grace_seconds=120)
        assert store.authenticate(old_h) == "mkt"
        assert store.authenticate(new_h) == "mkt"
        now[0] += timedelta(seconds=121)
        assert store.authenticate(old_h) is None
        assert store.authenticate(new_h) == "mkt"
    finally:
        store.close()
