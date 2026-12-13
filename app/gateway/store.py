"""Persistence layer: department keys, concurrency-safe budget, reservation TTL,
monthly rollover, idempotency deduplication, and append-only audit log.

Two interchangeable implementations of the same contract:

* ``PostgresStore`` (production, VM3 data-core & GitHub CI PG16 test): psycopg 3 +
  connection pool. Budget reservation runs inside one transaction holding a row lock
  taken by ``SELECT ... FOR UPDATE`` on the department row, so concurrent gateway
  workers/nodes are serialised per department and can never overspend.

* ``SQLiteStore`` (local pytest / dev without PostgreSQL): every write transaction
  starts with ``BEGIN IMMEDIATE`` (lock-read-check-write-commit semantics).

Red-team hardened:
- Atomic UTC monthly rollover (`budget_month` checked & reset inside the same lock).
- `budget_reservations` table + TTL expiry sweeper (`reap_expired_reservations`) so
  process crashes (`kill -9` / OOM) between reserve and settle never leak budget forever.
- Optional `grace_seconds` on `rotate_key` (0 = S4 instant incident revoke, >0 =
  zero-downtime planned rotation via `api_keys.expires_at`).
- Per-department `idempotency_records` table preventing double billing on client retries.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Iterator, Protocol

from .demo_seed import DEMO_DEPARTMENTS, demo_key, hash_key, key_prefix

log = logging.getLogger("modelport.store")

MONEY_Q = Decimal("0.000000001")  # NUMERIC(18,9)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(MONEY_Q)


class StoreUnavailable(Exception):
    """Database unreachable / failed -> pipeline must fail closed (503)."""


class UnknownDepartment(Exception):
    pass


@dataclass
class DeptBudget:
    dept_id: str
    monthly_budget_usd: Decimal
    spent_usd: Decimal
    reserved_usd: Decimal
    budget_month: str = ""

    @property
    def ratio(self) -> float:
        if self.monthly_budget_usd <= 0:
            return 1.0
        return float((self.spent_usd + self.reserved_usd) / self.monthly_budget_usd)


class BudgetExceeded(Exception):
    def __init__(self, budget: DeptBudget, requested: Decimal):
        super().__init__(f"budget exceeded for {budget.dept_id}")
        self.budget = budget
        self.requested = requested


EVENT_TYPES = (
    "completion",
    "cache_hit",
    "pii_blocked",
    "budget_blocked",
    "upstream_failed",
    "key_rotated",
    "reservation_reaped",
)


@dataclass
class AuditRecord:
    """One audit row. Deliberately has NO prompt / completion text field."""

    request_id: str
    dept_id: str
    event_type: str
    status_code: int
    model_requested: str | None = None
    model_used: str | None = None
    cache_hit: bool = False
    fallback: bool = False
    pii_type: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reserved_cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    mock_cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    saved_usd: Decimal = field(default_factory=lambda: Decimal(0))
    latency_ms: int = 0
    node: str | None = None
    usage_source: str = "legacy"
    price_source: str = "legacy"
    estimated_charge_usd: Decimal | None = None
    cached_input_tokens: int = 0
    cache_created_tokens: int = 0

    def values(self) -> tuple:
        return (
            self.request_id,
            self.dept_id,
            self.event_type,
            self.model_requested,
            self.model_used,
            self.cache_hit,
            self.fallback,
            self.pii_type,
            self.prompt_tokens,
            self.completion_tokens,
            str(money(self.reserved_cost_usd)),
            str(money(self.mock_cost_usd)),
            str(money(self.saved_usd)),
            self.status_code,
            self.latency_ms,
            self.node,
            self.usage_source,
            self.price_source,
            str(money(self.estimated_charge_usd)) if self.estimated_charge_usd is not None else None,
            self.cached_input_tokens,
            self.cache_created_tokens,
        )


AUDIT_COLUMNS = (
    "request_id, dept_id, event_type, model_requested, model_used, cache_hit, fallback, "
    "pii_type, prompt_tokens, completion_tokens, reserved_cost_usd, mock_cost_usd, "
    "saved_usd, status_code, latency_ms, node, usage_source, price_source, "
    "estimated_charge_usd, cached_input_tokens, cache_created_tokens"
)
_AUDIT_COUNT = len(AUDIT_COLUMNS.split(","))

SUMMARY_SQL = """
SELECT d.dept_id, d.display_name, d.monthly_budget_usd, d.spent_usd, d.reserved_usd,
       COALESCE(a.served, 0), COALESCE(a.cache_hits, 0), COALESCE(a.pii_blocked, 0),
       COALESCE(a.budget_blocked, 0), COALESCE(a.fallbacks, 0), COALESCE(a.upstream_failed, 0),
       COALESCE(a.cost_usd, 0), COALESCE(a.saved_usd, 0)
FROM departments d
LEFT JOIN (
    SELECT dept_id,
           SUM(CASE WHEN event_type IN ('completion', 'cache_hit') THEN 1 ELSE 0 END) AS served,
           SUM(CASE WHEN event_type = 'cache_hit' THEN 1 ELSE 0 END) AS cache_hits,
           SUM(CASE WHEN event_type = 'pii_blocked' THEN 1 ELSE 0 END) AS pii_blocked,
           SUM(CASE WHEN event_type = 'budget_blocked' THEN 1 ELSE 0 END) AS budget_blocked,
           SUM(CASE WHEN fallback THEN 1 ELSE 0 END) AS fallbacks,
           SUM(CASE WHEN event_type = 'upstream_failed' THEN 1 ELSE 0 END) AS upstream_failed,
           SUM(mock_cost_usd) AS cost_usd,
           SUM(saved_usd) AS saved_usd
    FROM audit_logs
    GROUP BY dept_id
) a ON a.dept_id = d.dept_id
ORDER BY d.dept_id
"""


def _summary_rows(rows) -> list[dict]:
    out = []
    for r in rows:
        budget, spent, reserved = money(r[2]), money(r[3]), money(r[4])
        served, hits = int(r[5]), int(r[6])
        out.append(
            {
                "dept_id": r[0],
                "display_name": r[1],
                "monthly_budget_usd": float(budget),
                "spent_usd": float(spent),
                "reserved_usd": float(reserved),
                "budget_used_ratio": round(float((spent + reserved) / budget), 6) if budget > 0 else 1.0,
                "requests_served": served,
                "cache_hits": hits,
                "cache_hit_rate": round(hits / served, 4) if served else 0.0,
                "pii_blocked": int(r[7]),
                "budget_blocked": int(r[8]),
                "fallbacks": int(r[9]),
                "upstream_failed": int(r[10]),
                "mock_cost_usd": float(money(r[11])),
                "mock_saved_usd": float(money(r[12])),
            }
        )
    return out


# Single aggregate per refresh. Keep the original lifetime API intact for existing clients.
# Boundaries are UTC calendar months, matching the reservation ledger. Reading a
# dormant department at rollover must neither show last month's spend nor write it.
_MONTHLY_USAGE_SQL = """
SELECT d.dept_id, d.display_name, d.monthly_budget_usd, d.spent_usd,
       d.reserved_usd, d.budget_month,
       COUNT(CASE WHEN a.event_type IN ('completion', 'cache_hit') THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'cache_hit' THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'pii_blocked' THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'budget_blocked' THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'completion' AND a.fallback THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'upstream_failed' THEN 1 END),
       SUM(CASE WHEN a.event_type = 'cache_hit' THEN a.saved_usd END),
       SUM(CASE WHEN a.event_type = 'completion' THEN a.saved_usd END),
       AVG(CASE WHEN a.event_type IN ('completion', 'cache_hit') THEN a.latency_ms END),
       SUM(CASE WHEN a.event_type = 'completion' THEN a.prompt_tokens ELSE 0 END),
       SUM(CASE WHEN a.event_type = 'completion' THEN a.completion_tokens ELSE 0 END),
       SUM(CASE WHEN a.event_type = 'completion' THEN a.cached_input_tokens ELSE 0 END),
       SUM(CASE WHEN a.event_type = 'completion' THEN a.cache_created_tokens ELSE 0 END),
       SUM(CASE WHEN a.event_type = 'completion'
           THEN COALESCE(a.estimated_charge_usd, a.mock_cost_usd) END),
       COUNT(CASE WHEN a.event_type = 'completion' AND a.usage_source IN ('estimated','legacy') THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'completion' AND a.price_source IN ('tier-table','legacy') THEN 1 END),
       COUNT(CASE WHEN a.event_type = 'completion' AND a.usage_source = 'mock' THEN 1 END)
FROM departments d
LEFT JOIN audit_logs a ON a.dept_id = d.dept_id AND a.ts >= ? AND a.ts < ?
{scope}
GROUP BY d.dept_id, d.display_name, d.monthly_budget_usd, d.spent_usd, d.reserved_usd, d.budget_month
ORDER BY d.dept_id
"""


def _monthly_usage(conn, now: datetime, dept_id: str | None, *, sqlite: bool) -> dict:
    start = now.astimezone(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    month = start.strftime("%Y-%m")
    sql = _MONTHLY_USAGE_SQL.format(scope="WHERE d.dept_id = ?" if dept_id is not None else "")
    # SQLite CURRENT_TIMESTAMP is a UTC string. PostgreSQL stores TIMESTAMPTZ.
    if sqlite:
        params = [dt.strftime("%Y-%m-%d %H:%M:%S") for dt in (start, end)]
    else:
        sql = sql.replace("?", "%s")
        params = [start, end]
    if dept_id is not None:
        params.append(dept_id)
    output = []
    for row in conn.execute(sql, tuple(params)).fetchall():
        (key, name, budget, spent, held, billed_month, served, hits, pii, blocked,
         fallbacks, failed, reuse_amount, model_amount, average, in_tok, out_tok,
         cache_reads, cache_writes, estimated, estimates, default_prices, mock_calls) = row
        if billed_month and billed_month != month:
            spent, held = 0, 0
        budget, spent, held = money(budget), money(spent), money(held)
        output.append({
            "dept_id": key,
            "display_name": name,
            "monthly_budget_usd": float(budget),
            "spent_usd": float(spent),
            "reserved_usd": float(held),
            "remaining_usd": float(max(Decimal(0), budget - spent - held)),
            "budget_used_ratio": float((spent + held) / budget) if budget > 0 else 1.0,
            "requests_served": int(served),
            "cache_hits": int(hits),
            "pii_blocked": int(pii),
            "budget_blocked": int(blocked),
            "fallbacks": int(fallbacks),
            "upstream_failed": int(failed),
            "reuse_estimate_usd": float(money(reuse_amount or 0)),
            "model_estimate_usd": float(money(model_amount or 0)),
            "average_response_ms": round(float(average), 1) if average is not None else None,
            "model_calls": int(served - hits),
            "input_tokens": int(in_tok),
            "output_tokens": int(out_tok),
            "total_tokens": int(in_tok + out_tok),
            "cached_input_tokens": int(cache_reads),
            "cache_created_tokens": int(cache_writes),
            "token_cost_usd": float(money(estimated or 0)),
            "estimated_usage_calls": int(estimates),
            "reference_price_calls": int(default_prices),
            "mock_calls": int(mock_calls),
        })
    return {"month": month, "timezone": "UTC", "departments": output}


class Store(Protocol):
    def authenticate(self, key_hash: str) -> str | None: ...
    def reserve(self, dept_id: str, amount: Decimal, *, request_id: str | None = None, ttl_s: int = 30) -> DeptBudget: ...
    def settle(self, dept_id: str, reserved: Decimal, actual: Decimal, audit: AuditRecord, *, request_id: str | None = None) -> DeptBudget: ...
    def release(self, dept_id: str, reserved: Decimal, audit: AuditRecord | None = None, *, request_id: str | None = None) -> DeptBudget: ...
    def reap_expired_reservations(self, node: str | None = None) -> dict[str, int]: ...
    def get_idempotency(self, dept_id: str, idem_key: str) -> tuple[int, str] | None: ...
    def save_idempotency(self, dept_id: str, idem_key: str, status_code: int, response_json: str, ttl_s: int = 3600) -> None: ...
    def insert_audit(self, audit: AuditRecord) -> None: ...
    def rotate_key(self, dept_id: str, new_key_hash: str, new_key_prefix: str, audit: AuditRecord, *, grace_seconds: int = 0) -> int: ...
    def get_budget(self, dept_id: str) -> DeptBudget: ...
    def budgets(self) -> list[DeptBudget]: ...
    def summary(self) -> list[dict]: ...
    def monthly_usage(self, dept_id: str | None) -> dict: ...
    def dept_usage(self, dept_id: str, recent_limit: int = 10) -> dict: ...
    def security_snapshot(self) -> dict: ...
    def ping(self) -> bool: ...
    def close(self) -> None: ...


# ---------------------------------------------------------------------------
# PostgreSQL (production & real PG16 CI concurrency verification)
# ---------------------------------------------------------------------------
class PostgresStore:
    def __init__(self, settings, clock: Callable[[], datetime] = utc_now):
        self._s = settings
        self._clock = clock
        self._pool = None
        self._lock = threading.Lock()

    def _get_pool(self):
        if self._pool is None:
            with self._lock:
                if self._pool is None:
                    from psycopg.conninfo import make_conninfo
                    from psycopg_pool import ConnectionPool

                    conninfo = make_conninfo(
                        host=self._s.pg_host,
                        port=self._s.pg_port,
                        user=self._s.pg_user,
                        password=self._s.pg_password,
                        dbname=self._s.pg_db,
                        connect_timeout=max(1, math.ceil(self._s.pg_connect_timeout_s)),
                        target_session_attrs="read-write",
                        application_name=f"modelport-{self._s.node_name}"[:63],
                    )
                    pool = ConnectionPool(
                        conninfo,
                        min_size=1,
                        max_size=self._s.pg_pool_max,
                        timeout=self._s.pg_connect_timeout_s,
                        check=ConnectionPool.check_connection,
                        open=False,
                        name="modelport",
                    )
                    pool.open(wait=False)
                    self._pool = pool
        return self._pool

    @contextmanager
    def _tx(self) -> Iterator:
        import psycopg
        from psycopg_pool import PoolTimeout

        try:
            with self._get_pool().connection() as conn:
                yield conn
        except (BudgetExceeded, UnknownDepartment):
            raise
        except (psycopg.Error, PoolTimeout, OSError) as exc:
            log.error("postgres unavailable: %s", type(exc).__name__)
            raise StoreUnavailable(type(exc).__name__) from None

    @staticmethod
    def _budget(dept_id: str, row) -> DeptBudget:
        bmonth = row[3] if len(row) > 3 else ""
        return DeptBudget(dept_id, money(row[0]), money(row[1]), money(row[2]), bmonth or "")

    def authenticate(self, key_hash: str) -> str | None:
        now = self._clock()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT k.dept_id FROM api_keys k JOIN departments d ON d.dept_id = k.dept_id "
                "WHERE k.key_hash = %s AND k.is_active AND d.is_active "
                "AND (k.expires_at IS NULL OR k.expires_at > %s)",
                (key_hash, now),
            ).fetchone()
        return row[0] if row else None

    def _reap_locked_dept(self, conn, dept_id: str, now: datetime) -> Decimal:
        expired = conn.execute(
            "DELETE FROM budget_reservations WHERE dept_id = %s AND expires_at <= %s RETURNING amount_usd",
            (dept_id, now),
        ).fetchall()
        if not expired:
            return Decimal(0)
        return money(sum(money(r[0]) for r in expired))

    def reserve(
        self,
        dept_id: str,
        amount: Decimal,
        *,
        request_id: str | None = None,
        ttl_s: int = 30,
    ) -> DeptBudget:
        amount = money(amount)
        now = self._clock()
        cur_month = now.strftime("%Y-%m")
        exp = now + timedelta(seconds=max(1, ttl_s))
        with self._tx() as conn:
            row = conn.execute(
                "SELECT monthly_budget_usd, spent_usd, reserved_usd, budget_month "
                "FROM departments WHERE dept_id = %s FOR UPDATE",
                (dept_id,),
            ).fetchone()
            if row is None:
                raise UnknownDepartment(dept_id)
            budget_limit, spent, reserved, bmonth = money(row[0]), money(row[1]), money(row[2]), row[3]

            # Atomic monthly rollover when UTC YYYY-MM advances
            if bmonth != cur_month:
                conn.execute("DELETE FROM budget_reservations WHERE dept_id = %s", (dept_id,))
                spent = Decimal(0)
                reserved = Decimal(0)
                bmonth = cur_month
                conn.execute(
                    "UPDATE departments SET spent_usd = 0, reserved_usd = 0, budget_month = %s, "
                    "updated_at = %s WHERE dept_id = %s",
                    (cur_month, now, dept_id),
                )
            else:
                reaped = self._reap_locked_dept(conn, dept_id, now)
                if reaped > 0:
                    reserved = max(Decimal(0), reserved - reaped)
                    conn.execute(
                        "UPDATE departments SET reserved_usd = %s, updated_at = %s WHERE dept_id = %s",
                        (reserved, now, dept_id),
                    )

            current = DeptBudget(dept_id, budget_limit, spent, reserved, bmonth)
            if current.spent_usd + current.reserved_usd + amount > current.monthly_budget_usd:
                raise BudgetExceeded(current, amount)

            row = conn.execute(
                "UPDATE departments SET reserved_usd = reserved_usd + %s, updated_at = %s "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd, budget_month",
                (amount, now, dept_id),
            ).fetchone()
            if request_id:
                conn.execute(
                    "INSERT INTO budget_reservations (request_id, dept_id, amount_usd, created_at, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (request_id) DO NOTHING",
                    (request_id, dept_id, amount, now, exp),
                )
        return self._budget(dept_id, row)

    def settle(
        self,
        dept_id: str,
        reserved: Decimal,
        actual: Decimal,
        audit: AuditRecord,
        *,
        request_id: str | None = None,
    ) -> DeptBudget:
        now = self._clock()
        with self._tx() as conn:
            row_cur = conn.execute(
                "SELECT monthly_budget_usd, spent_usd, reserved_usd, budget_month "
                "FROM departments WHERE dept_id = %s FOR UPDATE",
                (dept_id,),
            ).fetchone()
            if row_cur is None:
                raise UnknownDepartment(dept_id)
            budget_limit, cur_spent, cur_reserved = money(row_cur[0]), money(row_cur[1]), money(row_cur[2])
            if request_id is not None:
                deleted = conn.execute(
                    "DELETE FROM budget_reservations WHERE request_id = %s RETURNING amount_usd",
                    (request_id,),
                ).fetchone()
                # If already reaped after TTL expiry, never double-decrement another request's hold.
                dec_reserved = money(deleted[0]) if deleted else Decimal(0)
            else:
                dec_reserved = money(reserved)
            new_reserved = max(Decimal(0), cur_reserved - dec_reserved)
            max_allowed_spent = max(Decimal(0), budget_limit - new_reserved)
            new_spent = min(max_allowed_spent, cur_spent + money(actual))
            row = conn.execute(
                "UPDATE departments SET reserved_usd = %s, spent_usd = %s, updated_at = %s "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd, budget_month",
                (new_reserved, new_spent, now, dept_id),
            ).fetchone()
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * _AUDIT_COUNT)})",
                audit.values(),
            )
        return self._budget(dept_id, row)

    def release(
        self,
        dept_id: str,
        reserved: Decimal,
        audit: AuditRecord | None = None,
        *,
        request_id: str | None = None,
    ) -> DeptBudget:
        now = self._clock()
        with self._tx() as conn:
            conn.execute("SELECT 1 FROM departments WHERE dept_id = %s FOR UPDATE", (dept_id,))
            if request_id is not None:
                deleted = conn.execute(
                    "DELETE FROM budget_reservations WHERE request_id = %s RETURNING amount_usd",
                    (request_id,),
                ).fetchone()
                dec_reserved = money(deleted[0]) if deleted else Decimal(0)
            else:
                dec_reserved = money(reserved)
            row = conn.execute(
                "UPDATE departments SET reserved_usd = GREATEST(0, reserved_usd - %s), updated_at = %s "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd, budget_month",
                (dec_reserved, now, dept_id),
            ).fetchone()
            if audit is not None:
                conn.execute(
                    f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * _AUDIT_COUNT)})",
                    audit.values(),
                )
        return self._budget(dept_id, row)

    def reap_expired_reservations(self, node: str | None = None) -> dict[str, int]:
        now = self._clock()
        counts: dict[str, int] = {}
        with self._tx() as conn:
            depts = conn.execute(
                "SELECT DISTINCT dept_id FROM budget_reservations WHERE expires_at <= %s ORDER BY dept_id",
                (now,),
            ).fetchall()
            for (dept_id,) in depts:
                conn.execute("SELECT 1 FROM departments WHERE dept_id = %s FOR UPDATE", (dept_id,))
                rows = conn.execute(
                    "DELETE FROM budget_reservations WHERE dept_id = %s AND expires_at <= %s "
                    "RETURNING request_id, amount_usd",
                    (dept_id, now),
                ).fetchall()
                if not rows:
                    continue
                total_reaped = money(sum(money(r[1]) for r in rows))
                conn.execute(
                    "UPDATE departments SET reserved_usd = GREATEST(0, reserved_usd - %s), updated_at = %s "
                    "WHERE dept_id = %s",
                    (total_reaped, now, dept_id),
                )
                for req_id, amt in rows:
                    rec = AuditRecord(
                        request_id=req_id or uuid.uuid4().hex,
                        dept_id=dept_id,
                        event_type="reservation_reaped",
                        status_code=200,
                        reserved_cost_usd=money(amt),
                        node=node,
                    )
                    conn.execute(
                        f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * _AUDIT_COUNT)})",
                        rec.values(),
                    )
                counts[dept_id] = len(rows)
        return counts

    def claim_idempotency(
        self, dept_id: str, idem_key: str, body_sha256: str, lock_ttl_s: int = 60
    ) -> tuple[str, int | None, str | None]:
        now = self._clock()
        exp = now + timedelta(seconds=max(5, lock_ttl_s))
        with self._tx() as conn:
            conn.execute(
                "DELETE FROM idempotency_records WHERE dept_id = %s AND idem_key = %s AND expires_at <= %s",
                (dept_id, idem_key, now),
            )
            cur = conn.execute(
                "INSERT INTO idempotency_records "
                "(dept_id, idem_key, body_sha256, status, status_code, response_json, created_at, expires_at) "
                "VALUES (%s, %s, %s, 'in_progress', 0, '', %s, %s) ON CONFLICT (dept_id, idem_key) DO NOTHING",
                (dept_id, idem_key, body_sha256, now, exp),
            )
            if cur.rowcount == 1:
                return ("claimed", None, None)
            row = conn.execute(
                "SELECT body_sha256, status, status_code, response_json FROM idempotency_records "
                "WHERE dept_id = %s AND idem_key = %s",
                (dept_id, idem_key),
            ).fetchone()
        if row is None:
            return ("in_progress", None, None)
        existing_hash, status, st_code, resp_json = (row[0] or "").strip(), row[1], int(row[2]), row[3]
        if existing_hash and body_sha256 and existing_hash != body_sha256:
            return ("mismatch", None, None)
        if status == "in_progress":
            return ("in_progress", None, None)
        return ("completed", st_code, resp_json)

    def release_idempotency(self, dept_id: str, idem_key: str) -> None:
        with self._tx() as conn:
            conn.execute(
                "DELETE FROM idempotency_records WHERE dept_id = %s AND idem_key = %s AND status = 'in_progress'",
                (dept_id, idem_key),
            )

    def get_idempotency(self, dept_id: str, idem_key: str) -> tuple[int, str] | None:
        now = self._clock()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT status_code, response_json FROM idempotency_records "
                "WHERE dept_id = %s AND idem_key = %s AND status = 'completed' AND expires_at > %s",
                (dept_id, idem_key, now),
            ).fetchone()
        return (int(row[0]), row[1]) if row else None

    def save_idempotency(
        self,
        dept_id: str,
        idem_key: str,
        status_code: int,
        response_json: str,
        ttl_s: int = 3600,
        *,
        body_sha256: str = "",
    ) -> None:
        now = self._clock()
        exp = now + timedelta(seconds=max(1, ttl_s))
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO idempotency_records "
                "(dept_id, idem_key, body_sha256, status, status_code, response_json, created_at, expires_at) "
                "VALUES (%s, %s, %s, 'completed', %s, %s, %s, %s) "
                "ON CONFLICT (dept_id, idem_key) DO UPDATE SET status = 'completed', "
                "body_sha256 = CASE WHEN EXCLUDED.body_sha256 <> '' THEN EXCLUDED.body_sha256 ELSE idempotency_records.body_sha256 END, "
                "status_code = EXCLUDED.status_code, response_json = EXCLUDED.response_json, expires_at = EXCLUDED.expires_at",
                (dept_id, idem_key, body_sha256, status_code, response_json, now, exp),
            )

    def insert_audit(self, audit: AuditRecord) -> None:
        with self._tx() as conn:
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * _AUDIT_COUNT)})",
                audit.values(),
            )

    def rotate_key(
        self,
        dept_id: str,
        new_key_hash: str,
        new_key_prefix: str,
        audit: AuditRecord,
        *,
        grace_seconds: int = 0,
    ) -> int:
        now = self._clock()
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM departments WHERE dept_id = %s FOR UPDATE", (dept_id,)).fetchone() is None:
                raise UnknownDepartment(dept_id)
            if grace_seconds > 0:
                exp = now + timedelta(seconds=grace_seconds)
                cur = conn.execute(
                    "UPDATE api_keys SET expires_at = LEAST(COALESCE(expires_at, %s), %s) "
                    "WHERE dept_id = %s AND is_active",
                    (exp, exp, dept_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE api_keys SET is_active = FALSE, revoked_at = %s WHERE dept_id = %s AND is_active",
                    (now, dept_id),
                )
            revoked = cur.rowcount
            conn.execute(
                "INSERT INTO api_keys (dept_id, key_hash, key_prefix) VALUES (%s, %s, %s)",
                (dept_id, new_key_hash, new_key_prefix),
            )
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * _AUDIT_COUNT)})",
                audit.values(),
            )
        return revoked

    def get_budget(self, dept_id: str) -> DeptBudget:
        cur_month = self._clock().strftime("%Y-%m")
        with self._tx() as conn:
            row = conn.execute(
                "SELECT monthly_budget_usd, spent_usd, reserved_usd, budget_month "
                "FROM departments WHERE dept_id = %s",
                (dept_id,),
            ).fetchone()
        if row is None:
            raise UnknownDepartment(dept_id)
        b = self._budget(dept_id, row)
        if b.budget_month and b.budget_month != cur_month:
            return DeptBudget(dept_id, b.monthly_budget_usd, Decimal(0), Decimal(0), cur_month)
        return b

    def budgets(self) -> list[DeptBudget]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT dept_id, monthly_budget_usd, spent_usd, reserved_usd, budget_month "
                "FROM departments ORDER BY dept_id"
            ).fetchall()
        return [self._budget(r[0], r[1:]) for r in rows]

    def monthly_usage(self, dept_id: str | None) -> dict:
        with self._tx() as conn:
            return _monthly_usage(conn, self._clock(), dept_id, sqlite=False)

    def summary(self) -> list[dict]:
        with self._tx() as conn:
            rows = conn.execute(SUMMARY_SQL).fetchall()
        return _summary_rows(rows)

    def dept_usage(self, dept_id: str, recent_limit: int = 10) -> dict:
        b = self.get_budget(dept_id)
        with self._tx() as conn:
            agg = conn.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN event_type IN ('completion', 'cache_hit') THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'cache_hit' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'pii_blocked' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'budget_blocked' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN fallback THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type='completion' THEN prompt_tokens ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type='completion' THEN completion_tokens ELSE 0 END), 0), "
                "COALESCE(SUM(mock_cost_usd), 0), COALESCE(SUM(saved_usd), 0) "
                "FROM audit_logs WHERE dept_id = %s",
                (dept_id,),
            ).fetchone()
            recent_rows = conn.execute(
                "SELECT ts, event_type, model_used, cache_hit, fallback, pii_type, "
                "prompt_tokens, completion_tokens, mock_cost_usd, saved_usd, status_code, latency_ms "
                "FROM audit_logs WHERE dept_id = %s ORDER BY id DESC LIMIT %s",
                (dept_id, recent_limit),
            ).fetchall()
            name_row = conn.execute(
                "SELECT display_name FROM departments WHERE dept_id = %s", (dept_id,)
            ).fetchone()
        served, hits = int(agg[0]), int(agg[1])
        remaining = max(Decimal(0), b.monthly_budget_usd - b.spent_usd - b.reserved_usd)
        return {
            "dept_id": dept_id,
            "display_name": name_row[0] if name_row else dept_id,
            "budget_month": b.budget_month,
            "monthly_budget_usd": float(b.monthly_budget_usd),
            "spent_usd": float(b.spent_usd),
            "reserved_usd": float(b.reserved_usd),
            "remaining_usd": float(money(remaining)),
            "budget_used_ratio": round(b.ratio, 6),
            "requests_served": served,
            "cache_hits": hits,
            "cache_hit_rate": round(hits / served, 4) if served else 0.0,
            "pii_blocked": int(agg[2]),
            "budget_blocked": int(agg[3]),
            "fallbacks": int(agg[4]),
            "total_prompt_tokens": int(agg[5]),
            "total_completion_tokens": int(agg[6]),
            "total_tokens": int(agg[5]) + int(agg[6]),
            "mock_cost_usd": float(money(agg[7])),
            "mock_saved_usd": float(money(agg[8])),
            "recent_events": [
                {
                    "ts": str(r[0]),
                    "event_type": r[1],
                    "model_used": r[2],
                    "cache_hit": bool(r[3]),
                    "fallback": bool(r[4]),
                    "pii_type": r[5],
                    "prompt_tokens": int(r[6]),
                    "completion_tokens": int(r[7]),
                    "cost_usd": float(money(r[8])),
                    "saved_usd": float(money(r[9])),
                    "status_code": int(r[10]),
                    "latency_ms": int(r[11]),
                }
                for r in recent_rows
            ],
        }

    def security_snapshot(self) -> dict:
        now = self._clock()
        with self._tx() as conn:
            pii_rows = conn.execute(
                "SELECT dept_id, COUNT(*) FROM audit_logs WHERE event_type = 'pii_blocked' GROUP BY dept_id"
            ).fetchall()
            active_res = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount_usd), 0) FROM budget_reservations WHERE expires_at > %s",
                (now,),
            ).fetchone()
            expired_res = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount_usd), 0) FROM budget_reservations WHERE expires_at <= %s",
                (now,),
            ).fetchone()
            rotations = conn.execute(
                "SELECT dept_id, COUNT(*) FROM audit_logs WHERE event_type = 'key_rotated' GROUP BY dept_id"
            ).fetchall()
        return {
            "pii_blocked_by_dept": {r[0]: int(r[1]) for r in pii_rows},
            "key_rotations_by_dept": {r[0]: int(r[1]) for r in rotations},
            "active_reservations_count": int(active_res[0]),
            "active_reservations_usd": float(money(active_res[1])),
            "expired_reservations_count": int(expired_res[0]),
            "expired_reservations_usd": float(money(expired_res[1])),
        }

    def ping(self) -> bool:
        try:
            with self._tx() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except StoreUnavailable:
            return False

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()


# ---------------------------------------------------------------------------
# SQLite (local tests / dev without PostgreSQL) — identical contract & semantics
# ---------------------------------------------------------------------------
SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS departments (
    dept_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    monthly_budget_usd TEXT NOT NULL,
    spent_usd TEXT NOT NULL DEFAULT '0',
    reserved_usd TEXT NOT NULL DEFAULT '0',
    is_active INTEGER NOT NULL DEFAULT 1,
    budget_month TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dept_id TEXT NOT NULL REFERENCES departments(dept_id),
    key_hash TEXT NOT NULL UNIQUE,
    key_prefix TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS budget_reservations (
    request_id TEXT PRIMARY KEY,
    dept_id TEXT NOT NULL REFERENCES departments(dept_id),
    amount_usd TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS idempotency_records (
    dept_id TEXT NOT NULL REFERENCES departments(dept_id),
    idem_key TEXT NOT NULL,
    body_sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'completed',
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (dept_id, idem_key)
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    request_id TEXT NOT NULL,
    dept_id TEXT NOT NULL REFERENCES departments(dept_id),
    event_type TEXT NOT NULL,
    model_requested TEXT,
    model_used TEXT,
    cache_hit INTEGER NOT NULL DEFAULT 0,
    fallback INTEGER NOT NULL DEFAULT 0,
    pii_type TEXT,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    reserved_cost_usd TEXT NOT NULL DEFAULT '0',
    mock_cost_usd TEXT NOT NULL DEFAULT '0',
    saved_usd TEXT NOT NULL DEFAULT '0',
    status_code INTEGER NOT NULL,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    node TEXT
);
"""


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


_USAGE_COLUMNS = {
    "usage_source": "TEXT NOT NULL DEFAULT 'legacy'",
    "price_source": "TEXT NOT NULL DEFAULT 'legacy'",
    "estimated_charge_usd": "TEXT",
    "cached_input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "cache_created_tokens": "INTEGER NOT NULL DEFAULT 0",
}


class SQLiteStore:
    def __init__(self, path: str, busy_timeout_s: float = 30.0, clock: Callable[[], datetime] = utc_now):
        self._path = path
        self._busy_timeout_s = busy_timeout_s
        self._clock = clock
        self.simulate_outage = False  # test hook: emulate "PostgreSQL down"
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SQLITE_SCHEMA)
            # Upgrade existing local ledgers without changing historical rows.
            conn.execute("BEGIN IMMEDIATE")
            present = {row[1] for row in conn.execute("PRAGMA table_info(audit_logs)")}
            for column, spec in _USAGE_COLUMNS.items():
                if column not in present:
                    conn.execute(f"ALTER TABLE audit_logs ADD COLUMN {column} {spec}")
            conn.commit()
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self._path, timeout=self._busy_timeout_s, isolation_level=None, check_same_thread=False
        )
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def _tx(self, write: bool = True) -> Iterator[sqlite3.Connection]:
        if self.simulate_outage:
            raise StoreUnavailable("simulated outage")
        try:
            conn = self._connect()
        except sqlite3.Error as exc:
            raise StoreUnavailable(type(exc).__name__) from None
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.execute("COMMIT")
        except (BudgetExceeded, UnknownDepartment):
            conn.execute("ROLLBACK")
            raise
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise StoreUnavailable(type(exc).__name__) from None
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def seed_demo(self, budgets: dict[str, Decimal] | None = None) -> None:
        budgets = budgets or {}
        cur_month = self._clock().strftime("%Y-%m")
        with self._tx() as conn:
            for dept_id, name, budget in DEMO_DEPARTMENTS:
                conn.execute(
                    "INSERT OR IGNORE INTO departments (dept_id, display_name, monthly_budget_usd, budget_month) "
                    "VALUES (?, ?, ?, ?)",
                    (dept_id, name, str(money(budgets.get(dept_id, budget))), cur_month),
                )
                key = demo_key(dept_id)
                conn.execute(
                    "INSERT OR IGNORE INTO api_keys (dept_id, key_hash, key_prefix) VALUES (?, ?, ?)",
                    (dept_id, hash_key(key), key_prefix(key)),
                )

    @staticmethod
    def _read_budget(conn: sqlite3.Connection, dept_id: str) -> DeptBudget:
        row = conn.execute(
            "SELECT monthly_budget_usd, spent_usd, reserved_usd, budget_month FROM departments WHERE dept_id = ?",
            (dept_id,),
        ).fetchone()
        if row is None:
            raise UnknownDepartment(dept_id)
        return DeptBudget(dept_id, money(row[0]), money(row[1]), money(row[2]), row[3] or "")

    @staticmethod
    def _write_budget(conn: sqlite3.Connection, b: DeptBudget) -> None:
        conn.execute(
            "UPDATE departments SET spent_usd = ?, reserved_usd = ?, budget_month = ?, "
            "updated_at = CURRENT_TIMESTAMP WHERE dept_id = ?",
            (str(money(b.spent_usd)), str(money(b.reserved_usd)), b.budget_month, b.dept_id),
        )

    @staticmethod
    def _audit(conn: sqlite3.Connection, audit: AuditRecord) -> None:
        conn.execute(f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['?'] * _AUDIT_COUNT)})", audit.values())

    def authenticate(self, key_hash: str) -> str | None:
        now_s = _iso(self._clock())
        with self._tx(write=False) as conn:
            row = conn.execute(
                "SELECT k.dept_id FROM api_keys k JOIN departments d ON d.dept_id = k.dept_id "
                "WHERE k.key_hash = ? AND k.is_active = 1 AND d.is_active = 1 "
                "AND (k.expires_at IS NULL OR k.expires_at > ?)",
                (key_hash, now_s),
            ).fetchone()
        return row[0] if row else None

    def reserve(
        self,
        dept_id: str,
        amount: Decimal,
        *,
        request_id: str | None = None,
        ttl_s: int = 30,
    ) -> DeptBudget:
        amount = money(amount)
        now = self._clock()
        now_s = _iso(now)
        cur_month = now.strftime("%Y-%m")
        exp_s = _iso(now + timedelta(seconds=max(1, ttl_s)))
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            if b.budget_month and b.budget_month != cur_month:
                conn.execute("DELETE FROM budget_reservations WHERE dept_id = ?", (dept_id,))
                b.spent_usd = Decimal(0)
                b.reserved_usd = Decimal(0)
                b.budget_month = cur_month
                self._write_budget(conn, b)
            else:
                if not b.budget_month:
                    b.budget_month = cur_month
                expired = conn.execute(
                    "SELECT request_id, amount_usd FROM budget_reservations WHERE dept_id = ? AND expires_at <= ?",
                    (dept_id, now_s),
                ).fetchall()
                if expired:
                    reaped = money(sum(money(r[1]) for r in expired))
                    conn.execute(
                        "DELETE FROM budget_reservations WHERE dept_id = ? AND expires_at <= ?",
                        (dept_id, now_s),
                    )
                    b.reserved_usd = max(Decimal(0), b.reserved_usd - reaped)
                    self._write_budget(conn, b)

            if b.spent_usd + b.reserved_usd + amount > b.monthly_budget_usd:
                raise BudgetExceeded(b, amount)
            b.reserved_usd += amount
            self._write_budget(conn, b)
            if request_id:
                conn.execute(
                    "INSERT OR IGNORE INTO budget_reservations (request_id, dept_id, amount_usd, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (request_id, dept_id, str(amount), now_s, exp_s),
                )
        return b

    def settle(
        self,
        dept_id: str,
        reserved: Decimal,
        actual: Decimal,
        audit: AuditRecord,
        *,
        request_id: str | None = None,
    ) -> DeptBudget:
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            if request_id is not None:
                row_r = conn.execute(
                    "SELECT amount_usd FROM budget_reservations WHERE request_id = ?", (request_id,)
                ).fetchone()
                if row_r is not None:
                    conn.execute("DELETE FROM budget_reservations WHERE request_id = ?", (request_id,))
                    dec_reserved = money(row_r[0])
                else:
                    dec_reserved = Decimal(0)
            else:
                dec_reserved = money(reserved)
            b.reserved_usd = max(Decimal(0), b.reserved_usd - dec_reserved)
            max_allowed = max(Decimal(0), b.monthly_budget_usd - b.reserved_usd)
            b.spent_usd = min(max_allowed, b.spent_usd + money(actual))
            self._write_budget(conn, b)
            self._audit(conn, audit)
        return b

    def release(
        self,
        dept_id: str,
        reserved: Decimal,
        audit: AuditRecord | None = None,
        *,
        request_id: str | None = None,
    ) -> DeptBudget:
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            if request_id is not None:
                row_r = conn.execute(
                    "SELECT amount_usd FROM budget_reservations WHERE request_id = ?", (request_id,)
                ).fetchone()
                if row_r is not None:
                    conn.execute("DELETE FROM budget_reservations WHERE request_id = ?", (request_id,))
                    dec_reserved = money(row_r[0])
                else:
                    dec_reserved = Decimal(0)
            else:
                dec_reserved = money(reserved)
            b.reserved_usd = max(Decimal(0), b.reserved_usd - dec_reserved)
            self._write_budget(conn, b)
            if audit is not None:
                self._audit(conn, audit)
        return b

    def reap_expired_reservations(self, node: str | None = None) -> dict[str, int]:
        now_s = _iso(self._clock())
        counts: dict[str, int] = {}
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT request_id, dept_id, amount_usd FROM budget_reservations WHERE expires_at <= ? ORDER BY dept_id",
                (now_s,),
            ).fetchall()
            if not rows:
                return counts
            by_dept: dict[str, list[tuple[str, Decimal]]] = {}
            for req_id, dept_id, amt in rows:
                by_dept.setdefault(dept_id, []).append((req_id, money(amt)))
            conn.execute("DELETE FROM budget_reservations WHERE expires_at <= ?", (now_s,))
            for dept_id, items in by_dept.items():
                b = self._read_budget(conn, dept_id)
                total = money(sum(amt for _, amt in items))
                b.reserved_usd = max(Decimal(0), b.reserved_usd - total)
                self._write_budget(conn, b)
                for req_id, amt in items:
                    self._audit(
                        conn,
                        AuditRecord(
                            request_id=req_id or uuid.uuid4().hex,
                            dept_id=dept_id,
                            event_type="reservation_reaped",
                            status_code=200,
                            reserved_cost_usd=amt,
                            node=node,
                        ),
                    )
                counts[dept_id] = len(items)
        return counts

    def claim_idempotency(
        self, dept_id: str, idem_key: str, body_sha256: str, lock_ttl_s: int = 60
    ) -> tuple[str, int | None, str | None]:
        now = self._clock()
        now_s = _iso(now)
        exp_s = _iso(now + timedelta(seconds=max(5, lock_ttl_s)))
        with self._tx() as conn:
            conn.execute(
                "DELETE FROM idempotency_records WHERE dept_id = ? AND idem_key = ? AND expires_at <= ?",
                (dept_id, idem_key, now_s),
            )
            cur = conn.execute(
                "INSERT OR IGNORE INTO idempotency_records "
                "(dept_id, idem_key, body_sha256, status, status_code, response_json, created_at, expires_at) "
                "VALUES (?, ?, ?, 'in_progress', 0, '', ?, ?)",
                (dept_id, idem_key, body_sha256, now_s, exp_s),
            )
            if cur.rowcount == 1:
                return ("claimed", None, None)
            row = conn.execute(
                "SELECT body_sha256, status, status_code, response_json FROM idempotency_records "
                "WHERE dept_id = ? AND idem_key = ?",
                (dept_id, idem_key),
            ).fetchone()
        if row is None:
            return ("in_progress", None, None)
        existing_hash, status, st_code, resp_json = (row[0] or "").strip(), row[1], int(row[2]), row[3]
        if existing_hash and body_sha256 and existing_hash != body_sha256:
            return ("mismatch", None, None)
        if status == "in_progress":
            return ("in_progress", None, None)
        return ("completed", st_code, resp_json)

    def release_idempotency(self, dept_id: str, idem_key: str) -> None:
        with self._tx() as conn:
            conn.execute(
                "DELETE FROM idempotency_records WHERE dept_id = ? AND idem_key = ? AND status = 'in_progress'",
                (dept_id, idem_key),
            )

    def get_idempotency(self, dept_id: str, idem_key: str) -> tuple[int, str] | None:
        now_s = _iso(self._clock())
        with self._tx(write=False) as conn:
            row = conn.execute(
                "SELECT status_code, response_json FROM idempotency_records "
                "WHERE dept_id = ? AND idem_key = ? AND status = 'completed' AND expires_at > ?",
                (dept_id, idem_key, now_s),
            ).fetchone()
        return (int(row[0]), row[1]) if row else None

    def save_idempotency(
        self,
        dept_id: str,
        idem_key: str,
        status_code: int,
        response_json: str,
        ttl_s: int = 3600,
        *,
        body_sha256: str = "",
    ) -> None:
        now = self._clock()
        now_s = _iso(now)
        exp_s = _iso(now + timedelta(seconds=max(1, ttl_s)))
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO idempotency_records "
                "(dept_id, idem_key, body_sha256, status, status_code, response_json, created_at, expires_at) "
                "VALUES (?, ?, ?, 'completed', ?, ?, ?, ?) "
                "ON CONFLICT(dept_id, idem_key) DO UPDATE SET status = 'completed', "
                "body_sha256 = CASE WHEN excluded.body_sha256 <> '' THEN excluded.body_sha256 ELSE idempotency_records.body_sha256 END, "
                "status_code = excluded.status_code, response_json = excluded.response_json, expires_at = excluded.expires_at",
                (dept_id, idem_key, body_sha256, status_code, response_json, now_s, exp_s),
            )

    def insert_audit(self, audit: AuditRecord) -> None:
        with self._tx() as conn:
            self._audit(conn, audit)

    def rotate_key(
        self,
        dept_id: str,
        new_key_hash: str,
        new_key_prefix: str,
        audit: AuditRecord,
        *,
        grace_seconds: int = 0,
    ) -> int:
        now = self._clock()
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM departments WHERE dept_id = ?", (dept_id,)).fetchone() is None:
                raise UnknownDepartment(dept_id)
            if grace_seconds > 0:
                exp_s = _iso(now + timedelta(seconds=grace_seconds))
                cur = conn.execute(
                    "UPDATE api_keys SET expires_at = CASE "
                    "WHEN expires_at IS NULL OR expires_at > ? THEN ? ELSE expires_at END "
                    "WHERE dept_id = ? AND is_active = 1",
                    (exp_s, exp_s, dept_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE api_keys SET is_active = 0, revoked_at = CURRENT_TIMESTAMP "
                    "WHERE dept_id = ? AND is_active = 1",
                    (dept_id,),
                )
            revoked = cur.rowcount
            conn.execute(
                "INSERT INTO api_keys (dept_id, key_hash, key_prefix) VALUES (?, ?, ?)",
                (dept_id, new_key_hash, new_key_prefix),
            )
            self._audit(conn, audit)
        return revoked

    def get_budget(self, dept_id: str) -> DeptBudget:
        cur_month = self._clock().strftime("%Y-%m")
        with self._tx(write=False) as conn:
            b = self._read_budget(conn, dept_id)
        if b.budget_month and b.budget_month != cur_month:
            return DeptBudget(dept_id, b.monthly_budget_usd, Decimal(0), Decimal(0), cur_month)
        return b

    def budgets(self) -> list[DeptBudget]:
        with self._tx(write=False) as conn:
            rows = conn.execute(
                "SELECT dept_id, monthly_budget_usd, spent_usd, reserved_usd, budget_month "
                "FROM departments ORDER BY dept_id"
            ).fetchall()
        return [DeptBudget(r[0], money(r[1]), money(r[2]), money(r[3]), r[4] or "") for r in rows]

    def monthly_usage(self, dept_id: str | None) -> dict:
        with self._tx(write=False) as conn:
            return _monthly_usage(conn, self._clock(), dept_id, sqlite=True)

    def summary(self) -> list[dict]:
        with self._tx(write=False) as conn:
            rows = conn.execute(SUMMARY_SQL).fetchall()
        return _summary_rows(rows)

    def dept_usage(self, dept_id: str, recent_limit: int = 10) -> dict:
        b = self.get_budget(dept_id)
        with self._tx(write=False) as conn:
            agg = conn.execute(
                "SELECT "
                "COALESCE(SUM(CASE WHEN event_type IN ('completion', 'cache_hit') THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'cache_hit' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'pii_blocked' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type = 'budget_blocked' THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN fallback THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type='completion' THEN prompt_tokens ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN event_type='completion' THEN completion_tokens ELSE 0 END), 0), "
                "COALESCE(SUM(CAST(mock_cost_usd AS REAL)), 0), COALESCE(SUM(CAST(saved_usd AS REAL)), 0) "
                "FROM audit_logs WHERE dept_id = ?",
                (dept_id,),
            ).fetchone()
            recent_rows = conn.execute(
                "SELECT ts, event_type, model_used, cache_hit, fallback, pii_type, "
                "prompt_tokens, completion_tokens, mock_cost_usd, saved_usd, status_code, latency_ms "
                "FROM audit_logs WHERE dept_id = ? ORDER BY id DESC LIMIT ?",
                (dept_id, recent_limit),
            ).fetchall()
            name_row = conn.execute(
                "SELECT display_name FROM departments WHERE dept_id = ?", (dept_id,)
            ).fetchone()
        served, hits = int(agg[0]), int(agg[1])
        remaining = max(Decimal(0), b.monthly_budget_usd - b.spent_usd - b.reserved_usd)
        return {
            "dept_id": dept_id,
            "display_name": name_row[0] if name_row else dept_id,
            "budget_month": b.budget_month,
            "monthly_budget_usd": float(b.monthly_budget_usd),
            "spent_usd": float(b.spent_usd),
            "reserved_usd": float(b.reserved_usd),
            "remaining_usd": float(money(remaining)),
            "budget_used_ratio": round(b.ratio, 6),
            "requests_served": served,
            "cache_hits": hits,
            "cache_hit_rate": round(hits / served, 4) if served else 0.0,
            "pii_blocked": int(agg[2]),
            "budget_blocked": int(agg[3]),
            "fallbacks": int(agg[4]),
            "total_prompt_tokens": int(agg[5]),
            "total_completion_tokens": int(agg[6]),
            "total_tokens": int(agg[5]) + int(agg[6]),
            "mock_cost_usd": float(money(agg[7])),
            "mock_saved_usd": float(money(agg[8])),
            "recent_events": [
                {
                    "ts": str(r[0]),
                    "event_type": r[1],
                    "model_used": r[2],
                    "cache_hit": bool(r[3]),
                    "fallback": bool(r[4]),
                    "pii_type": r[5],
                    "prompt_tokens": int(r[6]),
                    "completion_tokens": int(r[7]),
                    "cost_usd": float(money(r[8])),
                    "saved_usd": float(money(r[9])),
                    "status_code": int(r[10]),
                    "latency_ms": int(r[11]),
                }
                for r in recent_rows
            ],
        }

    def security_snapshot(self) -> dict:
        now_s = _iso(self._clock())
        with self._tx(write=False) as conn:
            pii_rows = conn.execute(
                "SELECT dept_id, COUNT(*) FROM audit_logs WHERE event_type = 'pii_blocked' GROUP BY dept_id"
            ).fetchall()
            active_res = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(CAST(amount_usd AS REAL)), 0) FROM budget_reservations WHERE expires_at > ?",
                (now_s,),
            ).fetchone()
            expired_res = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(CAST(amount_usd AS REAL)), 0) FROM budget_reservations WHERE expires_at <= ?",
                (now_s,),
            ).fetchone()
            rotations = conn.execute(
                "SELECT dept_id, COUNT(*) FROM audit_logs WHERE event_type = 'key_rotated' GROUP BY dept_id"
            ).fetchall()
        return {
            "pii_blocked_by_dept": {r[0]: int(r[1]) for r in pii_rows},
            "key_rotations_by_dept": {r[0]: int(r[1]) for r in rotations},
            "active_reservations_count": int(active_res[0]),
            "active_reservations_usd": float(money(active_res[1])),
            "expired_reservations_count": int(expired_res[0]),
            "expired_reservations_usd": float(money(expired_res[1])),
        }

    def audit_rows(self) -> list[dict]:
        """Test helper: every audit row as a dict."""
        with self._tx(write=False) as conn:
            cur = conn.execute("SELECT * FROM audit_logs ORDER BY id")
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def ping(self) -> bool:
        try:
            with self._tx() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except StoreUnavailable:
            return False

    def close(self) -> None:
        pass


def build_store(settings) -> Store:
    if settings.store_backend == "sqlite":
        store = SQLiteStore(settings.sqlite_path)
        store.seed_demo()
        return store
    if settings.store_backend == "postgres":
        return PostgresStore(settings)
    raise ValueError(f"unknown STORE_BACKEND={settings.store_backend!r}")
