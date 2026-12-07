"""Shared pytest fixtures.

The whole gateway runs in-process WITHOUT PostgreSQL, Redis or Docker:
  * store    -> SQLiteStore (BEGIN IMMEDIATE = same lock-then-check semantics
                as PostgreSQL SELECT ... FOR UPDATE)
  * cache    -> real RedisCache class backed by fakeredis (can be "unplugged")
  * upstream -> the real mock_llm FastAPI apps mounted through httpx ASGITransport
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.gateway.cache import RedisCache  # noqa: E402
from app.gateway.config import Settings  # noqa: E402
from app.gateway.demo_seed import demo_key  # noqa: E402
from app.gateway.main import create_app  # noqa: E402
from app.gateway.store import SQLiteStore  # noqa: E402
from app.mock_llm.main import MockState  # noqa: E402
from app.mock_llm.main import create_app as create_mock_app  # noqa: E402
from tests.fakes import FakeRedis, FakeServer  # noqa: E402

# Synthetic admin key used only inside the test process (never a real secret).
TEST_ADMIN_KEY = "test-admin-" + "x" * 8


class HostRouter(httpx.AsyncBaseTransport):
    """Routes http://mock-frontier/... and http://mock-sllm/... to in-process ASGI apps."""

    def __init__(self, apps: dict):
        self._transports = {host: httpx.ASGITransport(app=app) for host, app in apps.items()}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        transport = self._transports.get(request.url.host)
        if transport is None:
            raise httpx.ConnectError(f"no route to {request.url.host}", request=request)
        return await transport.handle_async_request(request)


@dataclass
class GatewayEnv:
    app: object
    client: httpx.AsyncClient
    store: SQLiteStore
    db_path: Path
    redis_server: FakeServer
    redis: FakeRedis
    frontier: MockState
    sllm: MockState
    settings: Settings

    @staticmethod
    def key(dept: str) -> str:
        return demo_key(dept)

    async def chat(self, key: str, prompt: str, model: str = "frontier", **extra) -> httpx.Response:
        return await self.client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": key},
            json={"model": model, "prompt": prompt, **extra},
        )

    def persisted_bytes(self) -> bytes:
        """Every byte written by the store (main DB + WAL), for 'never stored' checks."""
        data = b""
        for suffix in ("", "-wal", "-journal"):
            p = Path(str(self.db_path) + suffix)
            if p.exists():
                data += p.read_bytes()
        return data

    def redis_dump(self) -> bytes:
        blob = b""
        for k in self.redis.keys("*"):
            blob += k + b"=" + (self.redis.get(k) or b"") + b"\n"
        return blob


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def build_gateway(tmp_path):
    envs: list[GatewayEnv] = []

    def _build(
        budgets: dict[str, Decimal] | None = None,
        frontier_latency_ms: int = 0,
        frontier_timeout_s: float = 0.3,
        cache_enabled: bool = True,
    ) -> GatewayEnv:
        db_path = tmp_path / f"modelport-test-{len(envs)}.sqlite3"
        store = SQLiteStore(str(db_path))
        store.seed_demo(budgets)
        server = FakeServer()
        rclient = FakeRedis(server=server)
        cache = RedisCache(rclient, breaker_s=0)  # breaker disabled -> deterministic tests
        frontier = MockState("mock-frontier", base_latency_ms=frontier_latency_ms, jitter_ms=0,
                             unit_price_per_1m=3.0)
        sllm = MockState("mock-sllm", base_latency_ms=0, jitter_ms=0, unit_price_per_1m=0.4)
        transport = HostRouter(
            {"mock-frontier": create_mock_app(frontier, fault_token=""),
             "mock-sllm": create_mock_app(sllm, fault_token="")}
        )
        settings = Settings(
            node_name="test-node",
            admin_key=TEST_ADMIN_KEY,
            store_backend="sqlite",
            sqlite_path=str(db_path),
            cache_enabled=cache_enabled,
            mock_frontier_url="http://mock-frontier",
            mock_sllm_url="http://mock-sllm",
            frontier_timeout_s=frontier_timeout_s,
            sllm_timeout_s=2.0,
        )
        app = create_app(settings, store=store, cache=cache, upstream_transport=transport)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway", timeout=30)
        env = GatewayEnv(app, client, store, db_path, server, rclient, frontier, sllm, settings)
        envs.append(env)
        return env

    yield _build
    for env in envs:
        await env.client.aclose()
        await env.app.state.upstream.aclose()
