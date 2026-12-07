"""Persistence layer: department keys, concurrency-safe budget, audit log.

Two interchangeable implementations of the same contract:

* ``PostgresStore`` (production, VM3 data-core): psycopg 3 + connection pool.
  Budget reservation runs inside one transaction holding a row lock taken by
  ``SELECT ... FOR UPDATE`` on the department row, so concurrent gateway
  workers/nodes are serialised per department and can never overspend.

* ``SQLiteStore`` (local pytest / dev without PostgreSQL): every write
  transaction starts with ``BEGIN IMMEDIATE`` which takes the database write
  lock *before* the budget row is read — the same "lock, read, check, write,
  commit" semantics as ``SELECT ... FOR UPDATE``. Tests hammer it from many
  OS threads to prove the invariant ``spent + reserved <= budget``.

Any database error is surfaced as ``StoreUnavailable`` so the pipeline can
fail closed (HTTP 503). Raw prompts are never written: the audit table has no
prompt column at all.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterator, Protocol

from .demo_seed import DEMO_DEPARTMENTS, demo_key, hash_key, key_prefix

log = logging.getLogger("modelport.store")

MONEY_Q = Decimal("0.000000001")  # NUMERIC(18,9)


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
        )


AUDIT_COLUMNS = (
    "request_id, dept_id, event_type, model_requested, model_used, cache_hit, fallback, "
    "pii_type, prompt_tokens, completion_tokens, reserved_cost_usd, mock_cost_usd, "
    "saved_usd, status_code, latency_ms, node"
)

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


class Store(Protocol):
    def authenticate(self, key_hash: str) -> str | None: ...
    def reserve(self, dept_id: str, amount: Decimal) -> DeptBudget: ...
    def settle(self, dept_id: str, reserved: Decimal, actual: Decimal, audit: AuditRecord) -> DeptBudget: ...
    def release(self, dept_id: str, reserved: Decimal, audit: AuditRecord | None = None) -> DeptBudget: ...
    def insert_audit(self, audit: AuditRecord) -> None: ...
    def rotate_key(self, dept_id: str, new_key_hash: str, new_key_prefix: str, audit: AuditRecord) -> int: ...
    def get_budget(self, dept_id: str) -> DeptBudget: ...
    def budgets(self) -> list[DeptBudget]: ...
    def summary(self) -> list[dict]: ...
    def ping(self) -> bool: ...
    def close(self) -> None: ...


# ---------------------------------------------------------------------------
# PostgreSQL (production)
# ---------------------------------------------------------------------------
class PostgresStore:
    def __init__(self, settings):
        self._s = settings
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
            # pool.connection(): COMMIT on success, ROLLBACK on any exception
            with self._get_pool().connection() as conn:
                yield conn
        except (BudgetExceeded, UnknownDepartment):
            raise
        except (psycopg.Error, PoolTimeout, OSError) as exc:
            log.error("postgres unavailable: %s", type(exc).__name__)
            raise StoreUnavailable(type(exc).__name__) from None

    @staticmethod
    def _budget(dept_id: str, row) -> DeptBudget:
        return DeptBudget(dept_id, money(row[0]), money(row[1]), money(row[2]))

    def authenticate(self, key_hash: str) -> str | None:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT k.dept_id FROM api_keys k JOIN departments d ON d.dept_id = k.dept_id "
                "WHERE k.key_hash = %s AND k.is_active AND d.is_active",
                (key_hash,),
            ).fetchone()
        return row[0] if row else None

    def reserve(self, dept_id: str, amount: Decimal) -> DeptBudget:
        amount = money(amount)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT monthly_budget_usd, spent_usd, reserved_usd FROM departments "
                "WHERE dept_id = %s FOR UPDATE",
                (dept_id,),
            ).fetchone()
            if row is None:
                raise UnknownDepartment(dept_id)
            current = self._budget(dept_id, row)
            if current.spent_usd + current.reserved_usd + amount > current.monthly_budget_usd:
                raise BudgetExceeded(current, amount)  # -> ROLLBACK releases the row lock
            row = conn.execute(
                "UPDATE departments SET reserved_usd = reserved_usd + %s, updated_at = now() "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd",
                (amount, dept_id),
            ).fetchone()
        return self._budget(dept_id, row)

    def settle(self, dept_id: str, reserved: Decimal, actual: Decimal, audit: AuditRecord) -> DeptBudget:
        with self._tx() as conn:
            row = conn.execute(
                "UPDATE departments SET reserved_usd = GREATEST(0, reserved_usd - %s), "
                "spent_usd = spent_usd + %s, updated_at = now() "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd",
                (money(reserved), money(actual), dept_id),
            ).fetchone()
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * 16)})",
                audit.values(),
            )
        return self._budget(dept_id, row)

    def release(self, dept_id: str, reserved: Decimal, audit: AuditRecord | None = None) -> DeptBudget:
        with self._tx() as conn:
            row = conn.execute(
                "UPDATE departments SET reserved_usd = GREATEST(0, reserved_usd - %s), updated_at = now() "
                "WHERE dept_id = %s RETURNING monthly_budget_usd, spent_usd, reserved_usd",
                (money(reserved), dept_id),
            ).fetchone()
            if audit is not None:
                conn.execute(
                    f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * 16)})",
                    audit.values(),
                )
        return self._budget(dept_id, row)

    def insert_audit(self, audit: AuditRecord) -> None:
        with self._tx() as conn:
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * 16)})",
                audit.values(),
            )

    def rotate_key(self, dept_id: str, new_key_hash: str, new_key_prefix: str, audit: AuditRecord) -> int:
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM departments WHERE dept_id = %s FOR UPDATE", (dept_id,)).fetchone() is None:
                raise UnknownDepartment(dept_id)
            cur = conn.execute(
                "UPDATE api_keys SET is_active = FALSE, revoked_at = now() WHERE dept_id = %s AND is_active",
                (dept_id,),
            )
            revoked = cur.rowcount
            conn.execute(
                "INSERT INTO api_keys (dept_id, key_hash, key_prefix) VALUES (%s, %s, %s)",
                (dept_id, new_key_hash, new_key_prefix),
            )
            conn.execute(
                f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['%s'] * 16)})",
                audit.values(),
            )
        return revoked

    def get_budget(self, dept_id: str) -> DeptBudget:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT monthly_budget_usd, spent_usd, reserved_usd FROM departments WHERE dept_id = %s",
                (dept_id,),
            ).fetchone()
        if row is None:
            raise UnknownDepartment(dept_id)
        return self._budget(dept_id, row)

    def budgets(self) -> list[DeptBudget]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT dept_id, monthly_budget_usd, spent_usd, reserved_usd FROM departments ORDER BY dept_id"
            ).fetchall()
        return [self._budget(r[0], r[1:]) for r in rows]

    def summary(self) -> list[dict]:
        with self._tx() as conn:
            rows = conn.execute(SUMMARY_SQL).fetchall()
        return _summary_rows(rows)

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
# SQLite (local tests / dev without PostgreSQL) — same contract & semantics
# ---------------------------------------------------------------------------
SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS departments (
    dept_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    monthly_budget_usd TEXT NOT NULL,
    spent_usd TEXT NOT NULL DEFAULT '0',
    reserved_usd TEXT NOT NULL DEFAULT '0',
    is_active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dept_id TEXT NOT NULL REFERENCES departments(dept_id),
    key_hash TEXT NOT NULL UNIQUE,
    key_prefix TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TEXT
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


class SQLiteStore:
    def __init__(self, path: str, busy_timeout_s: float = 30.0):
        self._path = path
        self._busy_timeout_s = busy_timeout_s
        self.simulate_outage = False  # test hook: emulate "PostgreSQL down"
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SQLITE_SCHEMA)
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
            # Writers take the DB write lock BEFORE reading -> same effect as SELECT ... FOR UPDATE.
            # Read-only transactions use a deferred BEGIN (snapshot read, no lock contention).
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

    # -- seeding (tests / dev only) ----------------------------------------
    def seed_demo(self, budgets: dict[str, Decimal] | None = None) -> None:
        budgets = budgets or {}
        with self._tx() as conn:
            for dept_id, name, budget in DEMO_DEPARTMENTS:
                conn.execute(
                    "INSERT OR IGNORE INTO departments (dept_id, display_name, monthly_budget_usd) VALUES (?, ?, ?)",
                    (dept_id, name, str(money(budgets.get(dept_id, budget)))),
                )
                key = demo_key(dept_id)
                conn.execute(
                    "INSERT OR IGNORE INTO api_keys (dept_id, key_hash, key_prefix) VALUES (?, ?, ?)",
                    (dept_id, hash_key(key), key_prefix(key)),
                )

    @staticmethod
    def _read_budget(conn: sqlite3.Connection, dept_id: str) -> DeptBudget:
        row = conn.execute(
            "SELECT monthly_budget_usd, spent_usd, reserved_usd FROM departments WHERE dept_id = ?",
            (dept_id,),
        ).fetchone()
        if row is None:
            raise UnknownDepartment(dept_id)
        return DeptBudget(dept_id, money(row[0]), money(row[1]), money(row[2]))

    @staticmethod
    def _write_budget(conn: sqlite3.Connection, b: DeptBudget) -> None:
        conn.execute(
            "UPDATE departments SET spent_usd = ?, reserved_usd = ?, updated_at = CURRENT_TIMESTAMP "
            "WHERE dept_id = ?",
            (str(money(b.spent_usd)), str(money(b.reserved_usd)), b.dept_id),
        )

    @staticmethod
    def _audit(conn: sqlite3.Connection, audit: AuditRecord) -> None:
        conn.execute(f"INSERT INTO audit_logs ({AUDIT_COLUMNS}) VALUES ({', '.join(['?'] * 16)})", audit.values())

    def authenticate(self, key_hash: str) -> str | None:
        with self._tx(write=False) as conn:
            row = conn.execute(
                "SELECT k.dept_id FROM api_keys k JOIN departments d ON d.dept_id = k.dept_id "
                "WHERE k.key_hash = ? AND k.is_active = 1 AND d.is_active = 1",
                (key_hash,),
            ).fetchone()
        return row[0] if row else None

    def reserve(self, dept_id: str, amount: Decimal) -> DeptBudget:
        amount = money(amount)
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            if b.spent_usd + b.reserved_usd + amount > b.monthly_budget_usd:
                raise BudgetExceeded(b, amount)
            b.reserved_usd += amount
            self._write_budget(conn, b)
        return b

    def settle(self, dept_id: str, reserved: Decimal, actual: Decimal, audit: AuditRecord) -> DeptBudget:
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            b.reserved_usd = max(Decimal(0), b.reserved_usd - money(reserved))
            b.spent_usd += money(actual)
            self._write_budget(conn, b)
            self._audit(conn, audit)
        return b

    def release(self, dept_id: str, reserved: Decimal, audit: AuditRecord | None = None) -> DeptBudget:
        with self._tx() as conn:
            b = self._read_budget(conn, dept_id)
            b.reserved_usd = max(Decimal(0), b.reserved_usd - money(reserved))
            self._write_budget(conn, b)
            if audit is not None:
                self._audit(conn, audit)
        return b

    def insert_audit(self, audit: AuditRecord) -> None:
        with self._tx() as conn:
            self._audit(conn, audit)

    def rotate_key(self, dept_id: str, new_key_hash: str, new_key_prefix: str, audit: AuditRecord) -> int:
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM departments WHERE dept_id = ?", (dept_id,)).fetchone() is None:
                raise UnknownDepartment(dept_id)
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
        with self._tx(write=False) as conn:
            return self._read_budget(conn, dept_id)

    def budgets(self) -> list[DeptBudget]:
        with self._tx(write=False) as conn:
            rows = conn.execute(
                "SELECT dept_id, monthly_budget_usd, spent_usd, reserved_usd FROM departments ORDER BY dept_id"
            ).fetchall()
        return [DeptBudget(r[0], money(r[1]), money(r[2]), money(r[3])) for r in rows]

    def summary(self) -> list[dict]:
        with self._tx(write=False) as conn:
            rows = conn.execute(SUMMARY_SQL).fetchall()
        return _summary_rows(rows)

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
