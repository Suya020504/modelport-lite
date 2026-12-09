"""Launch ModelPort Lite locally using untracked `.env` (Live OpenAI GPT-6 + Claude + PydanticAI) or Mock fallback.

Usage:
    python scripts/run_live_local.py
Then open:
    http://127.0.0.1:8000/
"""

from __future__ import annotations

import os
import sys
import threading
import time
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


def main() -> None:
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
    print(" ModelPort Lite Local Server Ready")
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
