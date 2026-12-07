"""Store contract tests that do not need a running PostgreSQL."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest

from app.gateway.config import Settings
from app.gateway.store import AuditRecord, PostgresStore, SQLiteStore, StoreUnavailable


def test_postgres_store_fails_closed_when_database_unreachable():
    """psycopg errors must surface as StoreUnavailable (-> HTTP 503), quickly."""
    store = PostgresStore(Settings(pg_host="127.0.0.1", pg_port=1, pg_password="unused-test-value",
                                   pg_connect_timeout_s=1.0))
    try:
        t0 = time.perf_counter()
        with pytest.raises(StoreUnavailable):
            store.reserve("mkt", Decimal("0.001"))
        assert time.perf_counter() - t0 < 5.0
        assert store.ping() is False
    finally:
        store.close()


def test_sqlite_settle_and_release_keep_invariant(tmp_path):
    store = SQLiteStore(str(tmp_path / "s.sqlite3"))
    store.seed_demo({"fin": Decimal("0.01")})
    store.reserve("fin", Decimal("0.004"))
    store.reserve("fin", Decimal("0.004"))
    b = store.settle("fin", Decimal("0.004"), Decimal("0.001"),
                     AuditRecord("r1", "fin", "completion", 200, mock_cost_usd=Decimal("0.001")))
    assert b.spent_usd == Decimal("0.001") and b.reserved_usd == Decimal("0.004")
    b = store.release("fin", Decimal("0.004"))
    assert b.reserved_usd == 0
    b = store.release("fin", Decimal("0.004"))  # double release never goes negative
    assert b.reserved_usd == 0
    assert b.spent_usd + b.reserved_usd <= b.monthly_budget_usd


def test_audit_schema_has_no_prompt_column(tmp_path):
    store = SQLiteStore(str(tmp_path / "s.sqlite3"))
    store.seed_demo()
    store.insert_audit(AuditRecord("r1", "mkt", "pii_blocked", 422, pii_type="rrn"))
    row = store.audit_rows()[0]
    assert not any("prompt" in col and col not in ("prompt_tokens",) for col in row)
    assert row["pii_type"] == "rrn"
