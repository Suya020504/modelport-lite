"""Read-only aggregates from company-owned projects. Never transmit prompts or employee IDs.

The gateway measures its own completions immediately. Vendor reports are independent,
possibly delayed snapshots; their totals are never added to that ledger.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import httpx

from .demo_seed import DEMO_DEPARTMENTS

OPENAI = "https://api.openai.com/v1/organization/"
ANTHROPIC = "https://api.anthropic.com/v1/organizations/analytics/"
PURPOSES = frozenset({"general", "documents", "generation", "images", "audio", "search"})
UTC = timezone.utc
REPORT_SECONDS = 60
STALE_SECONDS = 15 * 60


def stamp(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Each project or workspace must belong to one team.")
        obj[key] = value
    return obj


@dataclass(frozen=True)
class Binding:
    dept: str
    purpose: str = "general"


def _parse_map(text: str) -> dict[str, Binding]:
    try:
        raw = json.loads(text or "{}", object_pairs_hook=_unique)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Check the department mapping format and duplicate IDs.") from None
    if not isinstance(raw, dict) or len(raw) > 100:
        raise ValueError("Provide a department mapping with at most 100 IDs.")
    known = {d[0] for d in DEMO_DEPARTMENTS}
    out = {}
    for identifier, assignment in raw.items():
        if isinstance(assignment, str):
            assignment = {"dept": assignment}
        if (not isinstance(assignment, dict) or set(assignment) - {"dept", "purpose"}
                or not re.fullmatch(r"[A-Za-z0-9_-]{2,100}", identifier)
                or identifier.lower().startswith(("sk-", "sk_"))):
            raise ValueError("Map project/workspace IDs, never API keys.")
        dept, purpose = assignment.get("dept"), assignment.get("purpose", "general")
        if not isinstance(dept, str) or dept not in known or not isinstance(purpose, str) or purpose not in PURPOSES:
            raise ValueError("Unknown department or workload in vendor mapping.")
        out[identifier] = Binding(dept, purpose)
    return out


@dataclass(frozen=True)
class ReportAccount:
    key: str = field(repr=False)
    members: dict[str, Binding] = field(repr=False)


@dataclass(frozen=True)
class SyncSettings:
    accounts: dict[str, ReportAccount] = field(default_factory=dict, repr=False)
    fx: str = "offline"
    rate_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> SyncSettings:
        accounts = {}
        for provider, key_var, map_var in (
            ("openai", "METER_OPENAI_ADMIN_KEY", "METER_OPENAI_PROJECTS"),
            ("anthropic", "METER_ANTHROPIC_ADMIN_KEY", "METER_ANTHROPIC_WORKSPACES"),
        ):
            members = _parse_map(os.getenv(map_var, ""))
            if members:
                accounts[provider] = ReportAccount(os.getenv(key_var, "").strip(), members)
        source = os.getenv("METER_FX", "frankfurter").strip().lower()
        if source not in ("frankfurter", "twelvedata", "offline"):
            raise ValueError("METER_FX must be frankfurter, twelvedata, or offline.")
        key = os.getenv("METER_TWELVE_KEY", "").strip() if source == "twelvedata" else ""
        return cls(accounts, source, key)


def number(raw: object) -> Decimal:
    if isinstance(raw, bool):
        raise ValueError("invalid amount")
    n = Decimal(str(raw))
    if not n.is_finite() or abs(n) > 10**12:
        raise ValueError("invalid amount")
    return n


def count(value: object) -> int:
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError("invalid usage count")
    return value


# Cost exports use labels such as "model, cache writes - 12hr". The API can
# additionally supply a quantity unit and token type. Keep unfamiliar fees
# separate, even if the name contains a word like "input" in another context.
_TOKEN_FEE = re.compile(
    r"(?:input|output|total tokens?|cached input|input cached|cache(?:d)? (?:reads?|writes?)(?: input)?"
    r"|input cache (?:read|write))(?: (?:\d+\s*(?:m|min|h|hr|hour)s?))?"
)


def _category(kind: str | None, unit: str | None = None, token_type: str | None = None) -> str:
    line = re.sub(r"[\s_()\-]+", " ", (kind or "").lower()).strip()
    unit = (unit or "").strip().lower()
    if unit == "images":
        return "image"
    # A token-priced image, tool or embedding is still that service.
    for cat, parts in (
        ("storage", ("storage", "vector store", "file hosting")),
        ("search", ("search", "retrieval", "web fetch", "browser")),
        ("code", ("code interpreter", "code execution", "session usage", "container", "sandbox")),
        ("embedding", ("embedding",)),
        ("image", ("image", "dall e")),
        ("media", ("audio", "speech", "transcri", "whisper", "video", "sora")),
    ):
        if any(part in line for part in parts):
            return cat
    label = line.rsplit(",", 1)[-1].strip()
    token = re.sub(r"[\s_-]+", " ", (token_type or "").lower()).strip()
    if (unit in {"token", "tokens", "1000_tokens"} or token == "total" or _TOKEN_FEE.fullmatch(token)
            or _TOKEN_FEE.fullmatch(label) or re.search(r"\b(?:tokens?|completions?|language|chat)\b", line)):
        return "language"
    return "other"


@dataclass
class Bucket:
    input: int = 0
    output: int = 0
    cached: int = 0
    requests: int = 0
    images: int = 0
    embedding: int = 0
    embedding_requests: int = 0
    image_requests: int = 0
    cost: dict[str, Decimal] = field(default_factory=dict)
    workloads: dict[str, Decimal] = field(default_factory=dict)
    documents: int = 0
    cost_rows: int = 0

    def add_cost(self, amount: Decimal, category: str, purpose: str):
        self.cost_rows += 1
        self.cost[category] = self.cost.get(category, Decimal(0)) + amount
        # Workload is a second view of the same cost, never another charge.
        self.workloads[purpose] = self.workloads.get(purpose, Decimal(0)) + amount

    def export(self, dept: str) -> dict:
        return {
            "dept_id": dept, "model_requests": self.requests,
            "input_tokens": self.input, "output_tokens": self.output,
            "total_tokens": self.input + self.output,
            "cached_input_tokens": self.cached, "images": self.images,
            "embedding_tokens": self.embedding, "document_requests": self.documents,
            "embedding_requests": self.embedding_requests, "image_requests": self.image_requests,
            "metered_requests": self.requests + self.embedding_requests + self.image_requests,
            "metered_tokens": self.input + self.output + self.embedding,
            "cost_usd": str(sum(self.cost.values(), Decimal(0))) if self.cost_rows else None,
            "categories_usd": {k: str(v) for k, v in self.cost.items()},
            "workloads_usd": {k: str(v) for k, v in self.workloads.items()},
        }


async def _fetch(client, url, headers, params):
    response = await client.get(url, headers=headers, params=params, follow_redirects=False)
    response.raise_for_status()
    data = response.json(parse_float=Decimal)
    if not isinstance(data, dict):
        raise ValueError("invalid provider response")
    return data


async def _pages(client, url, headers, params):
    pages = []
    seen = set()
    cursor = None
    for _ in range(50):
        query = list(params)
        if cursor:
            query.append(("page", cursor))
        page = await _fetch(client, url, headers, query)
        if not isinstance(page.get("data"), list) or type(page.get("has_more")) is not bool:
            raise ValueError("invalid page")
        pages.append(page)
        if not page["has_more"]:
            return pages
        cursor = page.get("next_page")
        if not isinstance(cursor, str) or not cursor or cursor in seen or len(cursor) > 4096:
            raise ValueError("invalid pagination")
        seen.add(cursor)
    raise ValueError("too many pages")


def _batched(keys, size=15):
    keys = sorted(keys)
    for i in range(0, len(keys), size):
        yield keys[i:i + size]


async def read_openai(client, account, start, end) -> dict:
    headers = {"Authorization": "Bearer " + account.key}
    teams = {b.dept: Bucket() for b in account.members.values()}
    for ids in _batched(account.members):
        base = [("start_time", int(start.timestamp())), ("end_time", int(end.timestamp())),
                ("bucket_width", "1d"), ("limit", "31"), ("group_by", "project_id")]
        base.extend(("project_ids", name) for name in ids)
        for kind in ("usage/completions", "usage/images", "usage/embeddings", "costs"):
            params = base + ([("group_by", "line_item")] if kind == "costs" else [])
            for page in await _pages(client, OPENAI + kind, headers, params):
                for bucket in page["data"]:
                    if not isinstance(bucket.get("results"), list):
                        raise ValueError("invalid bucket")
                    for row in bucket["results"]:
                        project = row.get("project_id")
                        if project not in ids:
                            continue
                        target = account.members[project]
                        meter = teams[target.dept]
                        if kind == "costs":
                            amount = row["amount"]
                            if (amount.get("currency") or "").upper() != "USD":
                                raise ValueError("expected USD")
                            category = _category(row.get("line_item"), row.get("quantity_unit"), row.get("token_type"))
                            meter.add_cost(number(amount["value"]), category, target.purpose)
                        elif kind == "usage/images":
                            meter.images += count(row["images"])
                            meter.image_requests += count(row.get("num_model_requests", 0))
                        elif kind == "usage/embeddings":
                            meter.embedding += count(row["input_tokens"])
                            meter.embedding_requests += count(row.get("num_model_requests", 0))
                        else:
                            requests = count(row["num_model_requests"])
                            inputs = count(row["input_tokens"])
                            cached = count(row.get("input_cached_tokens") or 0)
                            if cached > inputs:
                                raise ValueError("invalid cached token count")
                            meter.cached += cached
                            meter.requests += requests
                            meter.input += inputs
                            meter.output += count(row["output_tokens"])
                            if target.purpose == "documents":
                                meter.documents += requests
    return {"departments": [teams[k].export(k) for k in sorted(teams)], "through": None}


async def read_anthropic(client, account, start, end) -> dict:
    headers = {
        "x-api-key": account.key, "anthropic-version": "2023-06-01",
        "anthropic-beta": "analytics-usage-cost-2026-08-24",
    }
    teams = {b.dept: Bucket() for b in account.members.values()}
    dates = []
    for ids in _batched(account.members):
        base = [("starting_at", stamp(start)), ("ending_at", stamp(end)),
                ("group_by[]", "workspace_id"), ("limit", "100")]
        base.extend(("workspace_ids[]", name) for name in ids)
        for kind in ("usage", "cost"):
            params = base + ([("group_by[]", "cost_type")] if kind == "cost" else [])
            for page in await _pages(client, ANTHROPIC + kind, headers, params):
                refreshed = page.get("data_refreshed_at")
                if refreshed:
                    dates.append(datetime.fromisoformat(refreshed.replace("Z", "+00:00")).astimezone(UTC))
                for row in page["data"]:
                    group = row["group"]
                    workspace = group.get("workspace_id")
                    if workspace not in ids:
                        continue
                    target = account.members[workspace]
                    meter = teams[target.dept]
                    if kind == "cost":
                        charge = row["cost"]
                        if charge["currency"].upper() != "USD":
                            raise ValueError("expected USD")
                        # Anthropic Analytics reports decimal cents, not dollars.
                        category = _category(group.get("cost_type"), token_type=group.get("token_type"))
                        meter.add_cost(number(charge["amount"]) / 100, category, target.purpose)
                    else:
                        u = row["usage"]
                        outputs = count(u["output_tokens"])
                        inputs = count(u["total_tokens"]) - outputs
                        cached = count(u.get("cache_read_input_tokens") or 0)
                        if inputs < cached:
                            raise ValueError("invalid input breakdown")
                        meter.input += inputs
                        meter.output += outputs
                        meter.cached += cached
                        meter.requests += count(u["requests"])
                        if target.purpose == "documents":
                            meter.documents += u["requests"]
    return {"departments": [teams[k].export(k) for k in sorted(teams)],
            "through": stamp(min(dates)) if dates else None}


async def read_rate(client, cfg, now):
    """Only the public currency pair leaves the server. Never send model credentials."""
    if cfg.fx == "twelvedata":
        if not cfg.rate_key:
            raise PermissionError()
        body = await _fetch(client, "https://api.twelvedata.com/exchange_rate",
                            {"Authorization": "apikey " + cfg.rate_key}, {"symbol": "USD/KRW"})
        if body["symbol"] != "USD/KRW":
            raise ValueError("wrong pair")
        quote = datetime.fromtimestamp(count(body["timestamp"]), tz=UTC)
        if (quote - now).total_seconds() > 60:
            raise ValueError("future quote")
        as_of = stamp(quote)
        source = "Twelve Data"
    elif cfg.fx == "frankfurter":
        body = await _fetch(client, "https://api.frankfurter.dev/v2/rate/USD/KRW", {}, {})
        if (body["base"], body["quote"]) != ("USD", "KRW"):
            raise ValueError("wrong pair")
        quote = datetime.strptime(body["date"], "%Y-%m-%d").replace(tzinfo=UTC)
        if quote.date() > now.date():
            raise ValueError("future quote")
        as_of = quote.date().isoformat()
        source = "Frankfurter"
    else:
        raise ValueError("unknown exchange service")
    rate = number(body["rate"])
    if rate <= 0:
        raise ValueError("invalid quote")
    return {"usd_krw": str(rate), "as_of": as_of, "source": source,
            "delayed": (now - quote).total_seconds() > (180 if cfg.fx == "twelvedata" else 86400 * 4)}


def _error_code(err: Exception) -> str:
    if isinstance(err, httpx.HTTPStatusError):
        if err.response.status_code in (401, 403):
            return "access"
        if err.response.status_code == 429:
            return "rate_limit"
        return "remote"
    if isinstance(err, PermissionError):
        return "access"
    if isinstance(err, (httpx.TransportError, TimeoutError)):
        return "network"
    return "invalid_data"


class UsageSync:
    """Small per-worker read-through cache. Replace complete snapshots, never append.

    Daily vendor buckets can be revised. The previous full snapshot survives a
    temporary fault within the same month. Concurrent viewers share a download.
    """

    def __init__(self, config: SyncSettings, transport=None, clock: Callable = lambda: datetime.now(UTC)):
        self.config = config
        self.clock = clock
        self.client = httpx.AsyncClient(timeout=8, trust_env=False, transport=transport, follow_redirects=False)
        self._memo: dict[str, tuple[float, str, dict]] = {}
        self._locks = {name: asyncio.Lock() for name in ("fx", "openai", "anthropic")}

    async def close(self):
        await self.client.aclose()

    async def _snapshot(self, provider: str, force: bool = False):
        async with self._locks[provider]:
            now = self.clock().astimezone(UTC)
            month = "" if provider == "fx" else now.strftime("%Y-%m")
            last = self._memo.get(provider)
            if last and last[1] != month:
                last = None
            if last and now.timestamp() < last[0] and not force:
                return last[2]
            # A burst of manual refreshes shares one quote for five seconds.
            if last and force and provider == "fx" and now.timestamp() < last[0] - 55:
                return last[2]
            try:
                if provider == "fx":
                    result = await asyncio.wait_for(read_rate(self.client, self.config, now), timeout=10)
                else:
                    account = self.config.accounts[provider]
                    if not account.key:
                        raise PermissionError()
                    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                    read = read_openai if provider == "openai" else read_anthropic
                    result = await asyncio.wait_for(read(self.client, account, start, now), timeout=30)
                snapshot = {**result, "state": "ok", "checked_at": stamp(now), "attempted_at": stamp(now)}
            except (httpx.HTTPError, ValueError, KeyError, IndexError, InvalidOperation, TypeError, OverflowError,
                    AttributeError, TimeoutError, OSError) as err:
                error = _error_code(err)
                # A revoked permission must also hide any last-known vendor data.
                checked = last and last[2].get("checked_at")
                stale = (checked and error != "access" and
                         0 <= (now - datetime.fromisoformat(checked.replace("Z", "+00:00"))).total_seconds() <= STALE_SECONDS)
                snapshot = {
                    **(last[2] if stale else {}),
                    "state": "stale" if stale else "unavailable",
                    "error": error, "attempted_at": stamp(now),
                }
            ttl = 60 if provider == "fx" else REPORT_SECONDS
            if snapshot.get("error") == "rate_limit":
                ttl = 300
            self._memo[provider] = (now.timestamp() + ttl, month, snapshot)
            return snapshot

    async def exchange(self, *, force: bool = False):
        if self.config.fx == "offline":
            return {"state": "offline", "source": "classroom", "usd_krw": "1400", "as_of": None}
        return await self._snapshot("fx", force)

    async def reports(self, scope: str):
        current_month = self.clock().astimezone(UTC).strftime("%Y-%m")
        selected = [vendor for vendor, account in self.config.accounts.items()
                    if scope == "fleet" or any(x.dept == scope for x in account.members.values())]
        snapshots = await asyncio.gather(*(self._snapshot(name) for name in selected))
        data = []
        for name, snapshot in zip(selected, snapshots):
            rows = [row for row in snapshot.get("departments", []) if scope == "fleet" or row["dept_id"] == scope]
            data.append({**snapshot, "provider": name, "departments": rows})
        # Reconcile only disjoint upstream accounts. Never mix the gateway estimate,
        # subtract "savings", or add the document-allocation subtotal on top.
        if current_month != self.clock().astimezone(UTC).strftime("%Y-%m"):
            return {"scope": scope, "month": current_month, "timezone": "UTC",
                    "refresh_seconds": REPORT_SECONDS, "sources": [], "rollup": [], "state": "month_changed"}
        combined = {}
        for result in data:
            for row in result["departments"]:
                bucket = combined.setdefault(row["dept_id"], {
                    "dept_id": row["dept_id"], "reported_usd": Decimal(0), "input_tokens": 0,
                    "output_tokens": 0, "images": 0, "embedding_tokens": 0,
                    "metered_tokens": 0, "metered_requests": 0,
                    "documents_usd": Decimal(0), "document_requests": 0, "all_costs_present": True,
                })
                for key in ("input_tokens", "output_tokens", "images", "embedding_tokens", "document_requests",
                            "metered_tokens", "metered_requests"):
                    bucket[key] += row[key]
                if row["cost_usd"] is not None:
                    bucket["reported_usd"] += Decimal(row["cost_usd"])
                else:
                    bucket["all_costs_present"] = False
                bucket["documents_usd"] += Decimal(row["workloads_usd"].get("documents", "0"))
        rollup = []
        for dept, entry in sorted(combined.items()):
            priced = entry.pop("all_costs_present")
            entry["reported_usd"] = str(entry["reported_usd"]) if priced else None
            entry["documents_usd"] = str(entry["documents_usd"]) if priced else None
            rollup.append(entry)
        complete = all(source["state"] == "ok" for source in data)
        state = ("ok" if complete else "partial") if data else "unconfigured"
        return {"scope": scope, "month": current_month, "timezone": "UTC", "state": state,
                "refresh_seconds": REPORT_SECONDS, "sources": data, "rollup": rollup if complete else []}

    async def refresh_forever(self):
        """Lifecycle-owned, read-only refresh. No work when no report account is set."""
        while self.config.accounts:
            started = asyncio.get_running_loop().time()
            await self.reports("fleet")
            elapsed = asyncio.get_running_loop().time() - started
            await asyncio.sleep(max(1, REPORT_SECONDS - elapsed))
