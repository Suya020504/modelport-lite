"""Real PostgreSQL 16 integration, concurrency & least-privilege RBAC tests (CI).

Validates the exact production `PostgresStore` path connected as the least-privilege
`modelport_app` role (created from `02-app-role.sh` grants):
- `SELECT ... FOR UPDATE` 20-thread barrier concurrency invariant
- `CHECK (spent_usd + reserved_usd <= monthly_budget_usd)`
- Atomic UTC monthly rollover & `get_budget()` month-boundary freshness
- Crash-orphaned reservation TTL reaping & reap-then-settle double-decrement guard
- Atomic `Idempotency-Key` claim (`claimed` / `in_progress` 409 / `mismatch` 422 / `completed`)
- Zero-downtime grace-window key rotation
- Least-privilege append-only `audit_logs` enforcement (`DELETE` denied by PostgreSQL)

Skipped locally when `TEST_PG_PASSWORD` is unset; executed automatically in GitHub Actions CI.
"""

from __future__ import annotations

import hashlib
import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key, hash_key, key_prefix
from app.gateway.store import AuditRecord, BudgetExceeded, PostgresStore, StoreUnavailable, money

PG_PASSWORD = os.getenv("TEST_PG_PASSWORD")
pytestmark = pytest.mark.skipif(not PG_PASSWORD, reason="Set TEST_PG_PASSWORD to run live PostgreSQL 16 tests")

SQL_DIR = Path(__file__).resolve().parents[2] / "app" / "gateway" / "sql"
INIT_SQL = SQL_DIR / "init.sql"
ROLE_SH = SQL_DIR / "02-app-role.sh"


def _make_pg_store(*, user: str, password: str, clock=None) -> PostgresStore:
    settings = Settings(
        node_name="ci-pg-test",
        store_backend="postgres",
        pg_host=os.getenv("TEST_PG_HOST", "127.0.0.1"),
        pg_port=int(os.getenv("TEST_PG_PORT", "5432")),
        pg_user=user,
        pg_password=password,
        pg_db=os.getenv("TEST_PG_DB", "modelport"),
        pg_pool_max=24,
    )
    return PostgresStore(settings, clock=clock) if clock else PostgresStore(settings)


def _extract_app_role_sql(app_pw: str) -> str:
    """Extract the exact EOSQL grant block from 02-app-role.sh so CI validates the real script."""
    text = ROLE_SH.read_text(encoding="utf-8")
    start = text.index("<<'EOSQL'\n") + len("<<'EOSQL'\n")
    end = text.index("\nEOSQL", start)
    sql = text[start:end]
    return sql.replace(":'app_pw'", f"'{app_pw}'")


def _bootstrap_schema_and_app_role() -> PostgresStore:
    """Reset schema as admin and apply exact 02-app-role.sh grants, then return least-privilege store."""
    admin_user = os.getenv("TEST_PG_ADMIN_USER", os.getenv("TEST_PG_USER", "modelport"))
    admin_pw = os.getenv("TEST_PG_ADMIN_PASSWORD", PG_PASSWORD or "")
    app_user = os.getenv("TEST_PG_USER", "modelport_app")
    app_pw = PG_PASSWORD or ""

    admin_store = _make_pg_store(user=admin_user, password=admin_pw)
    try:
        with admin_store._tx() as conn:
            conn.execute(
                "DROP TABLE IF EXISTS idempotency_records, budget_reservations, audit_logs, api_keys, departments CASCADE"
            )
            conn.execute(INIT_SQL.read_text(encoding="utf-8"))
            if app_user == "modelport_app":
                conn.execute(_extract_app_role_sql(app_pw))
    finally:
        admin_store.close()
    return _make_pg_store(user=app_user, password=app_pw)


def test_real_postgres_20_thread_for_update_budget_invariant_as_app_role():
    store = _bootstrap_schema_and_app_role()
    try:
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
                    AuditRecord(rid, "hr", "completion", 200, mock_cost_usd=Decimal("0.0022"),
                                estimated_charge_usd=Decimal("0.0024"), prompt_tokens=700, completion_tokens=100,
                                cached_input_tokens=200, usage_source="mock", price_source="mock"),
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

        # Read-only dashboard must agree with the locked budget and filter by team.
        row, = store.monthly_usage("hr")["departments"]
        assert row["dept_id"] == "hr" and row["requests_served"] == 4
        assert row["spent_usd"] == 0.0088 and row["remaining_usd"] == 0.0012
        assert row["model_calls"] == row["mock_calls"] == 4
        assert row["input_tokens"] == 2800 and row["output_tokens"] == 400
        assert row["total_tokens"] == 3200 and row["cached_input_tokens"] == 800
        assert row["token_cost_usd"] == 0.0096  # Before the separate internal budget cap.
        assert len(store.monthly_usage(None)["departments"]) == 4

        # Least-privilege verification: modelport_app MUST NOT be allowed to DELETE audit_logs
        if os.getenv("TEST_PG_USER", "modelport_app") == "modelport_app":
            with pytest.raises(StoreUnavailable):
                with store._tx() as conn:
                    conn.execute("DELETE FROM audit_logs")
    finally:
        store.close()


def test_real_postgres_rollover_reap_safe_settle_idempotency_and_grace_rotation():
    now = [datetime(2026, 12, 31, 23, 59, 40, tzinfo=timezone.utc)]
    boot = _bootstrap_schema_and_app_role()
    boot.close()

    # Align hr budget_month to 2026-12 as admin, then run all operations as least-privilege modelport_app
    admin_store = _make_pg_store(
        user=os.getenv("TEST_PG_ADMIN_USER", "modelport"),
        password=os.getenv("TEST_PG_ADMIN_PASSWORD", PG_PASSWORD or ""),
    )
    try:
        with admin_store._tx() as conn:
            conn.execute("UPDATE departments SET budget_month = '2026-12' WHERE dept_id = 'hr'")
    finally:
        admin_store.close()

    store = _make_pg_store(
        user=os.getenv("TEST_PG_USER", "modelport_app"),
        password=PG_PASSWORD or "",
        clock=lambda: now[0],
    )
    try:
        # 1. Crash-orphaned reservation TTL reaping + reap-then-settle double-decrement guard
        store.reserve("hr", Decimal("0.004"), request_id="pg-slow-1", ttl_s=5)
        now[0] += timedelta(seconds=6)  # 2026-12-31 23:59:46Z (still December)
        reaped = store.reap_expired_reservations(node="ci-pg-test")
        assert reaped == {"hr": 1}
        assert store.get_budget("hr").reserved_usd == Decimal("0")

        # Another concurrent request holds $0.003 while the previously reaped pg-slow-1 settles late
        store.reserve("hr", Decimal("0.003"), request_id="pg-active-2", ttl_s=30)
        b_after_late = store.settle(
            "hr",
            Decimal("0.004"),
            Decimal("0.002"),
            AuditRecord("pg-slow-1", "hr", "completion", 200, mock_cost_usd=Decimal("0.002")),
            request_id="pg-slow-1",
        )
        # pg-active-2's $0.003 reservation MUST remain intact (NOT double-decremented to 0!)
        assert b_after_late.reserved_usd == money("0.003")
        assert b_after_late.spent_usd == money("0.002")

        # 2. Month-boundary freshness (get_budget) & atomic monthly rollover into 2027-01
        now[0] = datetime(2027, 1, 1, 0, 0, 5, tzinfo=timezone.utc)
        assert store.get_budget("hr").spent_usd == Decimal("0")
        b_jan = store.reserve("hr", Decimal("0.005"), request_id="pg-jan-1", ttl_s=30)
        assert b_jan.budget_month == "2027-01"
        assert b_jan.spent_usd == Decimal("0")
        assert b_jan.reserved_usd == money("0.005")

        # 3. Atomic Idempotency-Key claim: concurrent in_progress (409), mismatch (422), completed replay
        h1 = hashlib.sha256(b"frontier\nprompt-A").hexdigest()
        h2 = hashlib.sha256(b"frontier\nprompt-B").hexdigest()
        assert store.claim_idempotency("mkt", "idem-pg-1", h1) == ("claimed", None, None)
        assert store.claim_idempotency("mkt", "idem-pg-1", h1) == ("in_progress", None, None)
        assert store.claim_idempotency("mkt", "idem-pg-1", h2) == ("mismatch", None, None)
        store.save_idempotency("mkt", "idem-pg-1", 200, '{"id":"chatcmpl-pg-1"}', ttl_s=60, body_sha256=h1)
        assert store.claim_idempotency("mkt", "idem-pg-1", h1) == ("completed", 200, '{"id":"chatcmpl-pg-1"}')
        assert store.claim_idempotency("mkt", "idem-pg-1", h2) == ("mismatch", None, None)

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
