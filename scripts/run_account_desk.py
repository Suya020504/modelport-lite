"""Private desktop companion. No paid calls, logins, credential files or model prompts.

The public demo, gateway and container do not import this runner. The explicit
local launcher supplies a random viewer capability, never an upstream secret.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import partial
import getpass
import hmac
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sys
import time
import warnings

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from app.gateway.main import _csp_for
from app.gateway.usage_sync import Binding, REPORT_SECONDS, ReportAccount, SyncSettings, UsageSync, stamp
from scripts.account_sources import read_claude, read_codex, read_export

LOCAL = "127.0.0.1"


def interactive_link(provider: str) -> ReportAccount:
    """Deliberate operator action. Nothing supplied via command-line arguments or disk."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("A private interactive terminal is required.")
    what = "OpenAI 프로젝트" if provider == "openai" else "Claude 워크스페이스"
    with warnings.catch_warnings():
        # Never fall back to echoed stdin.
        warnings.simplefilter("error", getpass.GetPassWarning)
        identifier = getpass.getpass(what + " ID (입력 숨김) > ").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,100}", identifier) or identifier.lower().startswith(("sk-", "sk_")):
            raise ValueError("Invalid project or workspace ID.")
        token = getpass.getpass(what + "의 조직 비용 조회 키 (입력 숨김) > ").strip()
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ValueError("Check the reporting credential.")
    return ReportAccount(token, {identifier: Binding("personal")})


class Readers:
    """Only schedule work for a viewer. Each source has one in-flight read.

    A slow terminal must not block the other provider or the exchange rate.
    Dropping the last viewer naturally stops polling.
    """
    def __init__(self, sources, clock=time.monotonic):
        self.sources = sources
        self.clock = clock
        self.values = {}
        self.pending = {}
        self.due = {}

    async def collect(self, key, fn):
        try:
            result = await asyncio.wait_for(fn(), timeout=40)
        except Exception:
            # Never surface CLI output, provider diagnostics, file paths or tokens.
            result = {"state": "unavailable"}
        self.values[key] = {**result, "read_at": stamp(datetime.now(timezone.utc))}

    def snapshot(self):
        now = self.clock()
        data = {}
        for key, fn in self.sources.items():
            if not fn:
                data[key] = {"state": "unconfigured"}
                continue
            task = self.pending.get(key)
            if (not task or task.done()) and now >= self.due.get(key, 0):
                # A resumed tab must not reveal an old account after a long idle.
                if now >= self.due.get(key, 0) + REPORT_SECONDS:
                    self.values.pop(key, None)
                self.due[key] = now + REPORT_SECONDS
                self.pending[key] = asyncio.create_task(self.collect(key, fn))
            row = self.values.get(key, {"state": "pending"})
            data[key] = {**row, "refreshing": not self.pending[key].done()}
        return {"sources": data, "refresh_seconds": REPORT_SECONDS}

    async def close(self):
        for task in self.pending.values():
            task.cancel()
        await asyncio.gather(*self.pending.values(), return_exceptions=True)


def make_app(readers: Readers, viewer: str, port: int, sync: UsageSync | None = None):
    if len(viewer) < 32:
        raise ValueError("viewer capability required")
    page = Path(__file__).with_name("account_desk.html").read_text(encoding="utf8")
    policy = _csp_for(page)
    authority = f"{LOCAL}:{port}"

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await readers.close()
            if sync:
                await sync.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def private(request: Request, call_next):
        if (request.headers.get("host") != authority or not request.client or request.client.host != LOCAL
                or request.headers.get("origin", "http://" + authority) != "http://" + authority):
            return JSONResponse({"state": "forbidden"}, status_code=403, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                 "Content-Security-Policy": policy, "Cross-Origin-Resource-Policy": "same-origin",
                                 "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})
        return response

    @app.get("/")
    async def index():
        return HTMLResponse(page)

    @app.get("/v1/account")
    async def current(request: Request):
        given = request.headers.get("x-desk-viewer", "")
        if not hmac.compare_digest(given.encode(), viewer.encode()):
            return JSONResponse({"state": "access"}, status_code=401)
        return JSONResponse(readers.snapshot())

    return app


def _default_pty():
    # Optional existing installation only. Never run a package manager.
    if not os.environ.get("LOCALAPPDATA"):
        return None
    package = Path(os.environ["LOCALAPPDATA"]) / "Programs/orca/resources/node_modules/node-pty"
    return package if package.is_dir() else None


def make_readers(args, folder: Path, sync: UsageSync):
    node = shutil.which("node")
    pty = args.node_pty or _default_pty()
    codex = args.codex or shutil.which("codex")
    claude = args.claude or shutil.which("claude")
    return Readers({
        "codex": partial(read_codex, Path(codex).resolve(), folder) if codex else None,
        "claude": partial(read_claude, Path(node), Path(pty).resolve(), Path(claude).resolve(), folder)
                  if claude and pty and node else None,
        "fx": sync.exchange if sync.config.fx != "offline" else None,
        "report": partial(sync.reports, "fleet") if sync.config.accounts else None,
        "export": partial(asyncio.to_thread, read_export, tuple(args.export)) if args.export else None,
    })


def write_launcher(folder: Path, port: int, viewer: str):
    # The fragment is never included in HTTP URLs. The page removes it immediately.
    file = folder / ("open-" + secrets.token_hex(5) + ".html")
    url = f"http://{LOCAL}:{port}/#{viewer}"
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8") as out:
        out.write('<!doctype html><html lang="ko"><meta charset="utf-8"><title>Suya AI Desk</title>'
                  '<meta name="referrer" content="no-referrer">'
                  f'<meta http-equiv="refresh" content="0;url={url}">'
                  f'<a href="{url}" rel="noreferrer">이 PC에서 내 사용량 열기</a></html>')
    return file


def main():
    parser = argparse.ArgumentParser(description="Run the private usage viewer on this PC only.")
    parser.add_argument("--port", type=int, default=8015)
    parser.add_argument("--codex", type=Path, help="Path to the installed Codex app-server executable")
    parser.add_argument("--claude", type=Path, help="Path to Claude Code")
    parser.add_argument("--node-pty", type=Path, help="Path to an already installed node-pty package")
    parser.add_argument("--export", type=Path, action="append", default=[], help="One OpenAI project CSV, repeat per file")
    parser.add_argument("--company", action="store_true", help="Read configured METER_* organization reports")
    parser.add_argument("--connect", action="append", choices=("openai", "anthropic"), default=[],
                        help="Enter a project/workspace ID and reporting credential in a private terminal")
    parser.add_argument("--offline-fx", action="store_true", help="Display USD without making an exchange request")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Select a non-privileged loopback port.")
    if any(p.resolve().is_relative_to(ROOT) for p in args.export):
        parser.error("Keep personal exports outside the repository.")
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local/share"))
    folder = base / "SuyaAI-Desk" / "viewer"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    viewer = secrets.token_urlsafe(32)
    cfg = SyncSettings.from_env() if args.company else SyncSettings(fx="frankfurter")
    if args.connect:
        if args.company or len(set(args.connect)) != len(args.connect):
            parser.error("Select either --company or one --connect per provider.")
        try:
            accounts = {provider: interactive_link(provider) for provider in args.connect}
        except (ValueError, OSError, EOFError, getpass.GetPassWarning):
            parser.error("Use a private terminal. Check the account ID and reporting access.")
        cfg = SyncSettings(accounts, fx="frankfurter")
    if args.offline_fx:
        cfg = SyncSettings(accounts=cfg.accounts, fx="offline")
    sync = UsageSync(cfg)
    app = make_app(make_readers(args, folder, sync), viewer, args.port, sync)
    with socket.create_server((LOCAL, args.port)) as listener:
        launcher = write_launcher(folder, args.port, viewer)
        print(f"Open locally: {launcher}", flush=True)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, proxy_headers=False))
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
