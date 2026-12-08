"""Gateway settings loaded from environment variables.

Secrets (DB/Redis passwords, admin key) are ONLY read from the environment
(injected via an untracked `.env` / systemd EnvironmentFile, chmod 600).
There are no secret defaults in code (W07 fail-fast rule).
"""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field
from decimal import Decimal

# Mock pricing table (explicitly SYNTHETIC — SPEC.md 3, Step 4).
# USD per 1M tokens.
DEFAULT_PRICES_PER_1M: dict[str, Decimal] = {
    "frontier": Decimal("3.00"),
    "sllm": Decimal("0.40"),
}

SUPPORTED_MODELS = ("frontier", "sllm")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    node_name: str = field(default_factory=socket.gethostname)
    policy_ver: str = "p1"
    admin_key: str | None = None

    # Store backend: "postgres" (production) or "sqlite" (local dev/tests only)
    store_backend: str = "postgres"
    pg_host: str = "data-core"
    pg_port: int = 5432
    pg_user: str = "modelport"
    pg_password: str | None = None
    pg_db: str = "modelport"
    pg_pool_max: int = 10
    pg_connect_timeout_s: float = 2.0
    sqlite_path: str = "modelport-dev.sqlite3"

    # Redis cache
    cache_enabled: bool = True
    cache_ttl_s: int = 600
    redis_host: str = "data-core"
    redis_port: int = 6379
    redis_password: str | None = None
    redis_db: int = 0
    redis_timeout_s: float = 0.25
    redis_breaker_s: float = 5.0

    # Upstream mock models
    mock_frontier_url: str = "http://mock-frontier:8001"
    mock_sllm_url: str = "http://mock-sllm:8002"
    mock_fault_token: str | None = None
    frontier_timeout_s: float = 1.5
    sllm_timeout_s: float = 3.0
    max_completion_tokens: int = 256
    max_prompt_chars: int = 8000

    # Red-team hardened FinOps & reliability controls
    # Soft-Cap Auto-Downgrade: when enabled and a dept reaches >= soft_budget_ratio
    # (e.g. 0.80 = 80%), `frontier` requests automatically route to `sllm` (7.5x cheaper)
    # to preserve continuity before Hard Cap 100% HTTP 429.
    soft_budget_downgrade: bool = False
    soft_budget_ratio: float = 0.80
    reservation_ttl_s: int = 30
    idempotency_ttl_s: int = 3600

    prices_per_1m: dict[str, Decimal] = field(default_factory=lambda: dict(DEFAULT_PRICES_PER_1M))

    def price_per_token(self, model: str) -> Decimal:
        return self.prices_per_1m[model] / Decimal(1_000_000)

    @classmethod
    def from_env(cls) -> "Settings":
        backend = os.getenv("STORE_BACKEND", "postgres").strip().lower()
        pg_password = os.getenv("PG_PASSWORD") or None
        if backend == "postgres" and not pg_password:
            # Fail fast: never fall back to a default DB password.
            raise RuntimeError("PG_PASSWORD must be injected via environment (no default).")
        prices = dict(DEFAULT_PRICES_PER_1M)
        if os.getenv("PRICE_FRONTIER_PER_1M"):
            prices["frontier"] = Decimal(os.environ["PRICE_FRONTIER_PER_1M"])
        if os.getenv("PRICE_SLLM_PER_1M"):
            prices["sllm"] = Decimal(os.environ["PRICE_SLLM_PER_1M"])
        return cls(
            node_name=os.getenv("NODE_NAME") or socket.gethostname(),
            policy_ver=os.getenv("POLICY_VER", "p1"),
            admin_key=os.getenv("ADMIN_KEY") or None,
            store_backend=backend,
            pg_host=os.getenv("PG_HOST", "data-core"),
            pg_port=_env_int("PG_PORT", 5432),
            pg_user=os.getenv("PG_USER", "modelport"),
            pg_password=pg_password,
            pg_db=os.getenv("PG_DB", "modelport"),
            pg_pool_max=_env_int("PG_POOL_MAX", 10),
            pg_connect_timeout_s=_env_float("PG_CONNECT_TIMEOUT_S", 2.0),
            sqlite_path=os.getenv("SQLITE_PATH", "modelport-dev.sqlite3"),
            cache_enabled=_env_bool("CACHE_ENABLED", True),
            cache_ttl_s=_env_int("CACHE_TTL_S", 600),
            redis_host=os.getenv("REDIS_HOST", "data-core"),
            redis_port=_env_int("REDIS_PORT", 6379),
            redis_password=os.getenv("REDIS_PASSWORD") or None,
            redis_db=_env_int("REDIS_DB", 0),
            redis_timeout_s=_env_float("REDIS_TIMEOUT_S", 0.25),
            redis_breaker_s=_env_float("REDIS_BREAKER_S", 5.0),
            mock_frontier_url=os.getenv("MOCK_FRONTIER_URL", "http://mock-frontier:8001"),
            mock_sllm_url=os.getenv("MOCK_SLLM_URL", "http://mock-sllm:8002"),
            mock_fault_token=os.getenv("MOCK_FAULT_TOKEN") or None,
            frontier_timeout_s=_env_float("FRONTIER_TIMEOUT_S", 1.5),
            sllm_timeout_s=_env_float("SLLM_TIMEOUT_S", 3.0),
            max_completion_tokens=_env_int("MAX_COMPLETION_TOKENS", 256),
            max_prompt_chars=_env_int("MAX_PROMPT_CHARS", 8000),
            soft_budget_downgrade=_env_bool("SOFT_BUDGET_DOWNGRADE", False),
            soft_budget_ratio=_env_float("SOFT_BUDGET_RATIO", 0.80),
            reservation_ttl_s=_env_int("RESERVATION_TTL_S", 30),
            idempotency_ttl_s=_env_int("IDEMPOTENCY_TTL_S", 3600),
            prices_per_1m=prices,
        )
