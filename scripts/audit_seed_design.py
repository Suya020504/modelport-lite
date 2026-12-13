"""Reproducible Browser DOM Token Audit & Visual Verification for Suya AI Desk (Karrot SEED v3).

Implements the quantitative browser computed-style audit methodology:
1. Boots a self-contained ephemeral gateway + mock upstream server on localhost (0 external API keys needed).
2. Opens `http://127.0.0.1:<port>/` in headless Chromium (`1440x960`, 2x DPR) and verifies:
   - Strict Hash CSP (`default-src 'none'`), 0 CSP errors, 0 page errors, 0 inline `style=""` attributes,
     and 0 external network requests.
   - Inline field-level validation (`#prompt-error`, `aria-invalid="true"`) preserving user state.
   - Dashboard: non-billable sample, department comparison, response breakdown and access change.
   - Cost comparison: both more expensive and less expensive adoption scenarios.
   - Demo: six scenarios, treatment of repeated prompts, and measured workflow execution.
3. Runs the exact DOM computed-style counter across the dashboard and the scenario workspace in both themes
   (Light & Dark), asserting:
   - `unique_colors_count <= 12` (down from 26 Light / 27 Dark in v6)
   - `unique_font_sizes_count <= 7` (down from 12 in v6, zero half-pixel sizes)
   - `unique_radii_count <= 4` (down from 6 in v6)
4. Saves `evidence/seed_design_dom_audit.json` and refreshes high-DPI console screenshots in `evidence/`.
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
from playwright.sync_api import Page, sync_playwright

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


def _check_response_motion(page: Page) -> dict:
    """Replay only confirmed steps. No additional calls, stale labels or forced motion."""
    page.click("#tab-control")
    page.click("#log-clear")
    assert page.is_hidden("#replay-route")

    # Trigger the next request as soon as the first is complete. Timing out visual
    # updates once caused the previous answer to relight steps 3–5 after a PII block.
    page.fill("#prompt", "회의 안건을 요약해 주세요.")
    page.evaluate("""() => {
        const send = document.getElementById("send");
        const next = new MutationObserver(() => {
            if (send.disabled) return;
            next.disconnect();
            document.querySelector('button.sbtn[data-s="pii"]').click();
        });
        next.observe(send, {attributeFilter: ["disabled"]});
        send.click();
    }""")
    page.wait_for_selector("#log .feed-card:first-child .pill:text('pii_detected')", state="attached")
    page.wait_for_timeout(700)
    route = page.locator("#request-route")
    states = "el => Array.from(el.querySelectorAll('.step-btn'), b => b.dataset.s)"
    expected = ["pass", "block", "idle", "idle", "idle"]
    assert route.evaluate(states) == expected

    posts = []
    page.on("request", lambda req: posts.append(req.method) if req.method == "POST" else None)
    tracks = page.evaluate("""() => {
        document.getElementById('replay-route').click();
        return document.getAnimations()
            .filter(a => a.id === 'request-highlight' && a.effect.target.id)
            .map(a => a.effect.target.id).sort();
    }""")
    assert tracks == ["st-bar-1", "st-bar-2"]
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_selector("#replay-route", state="hidden")
    assert not page.evaluate("document.getAnimations().some(a => a.id === 'request-highlight')")
    assert route.evaluate(states) == expected
    assert not posts
    for width in (320, 390, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 960})
        assert route.evaluate("el => el.scrollWidth <= el.clientWidth"), width
    page.click('[data-s="cache"]')
    page.wait_for_selector("#log .compare-time")
    assert route.evaluate(states) == ["pass", "pass", "hit", "idle", "idle"]
    assert not page.evaluate("document.getAnimations().some(a => a.id === 'request-highlight')")
    assert page.is_hidden("#replay-route")
    page.emulate_media(reduced_motion="no-preference")
    page.wait_for_selector("#replay-route")
    assert page.locator("[style]").count() == 0
    return {
        "rapid_pii_followup": expected,
        "replayed_segments": tracks,
        "new_posts_on_replay": 0,
        "reduced_motion": "no running or new request highlights",
        "route_fits_width_px": [320, 390, 768, 1024, 1440],
    }


LAYOUT_WIDTHS = (320, 360, 390, 600, 768, 980, 981, 1024, 1100, 1280, 1366, 1440)


def _settled_styles(page: Page):
    # A color sampled midway through a theme transition is not a palette entry.
    page.evaluate("""async () => {
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const transitions = document.getAnimations().filter(a => a instanceof CSSTransition);
        await Promise.allSettled(transitions.map(a => a.finished));
    }""")
    return page.evaluate(AUDIT_JS)


def _assert_dashboard_fits(page: Page, state: str) -> None:
    """Check full content, not just document width (the page also clips X)."""
    for width in LAYOUT_WIDTHS:
        page.set_viewport_size({"width": width, "height": 768})
        failures = page.evaluate("""() => {
          const failed = [];
          const root = document.documentElement;
          if (root.scrollWidth > innerWidth + 1) failed.push("page-width");
          for (const el of document.querySelectorAll('body *:not(svg *)')) {
            const r = el.getBoundingClientRect();
            if (!r.height || !r.width || el.closest('.sr-only') || el.closest('svg')) continue;
            const cs = getComputedStyle(el);
            if (cs.visibility === "hidden") continue;
            const label = el.id || el.classList[0] || el.tagName;
            if (r.right > innerWidth + 1 || r.left < -1) failed.push(label + " outside");
            if (el.matches('input,textarea,select,option')) continue;
            if (el.clientWidth && el.scrollWidth > el.clientWidth + 2) failed.push(label + " width");
            if (el.clientHeight && el.scrollHeight > el.clientHeight + 2 &&
                ['auto','scroll','hidden','clip'].includes(cs.overflowY)) failed.push(label + " height");
          }
          const results = document.querySelector('#log');
          if (results.clientHeight) {
            const wrap = results.closest('.response-pane').getBoundingClientRect();
            if (results.scrollHeight > results.clientHeight + 1) failed.push("scroll trapped");
            if (getComputedStyle(results).overflowY !== 'visible') failed.push("inner scrolling");
            for (const card of results.querySelectorAll('.feed-card:not([hidden])')) {
              if (card.getBoundingClientRect().bottom > wrap.bottom + 1) failed.push("card cropped");
            }
            if (wrap.bottom - document.getElementById("review-results").getBoundingClientRect().bottom > 44 &&
                !document.getElementById("review-results").hidden) failed.push("panel whitespace");
          }
          return [...new Set(failed)];
        }""")
        assert not failures, (state, width, failures[:16])
    page.set_viewport_size({"width": 1440, "height": 960})


def _check_usage_comparison(page: Page) -> None:
    page.click("#tab-cost")
    _assert_dashboard_fits(page, "cost")
    assert "2,126,068원" in page.inner_text("#cost-title")
    page.click("#adv-drawer > summary")
    page.select_option("#currency", "usd")
    page.click("#close-access")
    assert "$1,518.62" in page.inner_text("#cost-title")
    page.click("#cost-small-use")
    assert "$186.36" in page.inner_text("#cost-title") and "추가 부담" in page.inner_text("#cost-title")
    page.fill("#cost-reuse", "105")
    assert page.is_visible("#calc-problem") and page.is_hidden("#cost-output")
    page.click("#cost-reset")
    page.click("#adv-drawer > summary")
    page.select_option("#currency", "krw")
    page.click("#close-access")
    page.click("#tab-ops")


def _check_mock_admin_actions(page: Page) -> None:
    """Only the throwaway mock servers and database created by this audit are used."""
    assert page.locator("#mode-info").get_attribute("data-mode") == "mock"
    page.on("dialog", lambda dialog: dialog.accept())
    page.click("#tab-control")
    for scenario, expected in (
        ("normal", "HTTP 200"),
        ("fallback", "mock-sllm"),
        ("rotate", "HTTP 401"),
    ):
        page.click(f'button.sbtn[data-s="{scenario}"]')
        page.wait_for_selector("#send:enabled")
        card = page.locator("#log .feed-card").first
        assert "실행 오류" not in card.inner_text(), scenario
        assert expected in card.text_content(), scenario
        if scenario == "fallback":
            assert "대체 모델" in card.inner_text()
            assert "HTTP 200" in card.text_content()
    page.fill("#prompt", "교체한 키로 회의 시간 안내문을 작성해 주세요.")
    page.click("#send")
    page.wait_for_selector("#send:enabled")
    assert "HTTP 200" in page.locator("#log .feed-card").first.text_content()


def _check_late_diagnosis(page: Page) -> None:
    """Hold an otherwise successful diagnosis until the operator has disconnected."""
    page.click("#tab-ops")
    page.click("#scope-month")
    page.wait_for_selector("#dept-grid .rank-row:nth-child(4)")
    page.locator("#management-tools").evaluate("el => el.open = true")
    page.locator("#admin-tools").evaluate("el => el.open = true")
    held = []
    page.route("**/admin/agent/diagnose", lambda route: held.append(route))
    with page.expect_request("**/admin/agent/diagnose"):
        page.click("#agent-run-btn")
    page.click("#open-access")
    assert len(held) == 1
    held[0].fulfill(
        status=200,
        json={"status": "completed", "diagnosis": "DELAYED_SAMPLE", "usage": {}, "tools_called": []},
    )
    page.wait_for_selector("#dept-grid [data-drill]")
    page.wait_for_timeout(150)
    assert page.locator("#dept-grid [data-drill]").count() == 1
    assert page.is_hidden("#agent-out") and "DELAYED_SAMPLE" not in page.text_content("#agent-diag")
    assert page.is_hidden("#hitl-gate")
    page.unroute("**/admin/agent/diagnose")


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
                ctx = browser.new_context(
                    viewport={"width": 1440, "height": 960}, device_scale_factor=2, reduced_motion="no-preference"
                )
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

                startup_sends = []
                page.on("request", lambda req: startup_sends.append(req.method) if req.method == "POST" else None)
                resp = page.goto(base_url + "/", wait_until="networkidle")
                assert resp is not None and resp.status == 200
                csp_header = resp.headers.get("content-security-policy", "")
                assert "default-src 'none'" in csp_header and "unsafe-inline" not in csp_header
                # A fresh mock instance starts on an honest non-billable example.
                evidence_dir = REPO_ROOT / "evidence"
                assert page.is_visible("#view-ops") and not page.is_visible("#prompt")
                assert page.locator("#scope-sample").get_attribute("aria-pressed") == "true"
                assert page.inner_text("#total-served") == "149건"
                assert page.inner_text("#total-cost") == "43.06원"
                assert "17.78원" in page.inner_text("#total-cost-sub")
                assert page.inner_text("#total-tokens") == "10,253개"
                assert page.inner_text("#token-split") == "입력 2,304 · 출력 7,949"
                page.click("#bill-trigger")
                assert "2,304 토큰" in page.inner_text("#desk-receipt")
                assert "7,949 토큰" in page.inner_text("#desk-receipt")
                assert "실습용" in page.inner_text("#fx-source")
                assert "관리자 연결" in page.inner_text("#billing-dialog")
                page.click("#workload-help > summary")
                assert "PDF" in page.inner_text("#workload-help")
                page.click("#workload-help > summary")
                page.keyboard.press("Escape")
                assert page.inner_text("#total-guard") == "12건"
                assert page.inner_text("#outcome-count") == "161건"
                assert page.locator("#outcome-list b").all_text_contents() == ["104건", "45건", "7건", "5건"]
                assert page.locator("#outcome-ring circle").count() == 4
                assert page.locator("#dept-grid .rank-name").all_text_contents() == ["개발팀", "인사팀", "마케팅팀", "재무팀"]
                _assert_dashboard_fits(page, "dashboard-sample")
                page.mouse.move(4, 4)
                page.evaluate("window.scrollTo(0,0)")
                page.screenshot(caret="initial", path=str(evidence_dir / "console_start.png"), full_page=True)
                page.locator("#overview-board").screenshot(caret="initial", path=str(evidence_dir / "console_dashboard.png"))
                board_light = _settled_styles(page)
                page.click("#theme-dark")
                page.mouse.move(4, 4)
                page.wait_for_timeout(150)
                board_dark = _settled_styles(page)
                page.click("#theme-light")
                page.click('[data-metric="requests_served"]')
                assert page.locator("#dept-grid .rank-value").all_text_contents() == ["60건","44건","25건","20건"]
                page.click('[data-metric="total_tokens"]')
                assert page.locator("#dept-grid .rank-value").all_text_contents() == ["3,711개","2,881개","2,777개","884개"]
                page.click('[data-metric="token_cost_usd"]')
                page.click("#action-detail")
                assert page.inner_text("#focus-team") == "인사팀 상세"
                assert "예산 한도로 차단" in page.inner_text("#team-dialog")
                page.keyboard.press("Escape")
                page.click("#open-basis")
                assert "개인 계정" in page.inner_text("#basis-dialog")
                page.keyboard.press("Escape")
                page.click("#scope-month")
                page.wait_for_selector("#ops-try")
                assert page.inner_text("#total-served") == "0건"
                assert not page.is_visible("#analysis-layout")
                page.click("#scope-session")
                assert not page.is_visible("#ops-keyfigures")
                assert page.is_visible("#ops-try")
                page.click("#scope-sample")
                _check_usage_comparison(page)
                assert not startup_sends
                # Connect the synthetic administrator for a fresh monthly view.
                page.evaluate("document.getElementById('adv-drawer').open = true")
                page.fill("#adminkey", admin_token)
                page.click("#sync-btn")
                page.wait_for_timeout(350)
                page.evaluate("document.getElementById('adv-drawer').open = false")
                page.wait_for_selector('#scope-month[aria-pressed="true"]')
                page.click("#tab-control")
                # 1. Test empty-prompt inline field error validation (must preserve state, no crash)
                page.fill("#prompt", "   ")
                page.click("#send")
                assert page.is_visible("#prompt-error")
                assert page.get_attribute("#prompt", "aria-invalid") == "true"

                # 2. Run real scenarios in the demo tab and explicitly assert on every scenario's rendered proof!
                # Inspecting a stage must never dispatch a demo or change the ledger.
                page.fill("#prompt", "분기 보고서의 핵심 내용을 요약해 줘.")
                for step in page.locator(".step-btn").all():
                    step.click()
                    assert page.is_visible("#stage-spec")
                    step.click()
                assert not page.locator("#log .feed-card").count()
                _assert_dashboard_fits(page, "empty")
                page.evaluate("window.scrollTo(0,0)")
                page.click("#empty-tour-btn")
                page.wait_for_selector("#log .compare-time")
                feed_after_cache = page.locator("#log").inner_text()
                assert "저장된 답변을 다시 사용했습니다" in feed_after_cache
                assert page.locator(".pair-card .compare-cost").last.inner_text() == "0원"
                page.click("#adv-drawer > summary")
                page.select_option("#currency", "usd")
                page.click("#close-access")
                assert page.locator(".pair-card .compare-cost").last.inner_text() == "$0"
                page.click("#adv-drawer > summary")
                page.select_option("#currency", "krw")
                page.click("#close-access")
                assert page.locator(".pair-card .compare-row").count() == 3
                assert page.locator(".first-call").count() == 1
                assert page.locator("#log .compare-time svg").count() == 2
                assert "synthetic answer" not in feed_after_cache
                page.wait_for_timeout(700)
                _assert_dashboard_fits(page, "paired")
                evidence_dir = REPO_ROOT / "evidence"
                page.evaluate("window.scrollTo(0, 0)")
                # Avoid Playwright changing the inline caret style of every form field.
                page.screenshot(caret="initial", path=str(evidence_dir / "console_paper_report.png"), full_page=False)
                page.locator("#log .pair-card").screenshot(caret="initial", path=str(evidence_dir / "console_repeat_result.png"))
                page.click(".first-call > summary")
                assert "첫 번째 질문" in page.locator(".first-call-body").inner_text()
                page.click(".first-call > summary")
                page.click('.pair-card .json-toggle > summary')
                assert "캐시 HIT ($0)" in page.locator(".pair-card .fc-chips").inner_text()
                page.click('.pair-card .json-toggle > summary')
                page.click('[data-filter="guard"]')
                page.click("#filter-empty button")
                assert page.locator("#log .feed-card").count() == 2 and page.is_hidden("#result-nav")
                assert page.input_value("#prompt") == "분기 보고서의 핵심 내용을 요약해 줘."

                # Repeat the reported sequence. Four response cards form three result groups.
                page.click('[data-s="pii"]')
                page.wait_for_selector("#log .feed-card:first-child .pill:text('pii_detected')", state="attached")
                page.wait_for_selector("#send:enabled")
                assert "개인정보" in page.locator("#log").inner_text()
                page.click('[data-s="budget"]')
                page.wait_for_selector("#send:enabled")
                ok_cells = page.locator('#log .race-cell[data-st="ok"]').count()
                blk_cells = page.locator('#log .race-cell[data-st="blk"]').count()
                assert ok_cells + blk_cells == 30 and ok_cells >= 1 and blk_cells >= 1
                assert page.locator("#log .feed-card").count() == 4
                assert page.inner_text("#result-index") == "3묶음 중 1번째"
                page.evaluate("document.querySelectorAll('.composer details').forEach(e=>e.open=true)")
                _assert_dashboard_fits(page, "four-open")
                page.evaluate("document.querySelectorAll('.composer details').forEach(e=>e.open=false)")
                page.click("#result-prev")
                page.click("#log .feed-card:visible .json-toggle > summary")
                feed_after_pii = page.locator("#log").inner_text()
                assert "pii_detected" in feed_after_pii and "HTTP 422" in feed_after_pii
                assert "900101" not in feed_after_pii and "900101" not in page.input_value("#prompt")
                page.click("#result-prev")
                assert page.locator(".compare-time").is_visible()
                page.click(".first-call > summary")
                _assert_dashboard_fits(page, "oldest-details")
                page.click("#result-next")
                page.click("#result-next")
                assert page.locator(".race-grid").is_visible()
                page.wait_for_timeout(400)
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(100)
                tab1_light = _settled_styles(page)

                # Switch to Dark Mode in the demo tab -> audit & screenshot
                page.click("#theme-dark")
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(200)
                tab1_dark = _settled_styles(page)
                page.screenshot(caret="initial", path=str(evidence_dir / "console_graphite_live.png"), full_page=False)

                # Look at the current ledger, then apply a workflow from the demo tab.
                page.click("#theme-light")
                page.click("#tab-ops")
                page.click("#scope-month")
                page.click("#management-tools > summary")
                page.wait_for_selector("#dept-grid [data-drill]")
                page.wait_for_timeout(600)
                assert page.locator("#briefing-list .brief-card").count() >= 1
                assert page.locator("#brain-list .brain-card").count() >= 4
                assert page.locator("#wf-list .wf-card").count() >= 1

                page.click("#tab-control")
                page.click("#team-tools > summary")
                _assert_dashboard_fits(page, "demo-tools")
                page.click('[data-apply-wf="mkt-campaign-brief-v1"]')
                page.wait_for_timeout(200)
                assert page.is_visible("#wf-active-bar")
                page.click("#send")
                page.wait_for_selector("#send:enabled")
                page.click("#tab-ops")
                page.click("#scope-month")
                page.wait_for_timeout(500)
                wf_text = page.locator("#wf-list").text_content()
                assert "ID 태그 요청 1건" in wf_text

                page.evaluate("""() => document.querySelectorAll('#view-ops details').forEach(e=>e.open=true)""")
                _assert_dashboard_fits(page, "ops-all")
                page.evaluate("""() => document.querySelectorAll('#view-ops details').forEach(e=>e.open=false)""")
                page.evaluate("window.scrollTo(0, 0)")
                page.mouse.move(4, 4)
                page.wait_for_timeout(160)
                assert page.locator("#dept-grid [data-drill]").count() == 4
                tab2_light = _settled_styles(page)
                page.screenshot(caret="initial", path=str(evidence_dir / "console_ops_insights.png"), full_page=True)
                page.locator("#overview-board").screenshot(caret="initial", path=str(evidence_dir / "console_month.png"))
                page.click('#dept-grid [data-drill="hr"]')
                page.wait_for_selector("#team-dialog[open]")
                assert "인사팀" in page.inner_text("#focus-team")
                captured_hr = {
                    "served": ok_cells, "budget_blocked": blk_cells,
                    "spent": page.locator('#dept-grid [data-drill="hr"] .rank-value').inner_text(),
                    "remaining": page.locator('#focus-budget strong').inner_text(),
                }
                assert page.locator("#team-dialog .analysis-line").filter(has_text="받은 답변").locator("strong").inner_text() == f"{ok_cells}건"
                page.locator("#team-dialog").screenshot(caret="initial", path=str(evidence_dir / "console_team_detail.png"))
                page.keyboard.press("Escape")

                page.click("#theme-dark")
                page.wait_for_timeout(250)
                tab2_dark = _settled_styles(page)

                motion_checks = _check_response_motion(page)
                _check_mock_admin_actions(page)
                _check_late_diagnosis(page)
                browser.close()
        finally:
            srv_gw.should_exit = True
            srv_f.should_exit = True
            srv_s.should_exit = True

    # Enforce strict SEED v3 thresholds across all dashboard and scenario states
    for state_name, audit in [
        ("dashboard_light", board_light),
        ("dashboard_dark", board_dark),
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
        "motion_checks": motion_checks,
        "usage_checks": {
            "widths": list(LAYOUT_WIDTHS),
            "example": {"requests": 161, "served": 149, "blocked": 12, "posts_on_open": 0,
                        "input_tokens": 2304, "output_tokens": 7949, "total_tokens": 10253},
            "control": ["empty", "two calls", "four cards with both input drawers open", "oldest result and details"],
            "operations": ["all panels open", "team drilldown", "two cost scenarios", "invalid ratio"],
            "clipped_content": 0,
            "late_diagnosis_after_disconnect": "discarded",
            "scenarios": ["normal", "repeat", "privacy", "budget", "fallback", "rotate", "after_rotation"],
            "captured_hr": captured_hr,
            "nested_result_scroll": False,
        },
        "console_errors": 0,
        "page_errors": 0,
        "external_requests": 0,
        "baseline_v6_before_seed": BASELINE_V6,
        "after_v7_seed": {
            "dashboard_light": board_light,
            "dashboard_dark": board_dark,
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
