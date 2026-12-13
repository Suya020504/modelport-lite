"""Read the browser after an independent local app has sent questions.

Use --live-fx to query only the public USD/KRW endpoint. This verification
server cannot use company reporting keys or paid model endpoints.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.gateway.cache import RedisCache
from app.gateway.config import Settings
from app.gateway.demo_seed import demo_key
from app.gateway.main import create_app
from app.gateway.usage_sync import SyncSettings
from app.mock_llm.main import MockState
from scripts.run_live_local import _LocalTTLRedisClient, _demo_model, _loopback_server


def verify(live_fx: bool, evidence_dir: Path | None = None) -> None:
    logging.basicConfig(level=logging.WARNING)
    token = "local-only-demo"
    with (
        tempfile.TemporaryDirectory() as tmp,
        _demo_model(MockState(), token) as primary,
        _demo_model(MockState("mock-sllm", unit_price_per_1m=0.4), token) as small,
        httpx.Client(trust_env=False, timeout=10) as caller,
        sync_playwright() as pw,
    ):
        app = create_app(
            Settings(store_backend="sqlite", sqlite_path=str(Path(tmp) / "sample.sqlite3"),
                     upstream_mode="mock", admin_key=token, mock_fault_token=token,
                     mock_frontier_url=primary, mock_sllm_url=small,
                     sync=SyncSettings(fx="frankfurter" if live_fx else "offline")),
            cache=RedisCache(_LocalTTLRedisClient()), upstream_transport=httpx.AsyncHTTPTransport(trust_env=False),
        )
        with _loopback_server(app, "meter QA") as base:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            errors, posts = [], []
            page.on("pageerror", lambda err: errors.append(type(err).__name__))
            page.on("request", lambda req: posts.append(req.method) if req.method == "POST" else None)
            page.goto(base, wait_until="networkidle")
            page.locator('#scope-sample[aria-pressed="true"]').wait_for()
            assert page.inner_text("#total-tokens") == "10,253개"
            headers = {"X-API-Key": demo_key("mkt")}
            body = {"model": "frontier", "prompt": "월별 업무 계획에서 핵심 세 문장을 요약해 주세요."}
            url = base + "/v1/chat/completions"
            def next_watch():
                page.wait_for_event("request", predicate=lambda r: r.url.endswith("/v1/usage/month?watch=true"),
                                    timeout=12000)

            next_watch()
            c = caller.post(url, headers={"X-API-Key": demo_key("dev")}, json=body).raise_for_status().json()
            a = caller.post(url, headers=headers, json=body).raise_for_status().json()
            t0 = time.monotonic()
            page.locator('#scope-month[aria-pressed="true"]').wait_for(timeout=8000)
            page.locator("#total-served").filter(has_text="1건").wait_for(timeout=3000)
            first_delay = round(time.monotonic() - t0, 3)
            next_watch()
            b = caller.post(url, headers=headers, json=body).raise_for_status().json()
            assert b["usage"]["total_tokens"] == 0 and c["usage"]["total_tokens"] > 0
            # No click or browser reload between the requests and the check.
            t0 = time.monotonic()
            page.locator("#total-served").filter(has_text="2건").wait_for(timeout=8000)
            delay = round(time.monotonic() - t0, 3)
            assert page.inner_text("#total-tokens") == str(a["usage"]["total_tokens"]) + "개"
            assert page.locator("#dept-grid .rank-row").count() == 1
            assert "개발팀" not in page.inner_text("#dept-grid")
            quote = caller.get(base + "/v1/usage/exchange", headers=headers).raise_for_status().json()
            assert not errors and not posts
            result = json.dumps({
                "source": "isolated mock models; browser reads only",
                "measurement": "seconds after each HTTP response until the waiting browser showed its count",
                "first_delay": first_delay,
                "rate": quote, "delay": delay, "first": a["usage"], "repeat": b["usage"],
                "usd": a["modelport"]["token_cost_usd"], "display": page.inner_text("#total-cost"),
            }, ensure_ascii=False, indent=2)
            if evidence_dir:
                evidence_dir.mkdir(exist_ok=True, parents=True)
                page.click("#bill-trigger")
                page.locator("#billing-dialog").screenshot(path=str(evidence_dir / "meter_fx_live.png"))
                (evidence_dir / "meter_fx_live.json").write_text(result + "\n", encoding="utf-8")
            print(result)
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-fx", action="store_true")
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    verify(args.live_fx, args.evidence_dir)
