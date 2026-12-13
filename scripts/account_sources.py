"""Optional, local-only readers. No browser sessions, transcripts, or model calls."""
from __future__ import annotations

import asyncio
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import re

from app.gateway.usage_sync import Bucket, _category, count, number

UTC = timezone.utc
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def cli_env() -> dict[str, str]:
    # No gateway settings, model keys, arbitrary plug-ins, NODE_OPTIONS or secrets
    # from the report process. The native tools handle their own signed-in account.
    allowed = {"USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR",
               "COMSPEC", "HOMEDRIVE", "HOMEPATH", "PATH", "PATHEXT", "PROGRAMFILES",
               "PROGRAMFILES(X86)", "PROGRAMDATA", "TMP", "TEMP", "TMPDIR", "LANG",
               "LC_ALL", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME",
               "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def codex_values(quota: dict, activity: dict, today: date) -> dict:
    limit = quota.get("rateLimits") or {}
    out = {}
    for key, minutes in (("week", 10080), ("five_hour", 300)):
        for field in ("primary", "secondary"):
            part = limit.get(field) or {}
            percent = part.get("usedPercent")
            if part.get("windowDurationMins") == minutes and type(percent) in (int, float) and 0 <= percent <= 100:
                out[key] = percent
                break
    days = {}
    for row in activity.get("dailyUsageBuckets") or []:
        day = date.fromisoformat(row["startDate"])
        if day < today.replace(day=1) or day > today:
            continue
        if day in days:
            raise ValueError("duplicate daily bucket")
        days[day] = count(row["tokens"])
    if days:
        out.update(tokens=sum(days.values()), first=min(days).isoformat(), through=max(days).isoformat())
    return {"state": "ok" if out else "unavailable", **out}


async def read_codex(exe: Path, folder: Path) -> dict:
    """Documented app-server RPC. Never request an access token or start a turn."""
    proc = await asyncio.create_subprocess_exec(
        str(exe), "app-server", "--stdio", cwd=folder, env=cli_env(),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW, limit=2_000_000,
    )

    async def rpc(i, method, params=None):
        msg = {"method": method}
        if i is not None:
            msg["id"] = i
        if params is not None:
            msg["params"] = params
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        await proc.stdin.drain()
        while i is not None:
            raw = await proc.stdout.readline()
            if not raw:
                raise OSError("account reader exited")
            result = json.loads(raw)
            if result.get("id") == i:
                return result.get("result") or {}

    async def sample():
        await rpc(0, "initialize", {"clientInfo": {"name": "suya_desk", "title": "Suya AI Desk", "version": "1.0"}})
        await rpc(None, "initialized")
        info = await rpc(1, "account/read", {"refreshToken": False})
        if (info.get("account") or {}).get("type") != "chatgpt":
            return {"state": "access"}
        limits = await rpc(2, "account/rateLimits/read")
        activity = await rpc(3, "account/usage/read")
        return codex_values(limits, activity, datetime.now(UTC).date())

    try:
        return await asyncio.wait_for(sample(), timeout=18)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.communicate(), timeout=3)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()


async def read_claude(node: Path, pty: Path, exe: Path, folder: Path) -> dict:
    """One read-only /usage check. Consume only the helper's validated counters."""
    helper = Path(__file__).with_name("claude_quota.cjs")
    result = await asyncio.to_thread(
        subprocess.run, [str(node), str(helper), str(pty), str(exe)],
        cwd=folder, env=cli_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, timeout=24, creationflags=_NO_WINDOW, check=True,
    )
    data = json.loads(result.stdout)
    percent = data.get("week")
    if data.get("state") == "ok" and type(percent) is int and 0 <= percent <= 100:
        return {"state": "ok", "week": percent}
    return {"state": "access" if data.get("state") == "access" else "unavailable"}


def _integer(raw: str | None) -> int:
    total = number(raw or 0)
    if total != total.to_integral_value():
        raise ValueError("nonintegral count")
    return count(int(total))


def read_export(files: tuple[Path, ...]) -> dict:
    """Read one explicitly selected set of OpenAI daily CSVs, not the download folder.

    Reject partial days, mixed periods, duplicate files, missing scopes, mismatched
    daily control totals, and user/key-level exports. Only return numeric aggregates.
    """
    seen = set()
    periods = []
    billing, control = {}, {}
    projects = set()
    organizations = set()
    meter = Bucket()
    for path in files:
        match = re.fullmatch(r"(cost|completions_usage|embeddings_usage)_\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d(?: \(\d+\))?\.csv",
                             path.name)
        if not match or path.is_symlink() or not path.is_file() or path.stat().st_size > 16_000_000:
            raise ValueError("invalid export")
        kind = match[1]
        days = set()
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields = reader.fieldnames or []
            if len(set(fields)) != len(fields):
                raise ValueError("invalid headers")
            if kind == "cost":
                # Both exports have the same header, including line_item.
                kind = "items" if any(r.get("line_item") or r.get("project_id") for r in reader) else "daily"
                stream.seek(0)
                reader = csv.DictReader(stream)
            if kind in seen:
                raise ValueError("duplicate export")
            seen.add(kind)
            for row in reader:
                if None in row or any(row.get(k) for k in ("api_key_id", "user_id", "user_email")):
                    raise ValueError("expected project-level export")
                if row.get("organization_id"):
                    organizations.add(row["organization_id"])
                    if len(organizations) > 1:
                        raise ValueError("mixed organizations")
                start, end = int(row["start_time"]), int(row["end_time"])
                if start % 86400 or end - start != 86400:
                    raise ValueError("expected UTC days")
                days.add(start)
                if kind == "daily":
                    if start in control or row.get("project_id") or row["amount_currency"].lower() != "usd":
                        raise ValueError("expected one daily USD total")
                    control[start] = number(row["amount_value"])
                    continue
                if not row.get("project_id"):
                    if any(number(row.get(k) or "0") for k in ("amount_value", "input_tokens", "output_tokens", "num_model_requests")):
                        raise ValueError("missing project")
                    continue
                projects.add(row["project_id"])
                if kind == "items":
                    if row["amount_currency"].lower() != "usd":
                        raise ValueError("expected USD")
                    amount = number(row["amount_value"])
                    category = _category(row["line_item"], row.get("quantity_unit"), row.get("token_type"))
                    meter.add_cost(amount, category, "general")
                    billing[start] = billing.get(start, Decimal(0)) + amount
                else:
                    if not {"input_tokens", "num_model_requests"}.issubset(fields):
                        raise ValueError("missing usage values")
                    inputs = _integer(row["input_tokens"])
                    requests = _integer(row["num_model_requests"])
                    if kind == "embeddings_usage":
                        meter.embedding += inputs
                        meter.embedding_requests += requests
                    else:
                        cache = _integer(row.get("input_cached_tokens"))
                        if cache > inputs:
                            raise ValueError("cache exceeds input")
                        meter.input += inputs
                        meter.output += _integer(row["output_tokens"])
                        meter.cached += cache
                        meter.requests += requests
        if not days or len(days) > 31 or max(days) - min(days) != (len(days) - 1) * 86400:
            raise ValueError("nonconsecutive days")
        periods.append(days)
    if ("items" not in seen or not projects or any(p != periods[0] for p in periods)
            or ("daily" in seen and any(billing.get(k, 0) != v for k, v in control.items()))):
        raise ValueError("inconsistent exports")
    first = datetime.fromtimestamp(min(periods[0]), UTC).date()
    last = datetime.fromtimestamp(max(periods[0]), UTC).date()
    data = meter.export("personal")
    return {"state": "file", "from": first.isoformat(), "through": last.isoformat(),
            "verified": bool(control), "has_usage": "completions_usage" in seen,
            "has_embeddings": "embeddings_usage" in seen, "data": data}
