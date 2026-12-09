"""Capture fresh Grafana AX Operations Portal screenshots over DKU OpenVPN via Chrome Playwright.

Usage:
    GRAFANA_URL=http://<NAT_IP>:3000 GRAFANA_ADMIN_PASSWORD=<pw> python scripts/capture_grafana_screenshots.py

Saves:
    evidence/grafana_ax_portal_overview.png
    evidence/grafana_ax_portal_security.png
    evidence/grafana_ax_portal_infra.png
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EV_DIR = ROOT / "evidence"
EV_DIR.mkdir(parents=True, exist_ok=True)


def main() -> int:
    base_url = os.environ.get("GRAFANA_URL", "").rstrip("/")
    password = os.environ.get("GRAFANA_ADMIN_PASSWORD", "")
    user = os.environ.get("GRAFANA_ADMIN_USER", "admin")
    if not base_url or not password:
        print("ERROR: set GRAFANA_URL and GRAFANA_ADMIN_PASSWORD env vars", file=sys.stderr)
        return 1

    dash_url = f"{base_url}/d/modelport-ax-portal/modelport-lite-ax-operations-portal?orgId=1&from=now-30m&to=now&kiosk"

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1100}, ignore_https_errors=True)
        page = context.new_page()

        # Login via Grafana form
        page.goto(f"{base_url}/login", wait_until="networkidle", timeout=30000)
        page.fill('input[name="user"]', user)
        page.fill('input[name="password"]', password)
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle", timeout=30000)
        time.sleep(2)

        # Open AX Operations Portal in kiosk mode (clean, no sidebar clutter)
        page.goto(dash_url, wait_until="networkidle", timeout=30000)
        time.sleep(6)

        # Check for any "No data" cards to report honestly
        body_text = page.inner_text("body")
        no_data_count = body_text.count("No data")
        print(f"Grafana loaded: url={base_url}/d/modelport-ax-portal | no_data_occurrences={no_data_count}")

        # Scroll container in Grafana v11
        def scroll_to(y: int) -> None:
            page.evaluate(
                """(y) => {
                    window.scrollTo(0, y);
                    document.querySelectorAll('[class*="scrollbar-view"], main, .main-view').forEach(el => {
                        if (el.scrollHeight > el.clientHeight + 50) el.scrollTop = y;
                    });
                }""",
                y,
            )
            time.sleep(2.5)

        scroll_to(0)
        page.screenshot(path=str(EV_DIR / "grafana_ax_portal_overview.png"), full_page=False)
        print("Saved evidence/grafana_ax_portal_overview.png")

        scroll_to(1150)
        page.screenshot(path=str(EV_DIR / "grafana_ax_portal_security.png"), full_page=False)
        print("Saved evidence/grafana_ax_portal_security.png")

        scroll_to(2250)
        page.screenshot(path=str(EV_DIR / "grafana_ax_portal_infra.png"), full_page=False)
        print("Saved evidence/grafana_ax_portal_infra.png")

        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
