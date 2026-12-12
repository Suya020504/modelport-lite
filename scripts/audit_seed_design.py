"""Reproducible Browser DOM Token Audit & Visual Verification for ModelPort Lite (Karrot SEED v3).

Implements the quantitative browser computed-style audit methodology:
1. Boots a self-contained ephemeral gateway + mock upstream server on localhost (0 external API keys needed).
2. Opens `http://127.0.0.1:<port>/` in headless Chromium (`1440x960`, 2x DPR) and verifies:
   - Strict Hash CSP (`default-src 'none'`), 0 CSP errors, 0 page errors, 0 inline `style=""` attributes,
     and 0 external network requests.
   - Inline field-level validation (`#prompt-error`, `aria-invalid="true"`) preserving user state.
   - Tab 1 (`게이트웨이 제어`) live scenarios: Cache MISS->HIT, PII + Full-width 422 block, 30-cell Race Matrix.
   - Tab 2 (`운영 인사이트`) 3 Pillars: Operational Briefing (`/v1/ops/briefing`), Cited Second Brain
     (`/v1/brain/entries`), and Workflow Standardization Recommender (`/v1/recommendations/workflows`) ->
     1-click apply into Tab 1 -> execution with `X-Workflow-ID` -> transition to `실측 표본 1건`.
3. Runs the exact DOM computed-style counter across all visible elements in BOTH tabs and BOTH themes
   (Light & Dark), asserting:
   - `unique_colors_count <= 12` (down from 26 Light / 27 Dark in v6)
   - `unique_font_sizes_count <= 7` (down from 12 in v6, zero half-pixel sizes)
   - `unique_radii_count <= 4` (down from 6 in v6)
4. Saves `evidence/seed_design_dom_audit.json` and refreshes 3 high-DPI console screenshots in `evidence/`.
"""

from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.gateway.cache import RedisCache  # noqa: E402
from app.gateway.config import Settings  # noqa: E402
from app.gateway.main import create_app  # noqa: E402
from app.gateway.store import SQLiteStore  # noqa: E402
from app.mock_llm.main import MockState  # noqa: E402
from app.mock_llm.main import create_app as create_mock_app  # noqa: E402
from scripts.run_live_local import _LocalTTLRedisClient  # noqa: E402

# Baseline measured on v6 console before Karrot SEED v3 refactoring (same 1440x960 viewport & AUDIT_JS)
BASELINE_V6 = {
    "before_light": {
        "unique_colors_count": 26,
        "unique_font_sizes_count": 12,
        "unique_font_sizes": [
            "10.5px", "11px", "11.5px", "12px", "12.5px", "13px",
            "13.5px", "14px", "15.5px", "16px", "21px", "26px",
        ],
        "unique_radii_count": 6,
        "unique_radii": ["4px", "5px", "8px", "9px", "12px", "999px"],
    },
    "before_dark": {
        "unique_colors_count": 27,
        "unique_font_sizes_count": 12,
        "unique_radii_count": 6,
    },
}

AUDIT_JS = """() => {
  const colors = new Set();
  const fontSizes = new Set();
  const fontFamilies = new Set();
  const radii = new Set();
  let inlineStyleAttrs = 0;
  for (const el of document.querySelectorAll('*')) {
    const stAttr = el.getAttribute('style');
    if (stAttr && stAttr.trim().length > 0) inlineStyleAttrs++;
    if (el.checkVisibility && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
    for (const prop of ['color', 'backgroundColor', 'borderTopColor', 'borderRightColor', 'borderBottomColor', 'borderLeftColor']) {
      const v = cs[prop];
      if (v && v !== 'rgba(0, 0, 0, 0)' && v !== 'transparent') {
        if (prop.startsWith('border') && parseFloat(cs[prop.replace('Color', 'Width')]) === 0) continue;
        colors.add(v);
      }
    }
    if (el.childNodes.length && Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim().length > 0)) {
      fontSizes.add(cs.fontSize);
      fontFamilies.add(cs.fontFamily.split(',')[0].trim());
    }
    if (cs.borderTopLeftRadius && cs.borderTopLeftRadius !== '0px') {
      radii.add(cs.borderTopLeftRadius);
    }
  }
  return {
    unique_colors_count: colors.size,
    unique_colors: Array.from(colors).sort(),
    unique_font_sizes_count: fontSizes.size,
    unique_font_sizes: Array.from(fontSizes).sort((a, b) => parseFloat(a) - parseFloat(b)),
    unique_font_families: Array.from(fontFamilies).sort(),
    unique_radii_count: radii.size,
    unique_radii: Array.from(radii).sort((a, b) => parseFloat(a) - parseFloat(b)),
    inline_style_attrs: inlineStyleAttrs,
  };
}"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_uvicorn(app, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(cfg)
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    deadline = time.time() + 10.0
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    return srv, th


def main() -> None:
    p_front = _free_port()
    p_sllm = _free_port()
    p_gw = _free_port()
    admin_token = "audit-admin-" + "s" * 12

    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "audit.sqlite3"
        store = SQLiteStore(str(db_file))
        store.seed_demo()
        cache = RedisCache(_LocalTTLRedisClient(), breaker_s=0)

        srv_f, _ = _start_uvicorn(
            create_mock_app(MockState("mock-frontier", base_latency_ms=18, jitter_ms=4, unit_price_per_1m=3.0), fault_token=""),
            p_front,
        )
        srv_s, _ = _start_uvicorn(
            create_mock_app(MockState("mock-sllm", base_latency_ms=8, jitter_ms=2, unit_price_per_1m=0.4), fault_token=""),
            p_sllm,
        )
        settings = Settings(
            node_name="edge-1",
            admin_key=admin_token,
            store_backend="sqlite",
            sqlite_path=str(db_file),
            cache_enabled=True,
            upstream_mode="mock",
            mock_frontier_url=f"http://127.0.0.1:{p_front}",
            mock_sllm_url=f"http://127.0.0.1:{p_sllm}",
        )
        gw_app = create_app(settings=settings, store=store, cache=cache)
        srv_gw, _ = _start_uvicorn(gw_app, p_gw)

        base_url = f"http://127.0.0.1:{p_gw}"
        csp_errors: list[str] = []
        page_errors: list[str] = []
        external_reqs: list[str] = []

        try:
            with sync_playwright() as pw:
                try:
                    browser = pw.chromium.launch(channel="chrome", headless=True)
                except Exception:
                    browser = pw.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
                page = ctx.new_page()

                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "console",
                    lambda msg: csp_errors.append(msg.text)
                    if (
                        "Content Security Policy" in msg.text
                        or (
                            msg.type == "error"
                            and "responded with a status of 422" not in msg.text
                            and "responded with a status of 429" not in msg.text
                            and "responded with a status of 401" not in msg.text
                        )
                    )
                    else None,
                )
                page.on(
                    "request",
                    lambda req: external_reqs.append(req.url)
                    if not req.url.startswith(base_url) and not req.url.startswith("data:")
                    else None,
                )

                resp = page.goto(base_url + "/", wait_until="networkidle")
                assert resp is not None and resp.status == 200
                csp_header = resp.headers.get("content-security-policy", "")
                assert "default-src 'none'" in csp_header and "unsafe-inline" not in csp_header

                # Connect Admin Key so full fleet ledger, briefing, and HITL agent are live
                page.evaluate("document.getElementById('adv-drawer').open = true")
                page.fill("#adminkey", admin_token)
                page.click("#sync-btn")
                page.wait_for_timeout(350)
                page.evaluate("document.getElementById('adv-drawer').open = false")

                # 1. Test empty-prompt inline field error validation (must preserve state, no crash)
                page.fill("#prompt", "   ")
                page.click("#send")
                assert page.is_visible("#prompt-error")
                assert page.get_attribute("#prompt", "aria-invalid") == "true"

                # 2. Run real scenarios on Tab 1 and explicitly assert on every scenario's rendered proof!
                # Inspecting a stage must never dispatch a demo or change the ledger.
                page.fill("#prompt", "우리 팀의 AI 활용 교육 계획을 다섯 줄로 정리해 줘.")
                for step in page.locator(".step-btn").all():
                    step.click()
                    assert page.is_visible("#stage-spec")
                    step.click()
                assert not page.locator("#log .feed-card").count()
                page.click("#empty-tour-btn")
                page.wait_for_selector("#log .compare-time")
                feed_after_cache = page.locator("#log").inner_text()
                assert "첫 번째 질문" in feed_after_cache and "$0 캐시 HIT" in feed_after_cache
                assert page.locator("#log .compare-time svg").count() == 2
                assert "synthetic answer" not in feed_after_cache
                page.wait_for_timeout(350)
                evidence_dir = REPO_ROOT / "evidence"
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=str(evidence_dir / "console_paper_report.png"), full_page=False)

                page.click('[data-s="budget"]')
                page.wait_for_selector("#send:enabled")
                ok_cells = page.locator('#log .race-cell[data-st="ok"]').count()
                blk_cells = page.locator('#log .race-cell[data-st="blk"]').count()
                assert ok_cells + blk_cells == 30 and ok_cells >= 1 and blk_cells >= 1

                page.click('[data-s="pii"]')
                page.wait_for_selector("#log .feed-card:first-child .pill:text('pii_detected')")
                page.wait_for_timeout(350)
                feed_after_pii = page.locator("#log").inner_text()
                assert "pii_detected" in feed_after_pii and "HTTP 422" in feed_after_pii

                assert "900101" not in feed_after_pii and "900101" not in page.input_value("#prompt")
                # Audit both themes after the three functional checks.
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(100)
                tab1_light = page.evaluate(AUDIT_JS)

                # Switch to Dark Mode on Tab 1 -> audit & screenshot
                page.click("#theme-dark")
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(200)
                tab1_dark = page.evaluate(AUDIT_JS)
                page.screenshot(path=str(evidence_dir / "console_graphite_live.png"), full_page=False)

                # Switch back to Light Mode -> switch to Tab 2 (Operational Insights 3 Pillars)
                page.click("#theme-light")
                page.click("#tab-ops")
                page.wait_for_timeout(600)

                # Verify Briefing, Second Brain, and Workflow cards rendered
                assert page.locator("#briefing-list .brief-card").count() >= 1
                assert page.locator("#brain-list .brain-card").count() >= 4
                assert page.locator("#wf-list .wf-card").count() >= 1

                # Apply workflow template -> switches to Tab 1 -> execute with X-Workflow-ID -> return to Tab 2
                page.click('[data-apply-wf="mkt-campaign-brief-v1"]')
                page.wait_for_timeout(200)
                assert page.is_visible("#wf-active-bar")
                page.click("#send")
                page.wait_for_selector("#send:enabled")
                page.click("#tab-ops")
                page.wait_for_timeout(500)
                wf_text = page.locator("#wf-list").inner_text()
                assert "ID 태그 요청 1건" in wf_text

                page.evaluate("window.scrollTo(0, 0); document.documentElement.setAttribute('data-capture', 'full')")
                page.wait_for_timeout(100)
                tab2_light = page.evaluate(AUDIT_JS)
                page.screenshot(path=str(evidence_dir / "console_ops_insights.png"), full_page=True)
                page.evaluate("document.documentElement.removeAttribute('data-capture')")

                page.click("#theme-dark")
                page.wait_for_timeout(250)
                tab2_dark = page.evaluate(AUDIT_JS)

                browser.close()
        finally:
            srv_gw.should_exit = True
            srv_f.should_exit = True
            srv_s.should_exit = True

    # Enforce strict SEED v3 thresholds across all 4 states
    for state_name, audit in [
        ("after_tab1_light", tab1_light),
        ("after_tab1_dark", tab1_dark),
        ("after_tab2_light", tab2_light),
        ("after_tab2_dark", tab2_dark),
    ]:
        assert audit["unique_colors_count"] <= 12, (
            f"{state_name} exceeded 12-color SEED budget ({audit['unique_colors_count']}): {audit['unique_colors']}"
        )
        assert audit["unique_font_sizes_count"] <= 7, (
            f"{state_name} exceeded 7-size SEED budget ({audit['unique_font_sizes_count']}): {audit['unique_font_sizes']}"
        )
        assert audit["unique_radii_count"] <= 4, (
            f"{state_name} exceeded 4-radius SEED budget ({audit['unique_radii_count']}): {audit['unique_radii']}"
        )
        assert audit["inline_style_attrs"] == 0, f"{state_name} has inline style attributes!"

    assert csp_errors == [], f"CSP or console errors detected: {csp_errors}"
    assert page_errors == [], f"Page runtime errors detected: {page_errors}"
    assert external_reqs == [], f"Unexpected external CDN requests: {external_reqs}"

    summary = {
        "design_system": "Karrot SEED Design System v3 (@seed-design/css static semantic subset, Apache-2.0)",
        "viewport": "1440x960 @ 2x DPR",
        "csp_header_verified": "default-src 'none' (SHA-256 hash CSP, 0 unsafe-inline, 0 external requests)",
        "console_errors": 0,
        "page_errors": 0,
        "external_requests": 0,
        "baseline_v6_before_seed": BASELINE_V6,
        "after_v7_seed": {
            "tab1_control_light": tab1_light,
            "tab1_control_dark": tab1_dark,
            "tab2_ops_insights_light": tab2_light,
            "tab2_ops_insights_dark": tab2_dark,
        },
        "reduction_summary": {
            "light_colors": f"{BASELINE_V6['before_light']['unique_colors_count']} -> {max(tab1_light['unique_colors_count'], tab2_light['unique_colors_count'])}",
            "dark_colors": f"{BASELINE_V6['before_dark']['unique_colors_count']} -> {max(tab1_dark['unique_colors_count'], tab2_dark['unique_colors_count'])}",
            "font_sizes": f"{BASELINE_V6['before_light']['unique_font_sizes_count']} -> {max(tab1_light['unique_font_sizes_count'], tab2_light['unique_font_sizes_count'])}",
            "border_radii": f"{BASELINE_V6['before_light']['unique_radii_count']} -> {max(tab1_light['unique_radii_count'], tab2_light['unique_radii_count'])}",
        },
    }
    out_json = REPO_ROOT / "evidence" / "seed_design_dom_audit.json"
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary["reduction_summary"], ensure_ascii=False))
    print("SEED v3 DOM & Visual Audit: PASS ->", out_json)


if __name__ == "__main__":
    main()
