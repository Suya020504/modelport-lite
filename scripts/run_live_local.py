"""Launch Suya AI Desk locally using untracked `.env` (Live OpenAI GPT-6 + Claude + PydanticAI) or Mock fallback.

Usage:
    python scripts/run_live_local.py --demo  # isolated gateway and two local mock models
    python scripts/run_live_local.py
Then open:
    http://127.0.0.1:8000/
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


class _LocalTTLRedisClient:
    """Thread-safe in-process TTL cache client for zero-Redis local demos.

    Implements the exact `.get/.setex/.ping/.close` surface consumed by `RedisCache`,
    so department-isolated SHA-256 prompt caching (`X-ModelPort-Cache: HIT`, `$0`)
    works identically on a laptop without requiring a local Redis daemon.
    """

    def __init__(self) -> None:
        self._data: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            exp, val = entry
            if now >= exp:
                self._data.pop(key, None)
                return None
            return val

    def setex(self, key: str, ttl_s: int, val: str) -> bool:
        exp = time.monotonic() + max(1, int(ttl_s))
        with self._lock:
            self._data[key] = (exp, val)
        return True

    def ping(self) -> bool:
        return True

    def close(self) -> None:
        with self._lock:
            self._data.clear()


def _load_dotenv(path: Path) -> bool:
    if not path.exists():
        return False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
    return True


@contextmanager
def _demo_model(state, fault_token: str):
    """Keep the assigned loopback port reserved from bind through shutdown."""
    from app.mock_llm.main import create_app

    app = create_app(state=state, fault_token=fault_token)
    with _loopback_server(app, state.model_name) as url:
        yield url


@contextmanager
def _loopback_server(app, name: str):
    """Serve one app on an ephemeral loopback port for a local exercise."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError(f"Could not start {name}")
                time.sleep(0.02)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            worker.join(timeout=5)


def _run_demo(port: int = 8000, *, live_fx: bool = False) -> None:
    import httpx

    from app.gateway.cache import RedisCache
    from app.gateway.config import Settings
    from app.gateway.main import create_app
    from app.mock_llm.main import MockState
    from app.gateway.usage_sync import SyncSettings

    fault_token = secrets.token_urlsafe(24)
    small = MockState(model_name="mock-sllm", base_latency_ms=180, unit_price_per_1m=0.40)
    with (
        tempfile.TemporaryDirectory(prefix="modelport-demo-") as temp_dir,
        _demo_model(MockState(), fault_token) as frontier_url,
        _demo_model(small, fault_token) as sllm_url,
    ):
        settings = Settings(
            node_name="local-demo",
            sync=SyncSettings(fx="frankfurter" if live_fx else "offline"),
            store_backend="sqlite",
            sqlite_path=str(Path(temp_dir) / "demo.sqlite3"),
            admin_key="modelport-local-demo",  # Synthetic loopback demo only.
            upstream_mode="mock",
            agent_model="deterministic",
            soft_budget_downgrade=True,
            mock_frontier_url=frontier_url,
            mock_sllm_url=sllm_url,
            mock_fault_token=fault_token,
        )
        app = create_app(
            settings=settings,
            cache=RedisCache(_LocalTTLRedisClient()),
            upstream_transport=httpx.AsyncHTTPTransport(trust_env=False),
        )
        print(f"Suya AI Desk demo | http://127.0.0.1:{port}/ | temporary SQLite + local TTL cache")
        print(f"Synthetic demo admin key: {settings.admin_key}")
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Suya AI Desk console locally.")
    parser.add_argument("--demo", action="store_true", help="Start an isolated, offline mock demo.")
    parser.add_argument("--demo-port", type=int, help="Loopback port for --demo (default 8000)")
    parser.add_argument("--live-fx", action="store_true", help="Allow public USD/KRW quotes for the local demo.")
    args = parser.parse_args()
    if args.live_fx and not args.demo:
        parser.error("--live-fx requires --demo. For the regular gateway use METER_FX.")
    if args.demo_port is not None and not args.demo:
        parser.error("--demo-port requires --demo")
    if args.demo:
        port = args.demo_port if args.demo_port is not None else 8000
        if not 1 <= port <= 65535:
            parser.error("--demo-port must be between 1 and 65535")
        _run_demo(port, live_fx=args.live_fx)
        return

    loaded = _load_dotenv(REPO_ROOT / ".env")
    os.environ.setdefault("STORE_BACKEND", "sqlite")
    os.environ.setdefault("SQLITE_PATH", str(REPO_ROOT / "modelport-local-live.sqlite3"))
    os.environ.setdefault("CACHE_ENABLED", "true")
    os.environ.setdefault("SOFT_BUDGET_DOWNGRADE", "true")
    os.environ.setdefault("NODE_NAME", "local-edge-1")

    from app.gateway.cache import RedisCache
    from app.gateway.config import Settings
    from app.gateway.main import create_app

    settings = Settings.from_env()
    labels = settings.active_provider_labels()
    host = os.getenv("LOCAL_HOST", "127.0.0.1")
    port = int(os.getenv("LOCAL_PORT", "8000"))

    # Use in-process TTL cache when running locally without an explicit Redis host
    local_cache = None
    cache_label = "disabled"
    if settings.cache_enabled:
        if os.getenv("REDIS_HOST"):
            cache_label = f"redis://{settings.redis_host}:{settings.redis_port}"
        else:
            local_cache = RedisCache(_LocalTTLRedisClient(), breaker_s=settings.redis_breaker_s)
            cache_label = "in-process TTL (local demo mode, SHA-256 dept-isolated)"

    print("==========================================================")
    print(" Suya AI Desk Local Server Ready")
    print(f" URL            : http://{host}:{port}/")
    print(f" .env Loaded    : {'yes (gitignored)' if loaded else 'no (mock defaults)'}")
    print(f" Upstream Mode  : {settings.upstream_mode.upper()} ({labels['frontier']} -> fallback {labels['sllm']})")
    print(f" Prompt Cache   : {cache_label}")
    print(f" SRE Agent      : PydanticAI HITL ({settings.agent_model})")
    print(f" Admin Console  : {'X-Admin-Key enabled (see local .env)' if settings.admin_key else 'disabled'}")
    print("==========================================================")

    app = create_app(settings=settings, cache=local_cache)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
