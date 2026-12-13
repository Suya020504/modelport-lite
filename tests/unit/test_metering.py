"""Read-only billing contracts. All data is synthetic and all HTTP is intercepted."""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json

import httpx
import pytest

from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.store import SQLiteStore
from app.gateway.usage_sync import Binding, ReportAccount, SyncSettings, UsageSync, _category, _parse_map

CLOCK = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)
ADMIN = "test-only-console-access"
VENDOR = "test-only-organization-access"


def test_cost_unit_and_human_readable_labels_preserve_special_charges():
    for label in ("demo, input", "DEMO,  OUTPUT", "demo, cached input", "demo, cache writes",
                  "demo, cache writes - 12hr", "demo, cache write (30m)", "input_cache_write_30m",
                  "cache_read_input", "input_cached", "output_tokens", "input"):
        assert _category(label) == "language", label
    assert _category("sample tariff", "1000_tokens") == "language"
    assert _category("", None, "input_cache_write_12h") == "language"
    assert _category("art output", "images", "output") == "image"
    assert _category("demo image, cached input", "tokens", "input") == "image"
    assert _category("audio output", "tokens", "output") == "media"
    assert _category("embedding, input", "tokens") == "embedding"
    assert _category("web_search, input", "tokens") == "search"
    assert _category("cache storage", "gibibyte_hours") == "storage"
    assert _category("some unrelated fee") == _category("input validation fee") == "other"
    assert _category("unknown", None, "unrecognized") == "other"


@pytest.mark.anyio
async def test_realistic_cost_breakdown_and_request_totals_without_double_counting():
    def reply(request):
        if request.url.path.endswith("/costs"):
            charges = [("demo, cached input", None, "0.00001"), ("demo, output", None, "0.83"),
                       ("demo, cache writes - 12hr", None, "0.63"), ("future model", "tokens", "0.3"),
                       ("image, input", "tokens", "0.1"), ("service credit", None, "-0.05")]
            items = [{"project_id": "proj_docs", "amount": {"currency": "USD", "value": amount},
                      "line_item": label, "quantity_unit": unit} for label, unit, amount in charges]
            return httpx.Response(200, json={"has_more": False, "data": [{"results": items}]})
        return vendor_reply(request)

    service = UsageSync(mock_accounts(), httpx.MockTransport(reply), clock=lambda: CLOCK)
    try:
        report = await service.reports("fleet")
        finance = next(d for d in report["sources"][0]["departments"] if d["dept_id"] == "fin")
        assert Decimal(finance["cost_usd"]) == Decimal("1.81001")
        assert Decimal(finance["categories_usd"]["language"]) == Decimal("1.76001")
        assert Decimal(finance["categories_usd"]["other"]) == Decimal("-0.05")
        assert (finance["model_requests"], finance["embedding_requests"]) == (5, 2)
        assert (finance["metered_requests"], finance["metered_tokens"]) == (7, 2126)
        assert finance["total_tokens"] == 1614
        assert report["refresh_seconds"] == 60
    finally:
        await service.close()


def mock_accounts():
    return SyncSettings(
        fx="frankfurter",
        accounts={
            "openai": ReportAccount(VENDOR, {
                "proj_docs": Binding("fin", "documents"),
                "proj_art": Binding("mkt", "images"),
                "proj_another": Binding("fin"),
            }),
            "anthropic": ReportAccount(VENDOR, {"wrkspc_demo": Binding("fin", "documents")}),
        },
    )


def vendor_reply(req: httpx.Request):
    path = req.url.path
    assert req.method == "GET" and VENDOR not in str(req.url)
    assert not req.content
    if req.url.host == "api.frankfurter.dev":
        assert "authorization" not in req.headers and "x-api-key" not in req.headers
        assert path == "/v2/rate/USD/KRW"
        return httpx.Response(200, json={"base": "USD", "quote": "KRW", "date": "2026-12-11", "rate": 1300})
    if req.url.host == "api.openai.com":
        assert req.headers["authorization"] == "Bearer " + VENDOR
        assert path.startswith("/v1/organization/")
        assert "project_id" in req.url.params.get_list("group_by")
        assert set(req.url.params.get_list("project_ids")) == {"proj_art", "proj_docs", "proj_another"}
        assert req.url.params["bucket_width"] == "1d"
        assert int(req.url.params["end_time"]) > int(req.url.params["start_time"])
        cursor = req.url.params.get("page")
        more = False
        if path.endswith("/completions"):
            rows = [
                {"project_id": "proj_docs", "input_tokens": 1500, "output_tokens": 100,
                 "input_cached_tokens": 500, "num_model_requests": 4},
                {"project_id": "proj_another", "input_tokens": 10, "output_tokens": 4, "num_model_requests": 1},
                {"project_id": "unmapped", "input_tokens": 90000, "output_tokens": 600, "num_model_requests": 800},
            ]
        elif path.endswith("/images"):
            rows = [{"project_id": "proj_art", "images": 3, "num_model_requests": 1}]
        elif path.endswith("/embeddings"):
            rows = [{"project_id": "proj_docs", "input_tokens": 512, "num_model_requests": 2}]
        elif path.endswith("/costs"):
            assert req.url.params.get_list("group_by") == ["project_id", "line_item"]
            if not cursor:
                more = True
                rows = [{"project_id": "proj_docs", "line_item": "model, input_tokens",
                         "amount": {"value": 0.25, "currency": "usd"}},
                        {"project_id": "proj_docs", "line_item": "vector_store_storage",
                         "amount": {"value": 0.10, "currency": "usd"}}]
            else:
                assert cursor == "part-two"
                rows = [{"project_id": "proj_docs", "line_item": "web_search",
                         "amount": {"value": 0.15, "currency": "usd"}},
                        {"project_id": "proj_another", "line_item": "unmapped fee",
                         "amount": {"value": 0.01, "currency": "usd"}},
                        {"project_id": "proj_art", "line_item": "image_generation",
                         "amount": {"value": 0.21, "currency": "usd"}},
                        {"project_id": "outside", "line_item": "excluded",
                         "amount": {"value": 100.00, "currency": "usd"}}]
        else:
            raise AssertionError("unexpected endpoint")
        return httpx.Response(200, json={"data": [{"results": rows}], "has_more": more,
                                         "next_page": "part-two" if more else None})
    assert req.url.host == "api.anthropic.com"
    assert req.headers["x-api-key"] == VENDOR
    assert req.headers["anthropic-beta"] == "analytics-usage-cost-2026-08-24"
    assert req.url.params.get_list("workspace_ids[]") == ["wrkspc_demo"]
    group = {"workspace_id": "wrkspc_demo"}
    if path == "/v1/organizations/analytics/usage":
        assert req.url.params.get_list("group_by[]") == ["workspace_id"]
        rows = [{"group": group, "usage": {
            "requests": 9, "total_tokens": 1010, "output_tokens": 90, "cache_read_input_tokens": 800,
        }}]
    else:
        assert path == "/v1/organizations/analytics/cost"
        assert req.url.params.get_list("group_by[]") == ["workspace_id", "cost_type"]
        rows = [{"group": {**group, "cost_type": kind}, "cost": {"currency": "USD", "amount": cents}}
                for kind, cents in (("tokens", "41.280000"), ("code_execution", "5.500000"))]
    return httpx.Response(200, json={"data": rows, "data_refreshed_at": "2026-12-11T22:00:00Z", "has_more": False})


@pytest.mark.anyio
async def test_department_mapping_no_double_count_or_identifier_disclosure(tmp_path):
    requests = []

    async def handler(req):
        requests.append(req.url.path)
        return vendor_reply(req)

    app = create_app(
        Settings(store_backend="sqlite", sqlite_path=str(tmp_path / "dept.sqlite3"), cache_enabled=False,
                 sync=mock_accounts(), admin_key=ADMIN),
        sync_transport=httpx.MockTransport(handler),
    )
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        await asyncio.sleep(0.05)
        # The data service refreshes even before anybody opens a dashboard.
        assert len(requests) == 7
        route = "/v1/usage/providers"
        res = await client.get(route, headers={"X-API-Key": demo_key("mkt")})
        assert res.status_code == 401 and "departments" not in res.text and len(requests) == 7
        res = await client.get(route, headers={"X-Admin-Key": ADMIN})
        assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
        assert not any(x in res.text for x in (ADMIN, VENDOR, "proj_", "wrkspc_", "unmapped fee"))
        a, b = res.json()["sources"]
        assert a["state"] == b["state"] == "ok"
        teams = {d["dept_id"]: d for d in a["departments"]}
        fin = teams["fin"]
        assert (fin["input_tokens"], fin["output_tokens"], fin["cached_input_tokens"]) == (1510, 104, 500)
        assert fin["total_tokens"] == 1614 and fin["embedding_tokens"] == 512
        assert fin["document_requests"] == 4 and fin["model_requests"] == 5
        assert Decimal(fin["cost_usd"]) == Decimal("0.51")
        assert Decimal(fin["workloads_usd"]["documents"]) == Decimal("0.50")
        assert set(fin["categories_usd"]) == {"language", "search", "storage", "other"}
        assert teams["mkt"]["images"] == 3
        assert teams["mkt"]["categories_usd"]["image"] == "0.21"
        claude, = b["departments"]
        assert claude["total_tokens"] == 1010 and claude["input_tokens"] == 920
        combined = {item["dept_id"]: item for item in res.json()["rollup"]}
        assert Decimal(combined["fin"]["reported_usd"]) == Decimal("0.9778")
        assert combined["fin"]["document_requests"] == 13
        assert Decimal(claude["cost_usd"]) == Decimal("0.4678")
        assert set(claude["categories_usd"]) == {"language", "code"}
        assert b["through"] == "2026-12-11T22:00:00Z"
        assert sum(Decimal(x["cost_usd"]) for x in [fin, claude]) == Decimal("0.9778")
        assert (await client.get(route, headers={"X-Admin-Key": ADMIN})).json() == res.json()
        assert len(requests) == 7
        assert all(row["spent_usd"] == 0 for row in app.state.store.monthly_usage(None)["departments"])


@pytest.mark.anyio
async def test_snapshot_singleflight_stale_denial_and_utc_month_change():
    now = CLOCK
    status = 200
    log = []

    async def handler(req):
        log.append(req.url.path)
        if req.url.path.endswith("/costs") and status != 200:
            return httpx.Response(status, json={"message": VENDOR})
        return vendor_reply(req)

    sync = UsageSync(mock_accounts(), httpx.MockTransport(handler), clock=lambda: now)
    try:
        result = await asyncio.gather(*(sync.reports("fleet") for _ in range(5)))
        assert len(log) == 7 and result[0] == result[-1]
        now += timedelta(minutes=6)
        status = 429
        a, b = (await sync.reports("fleet"))["sources"]
        assert a["state"] == "stale" and a["error"] == "rate_limit"
        assert a["checked_at"] != a["attempted_at"] and b["state"] == "ok"
        now += timedelta(minutes=6)
        status = 403
        a, b = (await sync.reports("fleet"))["sources"]
        assert a["state"] == "unavailable" and not a["departments"] and VENDOR not in str(a)
        now += timedelta(minutes=6)
        status = 200
        assert (await sync.reports("fleet"))["sources"][0]["state"] == "ok"
        now = datetime(2027, 1, 1, 8, tzinfo=timezone.utc)
        status = 503
        result = await sync.reports("fleet")
        assert result["month"] == "2027-01" and not result["sources"][0]["departments"]
    finally:
        await sync.close()


@pytest.mark.anyio
async def test_unreported_cost_is_not_zero_even_when_another_provider_is_current():
    def handle(req):
        if req.url.path.endswith("/analytics/cost"):
            return httpx.Response(200, json={"data": [], "has_more": False, "data_refreshed_at": None})
        return vendor_reply(req)

    service = UsageSync(mock_accounts(), httpx.MockTransport(handle), clock=lambda: CLOCK)
    try:
        response = await service.reports("fleet")
        combined = {row["dept_id"]: row for row in response["rollup"]}
        assert combined["fin"]["reported_usd"] is None
        assert combined["fin"]["documents_usd"] is None
        assert combined["mkt"]["reported_usd"] == "0.21"
    finally:
        await service.close()


@pytest.mark.anyio
async def test_exchange_refresh_does_not_invent_won_on_failure():
    now = CLOCK
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if len(calls) != 2:
            return httpx.Response(503)
        return vendor_reply(req)

    sync = UsageSync(SyncSettings(fx="frankfurter"), httpx.MockTransport(handler), clock=lambda: now)
    try:
        f = await sync.exchange()
        assert f["state"] == "unavailable" and "usd_krw" not in f
        now += timedelta(seconds=6)
        r = await sync.exchange(force=True)
        assert r["state"] == "ok" and r["usd_krw"] == "1300"
        assert await sync.exchange() == r and len(calls) == 2
        now += timedelta(seconds=61)
        prior = await sync.exchange()
        assert prior["state"] == "stale" and prior["usd_krw"] == "1300"
    finally:
        await sync.close()


def test_mapping_requires_distinct_company_ids():
    assert _parse_map('{"proj_example":{"dept":"dev","purpose":"documents"}}')["proj_example"].dept == "dev"
    for raw in ('{"same":"dev","same":"mkt"}', '{"bad":"absent"}', '["dev"]', '{"sk-bad":"dev"}'):
        with pytest.raises(ValueError):
            _parse_map(raw)


@pytest.mark.anyio
async def test_watcher_wakes_only_for_its_department_and_fleet_after_write(build_gateway):
    env = build_gateway()
    path = "/v1/usage/month?watch=true"
    client = env.client
    assert (await client.get(path)).status_code == 401
    async def wait(headers):
        return await client.get(path, headers=headers)
    team = asyncio.create_task(wait({"X-API-Key": env.key("mkt")}))
    admin = asyncio.create_task(wait({"X-Admin-Key": env.settings.admin_key}))
    try:
        await asyncio.sleep(0.15)
        assert (await env.chat(env.key("dev"), "one synthetic query")).status_code == 200
        assert (await asyncio.wait_for(admin, 2)).json()["scope"] == "fleet"
        assert not team.done()
        assert (await env.chat(env.key("mkt"), "another synthetic query")).status_code == 200
        report = (await asyncio.wait_for(team, 2)).json()
        assert report["scope"] == "mkt"
        row, = report["departments"]
        assert row["dept_id"] == "mkt" and row["requests_served"] == 1 and row["total_tokens"] > 0
    finally:
        for task in (team, admin):
            task.cancel()
        await asyncio.gather(team, admin, return_exceptions=True)


@pytest.mark.anyio
async def test_waiting_reader_must_still_have_access_at_delivery(build_gateway, monkeypatch):
    env = build_gateway()
    started = asyncio.Event()
    original = env.store.authenticate
    loop = asyncio.get_running_loop()
    deny = False

    def check_access(hashed):
        if deny:
            return None
        loop.call_soon_threadsafe(started.set)
        return original(hashed)

    monkeypatch.setattr(env.store, "authenticate", check_access)
    waiting = asyncio.create_task(env.client.get("/v1/usage/month?watch=true",
                                  headers={"X-API-Key": env.key("dev")}))
    await asyncio.wait_for(started.wait(), 2)
    await asyncio.sleep(0.08)
    # Permit the submitting request; revoke read access before the notification.
    original_settle = env.store.settle

    def settle(*args, **kwargs):
        nonlocal deny
        result = original_settle(*args, **kwargs)
        deny = True
        return result

    monkeypatch.setattr(env.store, "settle", settle)
    assert (await env.chat(env.key("dev"), "test change")).status_code == 200
    response = await asyncio.wait_for(waiting, 2)
    assert response.status_code == 401 and "departments" not in response.text


@pytest.mark.anyio
async def test_server_refresh_and_retention_limits():
    now, status, calls = CLOCK, 200, []

    def handle(req):
        if req.url.path.endswith("/costs"):
            calls.append(now)
            if status != 200:
                return httpx.Response(status)
        return vendor_reply(req)

    service = UsageSync(mock_accounts(), httpx.MockTransport(handle), clock=lambda: now)
    try:
        async def latest():
            return (await service.reports("fleet"))["sources"][0]
        first = await latest()
        now += timedelta(seconds=59)
        assert (await latest()) == first and len(calls) == 2
        now += timedelta(seconds=1)
        renewed = await latest()
        assert renewed["checked_at"] != first["checked_at"] and len(calls) == 4
        status = 503
        now += timedelta(seconds=61)
        assert (await latest())["state"] == "stale"
        now += timedelta(minutes=15)
        expired = await latest()
        assert expired["state"] == "unavailable" and not expired["departments"]
    finally:
        await service.close()


@pytest.mark.anyio
async def test_reported_uncapped_usage_and_provider_cache_on_each_adapter(tmp_path):
    """Synthetic protocol responses, not a paid call. Preserve zeros and totals beyond reservations."""
    from app.gateway.cache import RedisCache
    from tests.fakes import FakeRedis, FakeServer

    paths = []

    def handler(req):
        paths.append(req.url.path)
        if req.url.path.endswith("/messages"):
            return httpx.Response(200, json={
                "model": "claude-haiku-5-5", "content": [{"type": "text", "text": "요약"}],
                "usage": {"input_tokens": 11, "output_tokens": 24, "cache_read_input_tokens": 200,
                          "cache_creation_input_tokens": 12,
                          "cache_creation": {"ephemeral_1h_input_tokens": 4, "ephemeral_5m_input_tokens": 8}},
            })
        usage = {"prompt_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 600}, "completion_tokens": 400}
        if len(paths) == 3:
            usage = {"prompt_tokens": 10, "completion_tokens": 0}
        elif len(paths) == 4:
            usage = {}
        return httpx.Response(200, json={
            "model": "gpt-4o-mini", "choices": [{"message": {"content": "합성 응답"}}], "usage": usage,
        })

    app = create_app(
        Settings(store_backend="sqlite", sqlite_path=str(tmp_path / "meter.sqlite3"), admin_key=ADMIN,
                 upstream_mode="live", openai_model="gpt-4o-mini",
                 openai_api_key=VENDOR, anthropic_api_key=VENDOR, max_completion_tokens=100),
        cache=RedisCache(FakeRedis(FakeServer())), upstream_transport=httpx.MockTransport(handler),
    )
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        url = "/v1/chat/completions"
        marketing = {"X-API-Key": demo_key("mkt")}
        finance = {"X-API-Key": demo_key("fin")}
        body = {"model": "frontier", "prompt": "준비 사항을 짧게 적어 줘"}
        first = await client.post(url, headers=marketing, json=body)
        assert first.status_code == 200 and first.json()["usage"]["total_tokens"] == 1400
        info = first.json()["modelport"]
        assert info["usage_source"] == "openai" and info["price_source"] == "genai-prices"
        assert info["token_cost_usd"] > info["mock_cost_usd"]
        repeat = await client.post(url, headers=marketing, json=body)
        assert repeat.headers["x-modelport-cache"] == "HIT"
        assert repeat.json()["usage"]["total_tokens"] == repeat.json()["modelport"]["token_cost_usd"] == 0
        blocked = await client.post(url, headers=marketing, json=dict(body, prompt="fake@example.org"))
        assert blocked.status_code == 422
        mkt, = (await client.get("/v1/usage/month", headers=marketing)).json()["departments"]
        assert (mkt["requests_served"], mkt["model_calls"], mkt["cached_input_tokens"]) == (2, 1, 600)
        assert (mkt["input_tokens"], mkt["output_tokens"], mkt["total_tokens"]) == (1000, 400, 1400)
        assert mkt["token_cost_usd"] == info["token_cost_usd"]
        assert mkt["spent_usd"] == info["mock_cost_usd"]
        assert (await client.get("/v1/usage/me", headers=marketing)).json()["total_tokens"] == 1400
        backup = await client.post(url, headers=finance, json=dict(body, model="sllm"))
        assert backup.json()["usage"]["total_tokens"] == 247
        fin, = (await client.get("/v1/usage/month", headers=finance)).json()["departments"]
        assert (fin["input_tokens"], fin["cached_input_tokens"], fin["cache_created_tokens"]) == (223, 200, 12)
        assert fin["output_tokens"] == 24 and fin["estimated_usage_calls"] == 0
        zero = await client.post(url, headers=finance, json=dict(body, prompt="출력값 없음"))
        assert zero.json()["usage"]["completion_tokens"] == 0
        guess = await client.post(url, headers=finance, json=dict(body, prompt="사용량 응답 누락"))
        assert guess.json()["modelport"]["usage_source"] == "estimated"
        fin, = (await client.get("/v1/usage/month", headers=finance)).json()["departments"]
        assert fin["estimated_usage_calls"] == 1
        assert len(paths) == 4
        metrics = (await client.get("/metrics")).text
        assert "modelport_token_estimate_usd_total" in metrics
        assert "준비 사항" not in metrics and VENDOR not in metrics


def test_upgrade_old_ledger_is_repeatable_and_keeps_cached_history(tmp_path):
    import sqlite3
    from app.gateway.store import SQLITE_SCHEMA

    path = str(tmp_path / "older.sqlite3")
    with sqlite3.connect(path) as conn:
        conn.executescript(SQLITE_SCHEMA)
        conn.execute("""INSERT INTO departments (dept_id, display_name, monthly_budget_usd)
                        VALUES ('dev','Demo','10')""")
        for kind in ("cache_hit", "completion"):
            conn.execute("""INSERT INTO audit_logs
                (request_id,dept_id,event_type,prompt_tokens,completion_tokens,status_code,mock_cost_usd)
                VALUES (?,?,?,7,4,200,?)""", (kind, "dev", kind, "0.012" if kind == "completion" else "0"))
    SQLiteStore(path).close()
    store = SQLiteStore(path)
    row, = store.monthly_usage("dev")["departments"]
    assert row["total_tokens"] == 11 and row["token_cost_usd"] == 0.012 and row["estimated_usage_calls"] == 1
    assert store.dept_usage("dev")["total_tokens"] == 11
    assert len(store.audit_rows()) == 2
    store.close()


@pytest.mark.anyio
async def test_timestamped_fx_and_no_secret_exposure():
    def handler(req):
        assert req.url.host == "api.twelvedata.com" and req.url.params.get("symbol") == "USD/KRW"
        assert VENDOR not in str(req.url) and req.headers["authorization"] == f"apikey {VENDOR}"
        return httpx.Response(200, json={"symbol": "USD/KRW", "timestamp": int(CLOCK.timestamp()), "rate": 1350.42})
    sync = UsageSync(SyncSettings(fx="twelvedata", rate_key=VENDOR), httpx.MockTransport(handler), clock=lambda: CLOCK)
    try:
        data = await sync.exchange()
        assert data["usd_krw"] == "1350.42" and not data["delayed"] and data["as_of"].endswith("Z")
        assert VENDOR not in str(data)
    finally:
        await sync.close()
