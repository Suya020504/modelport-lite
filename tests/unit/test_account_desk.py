"""Offline checks for the private viewer. No local account, CLI, or real data is needed."""
import asyncio
import csv
from datetime import date
from decimal import Decimal
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from scripts.account_sources import cli_env, codex_values, read_export
from scripts.run_account_desk import Readers, interactive_link, make_app

DAY = 1780272000
SAMPLE_VIEWER = "sample-local-only-" + "t" * 22


def test_codex_uses_windows_not_position_and_does_not_add_lifetime_to_month():
    limits = {"rateLimits": {
        "primary": {"windowDurationMins": 300, "usedPercent": 0},
        "secondary": {"windowDurationMins": 10080, "usedPercent": 23},
    }}
    activity = {"summary": {"lifetimeTokens": 1234}, "dailyUsageBuckets": [
        {"startDate": "2026-05-31", "tokens": 900},
        {"startDate": "2026-06-01", "tokens": 21},
        {"startDate": "2026-06-02", "tokens": 12},
    ]}
    today = date(2026, 6, 3)
    data = codex_values(limits, activity, today)
    assert (data["week"], data["five_hour"], data["tokens"], data["through"]) == (23, 0, 33, "2026-06-02")
    assert codex_values({}, {}, today) == {"state": "unavailable"}
    assert "week" not in codex_values({}, activity, today)
    activity["dailyUsageBuckets"].append(activity["dailyUsageBuckets"][-1])
    with pytest.raises(ValueError):
        codex_values(limits, activity, today)


def test_private_reader_does_not_forward_injected_server_settings(monkeypatch):
    for key in ("NODE_OPTIONS", "OPENAI_API_KEY", "METER_OPENAI_ADMIN_KEY", "ADMIN_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "test-only-not-for-readers")
    assert "test-only-not-for-readers" not in cli_env().values()


def test_links_are_interactive_only_and_not_in_diagnostics(monkeypatch):
    from scripts import run_account_desk as runner
    from types import SimpleNamespace

    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(runner, "sys", SimpleNamespace(stdin=tty, stderr=tty))
    responses = iter(("proj_synthetic", "test-only-synthetic-credential"))
    monkeypatch.setattr(runner.getpass, "getpass", lambda _: next(responses))
    account = interactive_link("openai")
    assert account.members["proj_synthetic"].dept == "personal"
    assert "proj_synthetic" not in repr(account) and account.key not in repr(account)
    tty.isatty = lambda: False
    with pytest.raises(ValueError):
        interactive_link("anthropic")


def test_claude_read_only_parser_requires_exact_current_week_and_freshness():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is optional outside the personal viewer")
    path = Path(__file__).resolve().parents[2] / "scripts/claude_quota.cjs"
    script = """const parse=require(process.argv[1]).parse;
    const text="Current week (all models) ▰▱ 52% used Current week (other) 0% used";
    console.log(JSON.stringify([parse(text),parse("last known usage "+text),
        parse("Current week (other) 20% used"),parse(text.replace("52%", "114%")),
        parse("/login"),parse(text.replace("52%", "0%"))]));"""
    result = subprocess.run([node, "-e", script, str(path)], env=cli_env(), check=True,
                            capture_output=True, timeout=10)
    ok, stale, wrong, invalid, auth, zero = json.loads(result.stdout)
    assert ok == {"state": "ok", "week": 52} and stale == {"state": "unavailable"}
    assert wrong is invalid is None and auth == {"state": "access"} and zero["week"] == 0


def write_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["start_time", "end_time", *rows[0]])
        writer.writeheader()
        for row in rows:
            writer.writerow({"start_time": DAY, "end_time": DAY + 86400, **row})
    return path


def test_daily_and_item_exports_have_same_header_but_only_one_bills(tmp_path):
    cols = dict(project_id="", line_item="", amount_currency="usd", amount_value="0.75", user_id="")
    daily = write_rows(tmp_path / "cost_2026-06-01_2026-06-01.csv", [cols])
    detail = write_rows(tmp_path / "cost_2026-06-01_2026-06-01 (1).csv",
                        [{**cols, "project_id": "proj_example", "line_item": "test, cache writes - 12hr"}])
    text = write_rows(tmp_path / "completions_usage_2026-06-01_2026-06-01.csv",
                      [dict(project_id="proj_example", input_tokens=100, input_cached_tokens=70,
                            output_tokens=20, num_model_requests=1)])
    vector = write_rows(tmp_path / "embeddings_usage_2026-06-01_2026-06-01.csv",
                        [dict(project_id="proj_example", input_tokens="47.0", num_model_requests="2.0")])
    result = read_export((text, detail, vector, daily))
    item = result["data"]
    assert result["verified"] and result["state"] == "file"
    assert item["metered_requests"] == 3 and item["metered_tokens"] == 167
    assert Decimal(item["cost_usd"]) == Decimal("0.75")
    assert item["categories_usd"] == {"language": "0.75"}
    assert "proj_example" not in json.dumps(result)
    with pytest.raises(ValueError):
        read_export((daily, detail, detail))
    write_rows(daily, [{**cols, "amount_value": "2.30"}])
    with pytest.raises(ValueError):
        read_export((detail, daily))
    write_rows(detail, [{**cols, "project_id": "proj_example", "user_id": "user_example"}])
    with pytest.raises(ValueError):
        read_export((detail,))


@pytest.mark.anyio
async def test_private_viewer_demands_local_capability_and_has_no_public_data():
    calls = []

    async def account():
        calls.append(True)
        return {"state": "ok", "week": 9}

    readers = Readers({"codex": account})
    app = make_app(readers, SAMPLE_VIEWER, 8123)
    transport = httpx.ASGITransport(app=app)
    headers = {"X-Desk-Viewer": SAMPLE_VIEWER}
    url = "/v1/account"
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1:8123"
    ) as c:
        root = await c.get("/")
        assert "default-src 'none'" in root.headers["content-security-policy"]
        assert SAMPLE_VIEWER not in root.text
        assert (await c.get(url)).status_code == 401
        assert (await c.get(url, headers={**headers, "origin": "https://test.invalid"})).status_code == 403
        assert (await c.get(url, headers={**headers, "host": "test.invalid"})).status_code == 403
        assert not calls
        await asyncio.gather(*(c.get(url, headers=headers) for _ in range(6)))
        res = await c.get(url, headers=headers)
        assert res.headers["cache-control"] == "no-store" and SAMPLE_VIEWER not in res.text
        assert res.json()["sources"]["codex"]["week"] == 9
        assert len(calls) == 1
        assert (await c.post(url, headers=headers)).status_code == 405


@pytest.mark.anyio
async def test_each_reader_refreshes_and_handles_a_failure_independently():
    counter, now = [], [10]

    async def sample():
        counter.append(1)
        if len(counter) == 2:
            raise RuntimeError("private details should never leave the server")
        return {"state": "ok", "week": len(counter)}

    reader = Readers({"one": sample, "two": None}, clock=lambda: now[0])
    try:
        initial = reader.snapshot()["sources"]
        assert initial["one"]["state"] == "pending" and initial["two"]["state"] == "unconfigured"
        for step in range(3):
            await asyncio.gather(*reader.pending.values())
            obj = reader.snapshot()["sources"]["one"]
            if step == 1:
                assert obj["state"] == "unavailable" and "week" not in obj and "private" not in str(obj)
            else:
                assert obj["week"] == step + 1
            assert len(counter) == step + 1
            if step < 2:
                now[0] += 60
                reader.snapshot()
    finally:
        await reader.close()


@pytest.mark.anyio
async def test_reopened_after_long_idle_does_not_show_old_subscription_while_loading():
    now = [1]
    reader = Readers({"account": lambda: asyncio.sleep(0, result={"state": "ok", "week": 31})},
                     clock=lambda: now[0])
    try:
        reader.snapshot()
        await asyncio.gather(*reader.pending.values())
        assert reader.snapshot()["sources"]["account"]["week"] == 31
        now[0] += 180
        assert "week" not in reader.snapshot()["sources"]["account"]
    finally:
        await reader.close()
