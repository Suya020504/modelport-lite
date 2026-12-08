"""Launch ModelPort Lite locally using untracked `.env` (Live OpenAI + Claude + PydanticAI) or Mock fallback.

Usage:
    python scripts/run_live_local.py
Then open:
    http://127.0.0.1:8000/
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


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
    os.environ.setdefault("CACHE_ENABLED", "false")
    os.environ.setdefault("SOFT_BUDGET_DOWNGRADE", "true")
    os.environ.setdefault("NODE_NAME", "local-edge-1")

    from app.gateway.config import Settings
    from app.gateway.main import create_app

    settings = Settings.from_env()
    labels = settings.active_provider_labels()
    host = os.getenv("LOCAL_HOST", "127.0.0.1")
    port = int(os.getenv("LOCAL_PORT", "8000"))

    print("==========================================================")
    print(" ModelPort Lite Local Server Ready")
    print(f" URL            : http://{host}:{port}/")
    print(f" .env Loaded    : {'yes (gitignored)' if loaded else 'no (mock defaults)'}")
    print(f" Upstream Mode  : {settings.upstream_mode.upper()} ({labels['frontier']} -> fallback {labels['sllm']})")
    print(f" SRE Agent      : PydanticAI HITL ({settings.agent_model})")
    print(f" Admin Console  : {'X-Admin-Key enabled (see local .env)' if settings.admin_key else 'disabled'}")
    print("==========================================================")

    app = create_app(settings=settings)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
