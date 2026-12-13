"""Automated SEED v3 Design Token Doctor + 3-Pillar Operational Intelligence Hub tests.

Covers:
1. SEED Doctor static CSS, WCAG 2.1 AA contrast, & byte-exact SHA-256 CSP contract on `console.html`:
   - Strictly 12 semantic `--seed-*` color tokens per theme (light & dark) with exact role names.
   - Zero raw `#hex`, `rgb(`, `rgba(`, `hsl(` color literals or `url(http...)` outside `:root` blocks.
   - Zero banned warm cream backgrounds (`#f6f6f4`, `#fafaf8`, `#fdfcf7`, `#f9f7f5`).
   - Automated WCAG 2.1 AA contrast (`>= 4.5:1`) across all 6 foreground tokens on layer/subtle surfaces
     in both Light and Dark themes, plus solid-button contrast (`--seed-on-solid`).
   - Strictly 7 static font sizes (`11/12/13/14/16/20/24px`) and 4 radii (`4/8/12/9999px`).
   - Byte-exact verification that HTTP `GET /` `Content-Security-Policy` SHA-256 hashes match the served
     `<style>` and `<script>` payloads under `default-src 'none'`.
2. Pillar 1 (`GET /v1/ops/briefing`):
   - Deterministic rule triage separating `spent_usd` vs `reserved_usd`, expired orphan vs active holds,
     active upstream 503 fault flag, and strict tenant scope isolation (`fleet` vs department API key).
3. Pillar 2 (`GET /v1/brain/entries` & `POST /admin/brain/notes`):
   - Mandatory `allowed_scope` argument (fail-closed on missing/invalid scope).
   - Strict separation between `public` docs, `admin_only` notes/HITL records, and per-dept notes.
   - Pre-truncation PII guard (`HTTP 422 pii_detected` with zero persistence) and monotonic HITL IDs.
4. End-to-End Governance Loop (Briefing -> Second Brain -> PydanticAI HITL Approval -> Audit):
   - Unapproved `diagnose()` never mutates state; approved `decide()` reaps expired reservation,
     records sanitized `admin_only` `HITL-*` decision (hidden from department keys), and clears alert.
5. Pillar 3 (`GET /v1/recommendations/workflows` & `X-Workflow-ID` + Bounded Memory & Fault Isolation):
   - Strict `(dept_id, workflow_id)` allowlist preventing unbounded `_workflow_stats` memory growth.
   - Honest `ID 태그 요청` labeling, cross-dept `403`, Step 2 PII enforcement, and hot-path fault isolation.
"""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from tests.conftest import TEST_ADMIN_KEY

ROOT = Path(__file__).resolve().parents[2]
CONSOLE_HTML = ROOT / "app" / "gateway" / "static" / "console.html"

EXPECTED_COLOR_TOKENS = {
    "--seed-bg-canvas",
    "--seed-bg-layer",
    "--seed-bg-subtle",
    "--seed-stroke-neutral",
    "--seed-fg-neutral",
    "--seed-fg-muted",
    "--seed-brand-solid",
    "--seed-brand-weak",
    "--seed-positive",
    "--seed-warning",
    "--seed-critical",
    "--seed-critical-weak",
}
ALLOWED_FONT_VARS = {f"var(--seed-font-t{i})" for i in (1, 2, 3, 4, 5, 7, 9)} | {"inherit"}
ALLOWED_RADIUS_VARS = {
    "var(--seed-radius-r1)",
    "var(--seed-radius-r2)",
    "var(--seed-radius-r3)",
    "var(--seed-radius-full)",
    "0",
    "0px",
}
ALLOWED_FONT_SIZES = {"11px", "12px", "13px", "14px", "16px", "20px", "24px"}
ALLOWED_RADII = {"4px", "8px", "12px", "9999px"}
BANNED_CREAM_HEX = {"#f6f6f4", "#fafaf8", "#fdfcf7", "#f9f7f5"}


def _rel_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1, l2 = _rel_luminance(fg_hex), _rel_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.anyio
async def test_seed_doctor_static_css_wcag_contrast_and_byte_exact_csp(build_gateway):
    html = CONSOLE_HTML.read_text(encoding="utf-8")

    # 1. Zero inline style attributes & zero external CDN stylesheets/scripts/fonts/images
    assert ' style="' not in html and " style='" not in html
    assert re.findall(r'(?:src|href)\s*=\s*["\']https?://', html, flags=re.I) == []

    style_blocks = re.findall(r"<style>(.*?)</style>", html, flags=re.S)
    script_blocks = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
    assert len(style_blocks) == 1 and len(script_blocks) == 1
    css_no_comments = re.sub(r"/\*.*?\*/", "", style_blocks[0], flags=re.S)
    assert re.findall(r"url\s*\(\s*['\"]?https?://", css_no_comments, flags=re.I) == []

    # 2. Extract :root and :root[data-theme="dark"] blocks & validate exact 12 semantic color tokens
    root_blocks = re.findall(r":root(?:\[data-theme=\"dark\"\])?\s*\{([^}]*)\}", css_no_comments, flags=re.S)
    assert len(root_blocks) == 2

    def _parse_hex_tokens(block: str) -> dict[str, str]:
        return {
            name.strip(): val.strip().lower()
            for name, val in re.findall(r"(--seed-[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\b", block)
        }

    light_map = _parse_hex_tokens(root_blocks[0])
    dark_map = _parse_hex_tokens(root_blocks[1])
    assert set(light_map.keys()) == EXPECTED_COLOR_TOKENS
    assert set(dark_map.keys()) == EXPECTED_COLOR_TOKENS
    assert len(set(light_map.values())) == 12
    assert len(set(dark_map.values())) == 12
    assert not (set(light_map.values()) & BANNED_CREAM_HEX)

    # 3. Automated WCAG 2.1 AA (>= 4.5:1) contrast check across all foreground & status text tokens
    fg_roles = (
        "--seed-fg-neutral",
        "--seed-fg-muted",
        "--seed-brand-solid",
        "--seed-positive",
        "--seed-warning",
        "--seed-critical",
    )
    for theme_name, tok in [("light", light_map), ("dark", dark_map)]:
        for bg_role in ("--seed-bg-layer", "--seed-bg-subtle"):
            for fg_role in fg_roles:
                ratio = _contrast_ratio(tok[fg_role], tok[bg_role])
                assert ratio >= 4.5, f"WCAG AA contrast failed in {theme_name}: {fg_role} on {bg_role} = {ratio:.2f}:1"
        on_solid = tok["--seed-bg-layer"] if theme_name == "light" else tok["--seed-bg-canvas"]
        for solid_role in ("--seed-brand-solid", "--seed-positive", "--seed-critical"):
            s_ratio = _contrast_ratio(on_solid, tok[solid_role])
            assert s_ratio >= 4.5, f"Solid button contrast failed in {theme_name}: {solid_role} = {s_ratio:.2f}:1"

    # 4. Typography & Radius token definitions and strict usage outside :root
    assert set(re.findall(r"--seed-font-t\d+:\s*([0-9.]+px)", root_blocks[0])) == ALLOWED_FONT_SIZES
    assert set(re.findall(r"--seed-radius-[a-z0-9]+:\s*([0-9.]+px)", root_blocks[0])) == ALLOWED_RADII

    outside_root = re.sub(r":root(?:\[data-theme=\"dark\"\])?\s*\{[^}]*\}", "", css_no_comments, flags=re.S)
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", outside_root) == []
    assert re.findall(r"\brgba?\s*\(", outside_root) == []
    assert re.findall(r"\bhsla?\s*\(", outside_root) == []
    assert "font-style: italic" not in css_no_comments.lower()
    assert re.findall(r"border-left\s*:\s*[3-9]px", css_no_comments, flags=re.I) == []

    # Zero raw Markdown backtick leaks in HTML markup outside <script> and <style>
    html_markup_only = re.sub(r"<(?:script|style)>.*?</(?:script|style)>", "", html, flags=re.S)
    assert "`" not in html_markup_only, "Raw Markdown backtick leaked into visible HTML markup"
    assert 'viewBox="0 0 24 24"' in html_markup_only

    for fs_val in re.findall(r"font-size\s*:\s*([^;\}]+)", outside_root):
        assert fs_val.strip() in ALLOWED_FONT_VARS, f"Disallowed non-SEED font-size: {fs_val}"
    for br_val in re.findall(r"border-radius\s*:\s*([^;\}]+)", outside_root):
        assert br_val.strip() in ALLOWED_RADIUS_VARS, f"Disallowed non-SEED border-radius: {br_val}"

    # 5. Byte-exact HTTP Content-Security-Policy SHA-256 verification against served HTML
    gw = build_gateway()
    resp = await gw.client.get("/")
    assert resp.status_code == 200
    csp = resp.headers["Content-Security-Policy"]
    served_style = re.search(r"<style>(.*?)</style>", resp.text, flags=re.S).group(1).encode("utf-8")
    served_script = re.search(r"<script>(.*?)</script>", resp.text, flags=re.S).group(1).encode("utf-8")
    expected_style_hash = "sha256-" + base64.b64encode(hashlib.sha256(served_style).digest()).decode("ascii")
    expected_script_hash = "sha256-" + base64.b64encode(hashlib.sha256(served_script).digest()).decode("ascii")
    assert "default-src 'none'" in csp
    assert "unsafe-inline" not in csp
    assert f"style-src '{expected_style_hash}'" in csp
    assert f"script-src '{expected_script_hash}'" in csp


@pytest.mark.anyio
async def test_ops_briefing_separates_spent_vs_reserved_and_enforces_scope(build_gateway):
    gw = build_gateway(budgets={"hr": Decimal("0.01")})

    assert (await gw.client.get("/v1/ops/briefing")).status_code == 401

    # Expired orphan reservation on FIN + active reservation on HR (95% of $0.01), plus upstream 503 fault
    gw.store.reserve("fin", Decimal("0.0040"), request_id="req-expired-hold", ttl_s=1)
    gw.store._clock = lambda: datetime.now(timezone.utc) + timedelta(seconds=15)
    gw.store.reserve("hr", Decimal("0.0095"), request_id="req-active-hold", ttl_s=120)
    await gw.client.post(
        "/admin/upstream-fault",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"target": "frontier", "force_503": True},
    )

    # Department API key for 'mkt' must ONLY see 'mkt' scope
    r_mkt = await gw.client.get("/v1/ops/briefing", headers={"X-API-Key": gw.key("mkt")})
    assert r_mkt.status_code == 200
    b_mkt = r_mkt.json()
    assert b_mkt["scope"] == "mkt"
    mkt_rules = {it["rule_id"] for it in b_mkt["items"]}
    assert "OPS-ORPHAN-RESERVATION" not in mkt_rules
    assert all(it["target"] in ("mkt", "frontier", "cache") for it in b_mkt["items"])

    # Admin key sees fleet scope with exact separation of spent vs reserved & expired vs active reservations
    r_adm = await gw.client.get("/v1/ops/briefing", headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert r_adm.status_code == 200
    b_adm = r_adm.json()
    assert b_adm["scope"] == "fleet"
    by_rule = {it["rule_id"]: it for it in b_adm["items"]}

    assert "OPS-UPSTREAM-503-ACTIVE" in by_rule
    assert b_adm["freshness"] == "ledger_live_plus_node_cached_flags"
    assert "frontier.force_503=true" in by_rule["OPS-UPSTREAM-503-ACTIVE"]["metric_evidence"]

    assert "OPS-ORPHAN-RESERVATION" in by_rule
    orphan_ev = by_rule["OPS-ORPHAN-RESERVATION"]["metric_evidence"]
    assert "만료 미해제 1건" in orphan_ev and "진행 중 활성 예약 1건" in orphan_ev

    assert "OPS-BUDGET-CRITICAL" in by_rule
    hr_ev = by_rule["OPS-BUDGET-CRITICAL"]["metric_evidence"]
    assert "확정 지출 $0.0000 + 미정산 예약 $0.0095" in hr_ev


@pytest.mark.anyio
async def test_second_brain_mandatory_scope_pii_guard_and_admin_only_isolation(build_gateway):
    gw = build_gateway()
    hub = gw.app.state.ops_hub

    # 1. Missing or invalid allowed_scope MUST fail-closed
    with pytest.raises(TypeError):
        hub.search_brain("ADR-001")  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="invalid_allowed_scope"):
        hub.search_brain("ADR-001", allowed_scope="anonymous")

    # 2. Search cited public ADRs & verify persistence/heading metadata
    r = await gw.client.get(
        "/v1/brain/entries",
        params={"q": "ADR-001 행 잠금"},
        headers={"X-API-Key": gw.key("dev")},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["instruction_authority"] == "reference_only_never_execute"
    assert data["runtime_notes_persistence"] == "node_local_in_memory"
    adr1 = next(e for e in data["entries"] if e["doc_id"] == "ADR-001")
    assert adr1["source_path"] == "docs/ADR.md"
    assert adr1["section"].startswith("## ADR-001:")

    all_entries = hub.search_brain("", allowed_scope="fleet", limit=25)["entries"]
    assert any(e["doc_id"] == "ADR-007" and e["source_path"] == "docs/ADR.md" for e in all_entries)
    for entry in all_entries:
        assert "`" not in entry["title"], f"Raw backtick leaked in title: {entry['title']}"
        assert entry["decision"].strip() != "결정:", f"Empty decision prefix in {entry['doc_id']}"
        assert "기각한 대안: 되돌림 기준" not in entry["constraints"], f"Stacked prefix bug in {entry['doc_id']}"

    # 3. Operator note containing synthetic PII must be rejected 422 with ZERO persistence
    synthetic_rrn = "900101-" + "1234567"
    r_pii = await gw.client.post(
        "/admin/brain/notes",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={
            "title": "장애 연락망 메모",
            "category": "runbook",
            "scope": "admin_only",
            "decision": f"담당자 식별번호 {synthetic_rrn} 확인",
        },
    )
    assert r_pii.status_code == 422
    assert r_pii.json()["error"]["type"] == "pii_detected"

    r_check = await gw.client.get(
        "/v1/brain/entries",
        params={"category": "runbook"},
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
    )
    assert r_check.json()["entries"] == []

    # 4. admin_only note is visible ONLY to X-Admin-Key (never to department API keys!)
    r_adm_note = await gw.client.post(
        "/admin/brain/notes",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={
            "title": "전사 보안 감사 내부 메모",
            "category": "runbook",
            "scope": "admin_only",
            "decision": "감사 주간 동안 미교체 데모 키 부서를 우선 점검한다.",
        },
    )
    assert r_adm_note.status_code == 201
    adm_note_id = r_adm_note.json()["entry"]["doc_id"]
    assert r_adm_note.json()["persistence"] == "node_local_in_memory"

    r_dev_view = await gw.client.get("/v1/brain/entries", params={"q": "보안 감사 내부"}, headers={"X-API-Key": gw.key("dev")})
    assert not any(e["doc_id"] == adm_note_id for e in r_dev_view.json()["entries"])

    r_fleet_view = await gw.client.get("/v1/brain/entries", params={"q": "보안 감사 내부"}, headers={"X-Admin-Key": TEST_ADMIN_KEY})
    assert any(e["doc_id"] == adm_note_id for e in r_fleet_view.json()["entries"])

    # 5. HR-scoped note is visible to fleet & HR, hidden from MKT
    r_ok = await gw.client.post(
        "/admin/brain/notes",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={
            "title": "HR 월말 배치 경량 모델 우선 지침",
            "category": "finops",
            "scope": "hr",
            "decision": "HR 부서는 월 한도 $0.01 보호를 위해 반복 공지문 작성 시 sLLM 표준 템플릿을 사용한다.",
        },
    )
    assert r_ok.status_code == 201
    note_id = r_ok.json()["entry"]["doc_id"]

    r_hr = await gw.client.get("/v1/brain/entries", params={"q": "월말 배치"}, headers={"X-API-Key": gw.key("hr")})
    assert any(e["doc_id"] == note_id for e in r_hr.json()["entries"])

    r_mkt = await gw.client.get("/v1/brain/entries", params={"q": "월말 배치"}, headers={"X-API-Key": gw.key("mkt")})
    assert not any(e["doc_id"] == note_id for e in r_mkt.json()["entries"])

    # 6. Pre-truncation PII (> 300 chars offset) & monotonic HITL IDs past 50-item cap
    long_tail_pii = ("정상 진단 로그 " * 40) + synthetic_rrn
    e_redacted = hub.record_hitl_decision(
        run_id="run12345678",
        tool_name="reap_expired_reservations",
        approved=True,
        outcome_summary=long_tail_pii,
        target="unrecognized_target",
    )
    assert e_redacted["decision"] == "[REDACTED_BY_PII_GUARD]"
    assert e_redacted["scope"] == "admin_only"

    seen_ids = set()
    for i in range(60):
        item = hub.record_hitl_decision(
            run_id="samepref1234",
            tool_name="recover_upstream_fault",
            approved=False,
            outcome_summary=f"반려 #{i}",
            target="frontier",
        )
        assert item["doc_id"] not in seen_ids
        seen_ids.add(item["doc_id"])


@pytest.mark.anyio
async def test_unified_governance_loop_briefing_brain_hitl_reap(build_gateway):
    gw = build_gateway()
    assert not gw.settings.openai_api_key

    gw.store.reserve("fin", Decimal("0.0050"), request_id="req-orphan-fin-1", ttl_s=1)
    gw.store._clock = lambda: datetime.now(timezone.utc) + timedelta(seconds=15)

    b1 = (await gw.client.get("/v1/ops/briefing", headers={"X-Admin-Key": TEST_ADMIN_KEY})).json()
    assert any(it["rule_id"] == "OPS-ORPHAN-RESERVATION" for it in b1["items"])

    diag = await gw.client.post(
        "/admin/agent/diagnose",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"question": "만료된 고아 예산 예약금(budget_reservations)을 점검하고 회수 조치를 제안해줘"},
    )
    assert diag.status_code == 200
    d_body = diag.json()
    assert d_body["status"] == "awaiting_approval"
    assert "search_ops_second_brain" in {t["tool"] for t in d_body["tools_called"]}
    assert gw.store.get_budget("fin").reserved_usd == Decimal("0.0050")

    run_id = d_body["run_id"]
    tc_id = d_body["pending_approvals"][0]["tool_call_id"]
    dec = await gw.client.post(
        f"/admin/agent/runs/{run_id}/decide",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"approvals": {tc_id: True}},
    )
    assert dec.status_code == 200 and dec.json()["status"] == "completed"
    assert gw.store.get_budget("fin").reserved_usd == Decimal("0")

    b2 = (await gw.client.get("/v1/ops/briefing", headers={"X-Admin-Key": TEST_ADMIN_KEY})).json()
    assert not any(it["rule_id"] == "OPS-ORPHAN-RESERVATION" for it in b2["items"])

    # Fleet HITL decision is visible to admin ('fleet'), NOT leaked to 'mkt' department key
    brain_adm = (
        await gw.client.get("/v1/brain/entries", params={"category": "hitl_decision"}, headers={"X-Admin-Key": TEST_ADMIN_KEY})
    ).json()
    assert len(brain_adm["entries"]) == 1 and brain_adm["entries"][0]["scope"] == "admin_only"

    brain_mkt = (
        await gw.client.get("/v1/brain/entries", params={"category": "hitl_decision"}, headers={"X-API-Key": gw.key("mkt")})
    ).json()
    assert brain_mkt["entries"] == []

    # Also test /decide end-to-end with PII straddling the old 180-char slice boundary AND dept_id="mkt":
    # 1) PII at char ~175..190 MUST be caught (never pre-sliced before detect_pii!)
    # 2) Even when dept_id="mkt", HITL record MUST stay scope="admin_only" (never leaked to mkt/fin dept keys!)
    from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
    from app.gateway.agent import PendingAgentRun

    boundary_rrn = "900101-" + "1234567"
    boundary_reason = ("A" * 115) + boundary_rrn + ("B" * 40)
    ctrl = gw.app.state.agent_controller
    synth_run_id = "runboundary99"
    ctrl._pending[synth_run_id] = PendingAgentRun(
        run_id=synth_run_id,
        created_at=10**10,
        model_used="pydantic-ai:function-model",
        message_history=[
            ModelRequest(parts=[UserPromptPart(content="마케팅팀 키 유출 점검")]),
            ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="rotate_compromised_api_key",
                        args={"dept_id": "mkt", "grace_seconds": 0, "reason": boundary_reason},
                        tool_call_id="tc-boundary-1",
                    )
                ]
            ),
        ],
        pending_approvals=[
            {
                "tool_call_id": "tc-boundary-1",
                "tool_name": "rotate_compromised_api_key",
                "args": {"dept_id": "mkt", "grace_seconds": 0, "reason": boundary_reason},
                "risk": "HIGH",
                "title": "키 교체",
                "impact": "구 키 폐기",
            }
        ],
        tools_trace=[],
        initial_usage={},
    )
    dec2 = await gw.client.post(
        f"/admin/agent/runs/{synth_run_id}/decide",
        headers={"X-Admin-Key": TEST_ADMIN_KEY},
        json={"approvals": {"tc-boundary-1": True}},
    )
    assert dec2.status_code == 200
    brain_adm2 = (
        await gw.client.get("/v1/brain/entries", params={"category": "hitl_decision"}, headers={"X-Admin-Key": TEST_ADMIN_KEY})
    ).json()
    latest_hitl = brain_adm2["entries"][0]
    assert latest_hitl["decision"] == "[REDACTED_BY_PII_GUARD]"
    assert boundary_rrn not in str(latest_hitl)
    assert latest_hitl["scope"] == "admin_only"
    # Even the rotated mkt department itself (with a fresh valid key) or fin CANNOT read admin HITL logs
    assert (
        await gw.client.get("/v1/brain/entries", params={"category": "hitl_decision"}, headers={"X-API-Key": gw.key("fin")})
    ).json()["entries"] == []


@pytest.mark.anyio
async def test_workflow_recommender_bounded_allowlist_guardrails_and_fault_isolation(build_gateway, monkeypatch):
    gw = build_gateway()
    mkt_key = gw.key("mkt")
    hub = gw.app.state.ops_hub

    # 1. Cross-department lookup with department API key is blocked 403
    r_forbidden = await gw.client.get(
        "/v1/recommendations/workflows",
        params={"dept_id": "fin"},
        headers={"X-API-Key": mkt_key},
    )
    assert r_forbidden.status_code == 403
    assert r_forbidden.json()["error"]["type"] == "forbidden_department_scope"

    # 2. Unregistered / cross-dept X-Workflow-ID headers MUST be ignored (prevents unbounded memory DoS)
    for i in range(25):
        c_spam = await gw.client.post(
            "/v1/chat/completions",
            headers={"X-API-Key": mkt_key, "X-Workflow-ID": f"unregistered-spam-{i:04d}"},
            json={"model": "sllm", "prompt": f"스팸 워크플로우 헤더 테스트 {i}"},
        )
        assert c_spam.status_code == 200
    assert len(hub._workflow_stats) == 0

    # 3. Initial state honestly reports "curated_no_samples_yet"
    r0 = await gw.client.get("/v1/recommendations/workflows", headers={"X-API-Key": mkt_key})
    assert r0.status_code == 200
    assert r0.json()["workflow_telemetry_persistence"] == "node_local_in_memory"
    wf0 = next(w for w in r0.json()["workflows"] if w["workflow_id"] == "mkt-campaign-brief-v1")
    assert wf0["evidence_status"] == "curated_no_samples_yet"
    assert "ID 태그 요청 수집 전" in wf0["evidence_label"]

    wf_reuse = next(w for w in r0.json()["workflows"] if w["workflow_id"] == "mkt-team-reuse-guide-v1")
    assert "같은 팀" in wf_reuse["readonly_context_preview"]
    r_fin = await gw.client.get("/v1/recommendations/workflows", headers={"X-API-Key": gw.key("fin")})
    assert r_fin.status_code == 200
    wf_budget = next(w for w in r_fin.json()["workflows"] if w["workflow_id"] == "fin-team-budget-guide-v1")
    assert "예상 비용" in wf_budget["readonly_context_preview"]
    assert not any(w["workflow_id"] == wf_budget["workflow_id"] for w in r0.json()["workflows"])
    assert not any(w["workflow_id"] == wf_reuse["workflow_id"] for w in r_fin.json()["workflows"])

    # 4. Execute registered template twice (MISS then HIT) -> transitions to "measured"
    tpl_prompt = wf0["prompt_template"]
    c1 = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": mkt_key, "X-Workflow-ID": "mkt-campaign-brief-v1"},
        json={"model": "frontier", "prompt": tpl_prompt},
    )
    assert c1.status_code == 200 and c1.headers["X-ModelPort-Cache"] == "MISS"

    c2 = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": mkt_key, "X-Workflow-ID": "mkt-campaign-brief-v1"},
        json={"model": "frontier", "prompt": tpl_prompt},
    )
    assert c2.status_code == 200 and c2.headers["X-ModelPort-Cache"] == "HIT"

    r1 = await gw.client.get("/v1/recommendations/workflows", headers={"X-API-Key": mkt_key})
    wf1 = next(w for w in r1.json()["workflows"] if w["workflow_id"] == "mkt-campaign-brief-v1")
    assert wf1["evidence_status"] == "measured"
    assert "ID 태그 요청 2건" in wf1["evidence_label"]
    assert wf1["observed"]["calls"] == 2 and wf1["observed"]["cache_hits"] == 1

    # 5. Modifying a template prompt to include PII NEVER bypasses Step 2 guardrail
    pii_prompt = tpl_prompt + " 담당자 " + "900101-" + "1234567"
    c_pii = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": mkt_key, "X-Workflow-ID": "mkt-campaign-brief-v1"},
        json={"model": "frontier", "prompt": pii_prompt},
    )
    assert c_pii.status_code == 422
    assert c_pii.json()["error"]["type"] == "pii_detected"
    assert synthetic_not_persisted(gw, "900101-" + "1234567")

    # 6. Hot-path fault isolation: if ops_hub.record_workflow_execution raises, /v1/chat/completions STILL returns 200
    def _boom(**_kwargs):
        raise RuntimeError("simulated telemetry failure")

    monkeypatch.setattr(hub, "record_workflow_execution", _boom)
    c_isolated = await gw.client.post(
        "/v1/chat/completions",
        headers={"X-API-Key": mkt_key, "X-Workflow-ID": "mkt-campaign-brief-v1"},
        json={"model": "sllm", "prompt": "독립 장애 격리 검증용 새 프롬프트"},
    )
    assert c_isolated.status_code == 200


def synthetic_not_persisted(gw, raw_secret: str) -> bool:
    needle = raw_secret.encode("utf-8")
    return needle not in gw.persisted_bytes() and needle not in gw.redis_dump()
