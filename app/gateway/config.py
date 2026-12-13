"""Gateway settings loaded from environment variables.

Secrets (DB/Redis passwords, admin key) are ONLY read from the environment
(injected via an untracked `.env` / systemd EnvironmentFile, chmod 600).
There are no secret defaults in code (W07 fail-fast rule).
"""

from __future__ import annotations

import logging
import os
import socket
from dataclasses import dataclass, field
from decimal import Decimal

from .usage_sync import SyncSettings

log = logging.getLogger("modelport.config")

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

    # Upstream models ("mock" = deterministic 0-cost default; "live" = OpenAI frontier + Anthropic sLLM)
    sync: SyncSettings = field(default_factory=SyncSettings, repr=False)
    upstream_mode: str = "mock"
    mock_frontier_url: str = "http://mock-frontier:8001"
    mock_sllm_url: str = "http://mock-sllm:8002"
    mock_fault_token: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-6.2-sol"
    anthropic_api_key: str | None = None
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_model: str = "claude-haiku-5-5"
    # PydanticAI AIOps SRE agent model: "deterministic" (0-key FunctionModel) | "auto" | "openai:..." | "anthropic:..."
    agent_model: str = "deterministic"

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

    def calculate_cost_usd(
        self,
        model_tier: str,
        upstream_name: str,
        prompt_tokens: int,
        completion_tokens: int,
        *,
        provider: str | None = None,
        cached_input_tokens: int = 0,
        cache_created_tokens: int = 0,
        cache_hour_tokens: int = 0,
    ) -> tuple[Decimal, str]:
        """Return (cost_usd, pricing_source). Uses open-source genai-prices in live mode when available."""
        if self.upstream_mode == "live":
            try:
                from genai_prices import Usage, calc_price

                provider = provider or ("openai" if model_tier == "frontier" else "anthropic")
                calc = calc_price(
                    Usage(input_tokens=prompt_tokens, output_tokens=completion_tokens,
                          cache_read_tokens=cached_input_tokens, cache_write_tokens=cache_created_tokens,
                          cache_write_1h_tokens=cache_hour_tokens),
                    model_ref=upstream_name,
                    provider_id=provider,
                )
                if calc.total_price is not None and calc.total_price >= 0:
                    return Decimal(str(calc.total_price)), "genai-prices"
            except Exception:  # noqa: BLE001 - fall back smoothly to tier table for newer/custom models
                pass
        total_tokens = prompt_tokens + completion_tokens
        label = "tier-table" if self.upstream_mode == "live" and provider != "mock" else "mock"
        return Decimal(total_tokens) * self.price_per_token(model_tier), label

    def active_provider_labels(self) -> dict[str, str]:
        if self.upstream_mode == "live":
            return {
                "frontier": f"openai:{self.openai_model}" if self.openai_api_key else "mock-frontier",
                "sllm": f"anthropic:{self.anthropic_model}" if self.anthropic_api_key else "mock-sllm",
            }
        return {"frontier": "mock-frontier", "sllm": "mock-sllm"}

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
        upstream_mode = os.getenv("UPSTREAM_MODE", "mock").strip().lower()
        if upstream_mode not in {"mock", "live"}:
            upstream_mode = "mock"
        default_timeout = 15.0 if upstream_mode == "live" else 1.5
        default_sllm_timeout = 15.0 if upstream_mode == "live" else 3.0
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
            upstream_mode=upstream_mode,
            sync=SyncSettings.from_env(),
            mock_frontier_url=os.getenv("MOCK_FRONTIER_URL", "http://mock-frontier:8001"),
            mock_sllm_url=os.getenv("MOCK_SLLM_URL", "http://mock-sllm:8002"),
            mock_fault_token=os.getenv("MOCK_FAULT_TOKEN") or None,
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-6.2-sol"),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            anthropic_base_url=os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
            anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"),
            agent_model=os.getenv("AGENT_MODEL", "deterministic").strip(),
            frontier_timeout_s=_env_float("FRONTIER_TIMEOUT_S", default_timeout),
            sllm_timeout_s=_env_float("SLLM_TIMEOUT_S", default_sllm_timeout),
            max_completion_tokens=_env_int("MAX_COMPLETION_TOKENS", 256),
            max_prompt_chars=_env_int("MAX_PROMPT_CHARS", 8000),
            soft_budget_downgrade=_env_bool("SOFT_BUDGET_DOWNGRADE", False),
            soft_budget_ratio=_env_float("SOFT_BUDGET_RATIO", 0.80),
            reservation_ttl_s=_env_int("RESERVATION_TTL_S", 30),
            idempotency_ttl_s=_env_int("IDEMPOTENCY_TTL_S", 3600),
            prices_per_1m=prices,
        )
