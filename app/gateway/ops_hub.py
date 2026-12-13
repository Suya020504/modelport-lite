"""Operational Intelligence Hub for Suya AI Desk (v7):
1. Deterministic Operations Briefing (`GET /v1/ops/briefing`):
   Reproducible rule-based bottleneck & missed-risk detection across budget ledger,
   orphan reservations, PII spikes, unrotated demo keys, cache efficiency, and upstream 503 state.
2. Source-Grounded Engineering Second Brain (`GET /v1/brain/entries`, `POST /admin/brain/notes`):
   Idempotent indexer over allowlisted repository ADRs, S1/S4 Postmortems, FinOps & Design docs,
   plus PII-guarded operator decision notes and sanitized HITL governance history.
3. Data-Driven Department Workflow Standardization Recommender (`GET /v1/recommendations/workflows`):
   Combines real per-department audit_logs metrics and opted-in `workflow_id` telemetry
   (never storing raw prompts) with verified PII-safe prompt templates.

Security & Isolation Invariants:
- Never executes on the mandatory failure path of `POST /v1/chat/completions`.
- Zero DDL changes to PostgreSQL schema (preserves 100% `modelport_app` least-privilege RBAC).
- Zero raw prompts or PII ever persisted (`scan_pii()` enforced on operator notes).
- All GET endpoints are strictly read-only; mutations use existing auth & HITL approval gates.
"""

from __future__ import annotations

import pathlib
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from .pii import detect_pii, redact_pii

WORKFLOW_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")

ALLOWED_NOTE_CATEGORIES = ("adr", "postmortem", "finops", "runbook", "hitl_decision", "design")
ALLOWED_DEPT_SCOPES = ("mkt", "dev", "fin", "hr")
ALLOWED_NOTE_SCOPES = ("admin_only", "public", "fleet", "mkt", "dev", "fin", "hr")

# Curated, PII-safe standardized enterprise workflow templates by department.
# Templates NEVER bypass Step 1-5 guardrails: clicking "Apply" in UI only populates the composer.
CURATED_WORKFLOWS: dict[str, list[dict[str, Any]]] = {
    "mkt": [
        {
            "workflow_id": "mkt-campaign-brief-v1",
            "title": "분기 행사 홍보 계획 만들기",
            "category": "콘텐츠 · 캠페인 기획",
            "recommended_model": "frontier",
            "standardization_reason": "대상과 목표를 먼저 정하면 고객 연락처를 입력하지 않고도 팀에서 같은 양식을 쓸 수 있습니다.",
            "prompt_template": "온라인 설명회의 참여를 늘리려고 해. 홍보 목표 하나와 안내 문구 세 줄을 쓰고, 이메일과 사내 게시판에 언제 올릴지 알려 줘.",
        },
        {
            "workflow_id": "mkt-content-topic-matrix-v1",
            "title": "이번 주 뉴스레터 주제 고르기",
            "category": "마케팅 콘텐츠 표준화",
            "recommended_model": "sllm",
            "standardization_reason": "주제 후보를 가볍게 정리할 때는 단가가 낮은 경량 모델을 먼저 써 볼 수 있습니다.",
            "prompt_template": "회사에서 AI 사용료를 줄이려는 팀장을 위한 글 주제 세 가지를 추천해 줘. 주제마다 독자가 궁금해할 질문도 한 줄로 적어 줘.",
        },
        {
            "workflow_id": "mkt-team-reuse-guide-v1",
            "title": "팀에서 자주 묻는 질문 정리하기",
            "category": "업무 안내",
            "recommended_model": "sllm",
            "readonly_context_preview": "같은 팀에서 같은 모델과 질문을 사용해야 이전 답변을 다시 쓸 수 있습니다.",
            "standardization_reason": "동료들이 반복해서 묻는 내용을 같은 양식으로 작성하면, 이전 답변을 언제 다시 써도 되는지 확인하기 쉽습니다.",
            "prompt_template": "마케팅팀 주간 회의 안내문을 다듬어 줘. 매주 월요일 오전 10시에 지난주 결과와 이번 주 일정을 함께 확인합니다. 준비물과 진행 순서를 두 문장으로 작성해 줘.",
        },
    ],
    "dev": [
        {
            "workflow_id": "dev-sre-triage-checklist-v1",
            "title": "답변이 느릴 때 확인할 순서",
            "category": "SRE 장애 트리아지",
            "recommended_model": "frontier",
            "standardization_reason": "요청을 보낸 쪽의 대기 시간과 서버의 처리 시간을 나눠 보면 어느 구간이 느린지 파악하기 쉽습니다.",
            "prompt_template": "회사 앱에서 AI 답변을 받기까지 오래 걸려. 앱 연결, 요청 서버, 답변 저장소, AI 제공사 중 어디가 느린지 점검할 순서를 알려 줘.",
        },
        {
            "workflow_id": "dev-sec-pr-guardrail-v1",
            "title": "배포 전 비용·권한 점검표",
            "category": "DevSecOps 표준화",
            "recommended_model": "sllm",
            "standardization_reason": "예산이나 접속 권한을 바꾸는 코드는 배포 전에 여러 건을 동시에 보내는 경우도 확인해야 합니다.",
            "prompt_template": "여러 팀이 동시에 질문할 때 예산이 초과되거나 다른 팀의 기록을 볼 수 있는지 확인할 개발팀 점검표를 만들어 줘.",
        },
    ],
    "fin": [
        {
            "workflow_id": "fin-monthly-variance-v1",
            "title": "월간 AI 비용 보고서 양식",
            "category": "FinOps 정산 보고",
            "recommended_model": "frontier",
            "standardization_reason": "사용한 금액과 추정 절감액을 구분해야 회사가 실제로 지급할 돈을 과소평가하지 않습니다.",
            "prompt_template": "팀별 AI 사용료를 보고할 빈 양식을 만들어 줘. 답변 수, 사용 금액, 월 한도, 예산 때문에 거절된 건수와 다음 달 조치를 포함해 줘.",
        },
        {
            "workflow_id": "fin-cache-breakeven-v1",
            "title": "운영비까지 고려한 도입 검토",
            "category": "투자 타당성(ROI) 검토",
            "recommended_model": "sllm",
            "standardization_reason": "사용량이 적으면 운영비가 절감액보다 클 수 있습니다. 재사용으로 아끼는 금액과 운영비를 함께 검토합니다.",
            "prompt_template": "회사의 AI 사용료와 관리 서비스를 도입한 뒤의 비용을 비교할 때 무엇을 확인해야 할지 정리해 줘. 서버 비용과 기존 구독료가 어떻게 달라지는지도 설명해 줘.",
        },
        {
            "workflow_id": "fin-team-budget-guide-v1",
            "title": "월 예산과 남은 금액 안내하기",
            "category": "예산 안내",
            "recommended_model": "sllm",
            "readonly_context_preview": "월 예산에서 사용한 금액과 처리 중인 질문의 예상 비용을 뺀 금액이 잔액입니다.",
            "standardization_reason": "결제 내역을 붙여 넣지 않고도 여러 질문을 동시에 보냈을 때 한도가 적용되는 이유를 설명할 수 있습니다.",
            "prompt_template": "질문을 보내면 예상 비용을 먼저 잡아 두고 답변이 오면 실제 사용분으로 바꿔요. 정산 후 잔액이 남아도 방금 보낸 질문은 거절될 수 있다는 점을 팀원에게 두 문장으로 안내해 줘.",
        },
    ],
    "hr": [
        {
            "workflow_id": "hr-policy-faq-safe-v1",
            "title": "직원용 AI 사용 수칙 작성하기",
            "category": "사내 규정 FAQ (저예산 최적화)",
            "recommended_model": "sllm",
            "standardization_reason": "실제 직원의 정보 없이도 새로 입사한 직원에게 안전한 사용 방식을 안내할 수 있습니다.",
            "prompt_template": "직원에게 회사 AI 사용 수칙 세 가지를 짧게 알려 줘. 고객 연락처, 비밀키, 회사 기밀을 입력하지 말아야 하는 이유를 덧붙여 줘.",
        },
    ],
}


ALLOWED_WORKFLOW_KEYS: frozenset[tuple[str, str]] = frozenset(
    (dept_id, tpl["workflow_id"])
    for dept_id, templates in CURATED_WORKFLOWS.items()
    for tpl in templates
)


@dataclass
class WorkflowStat:
    calls: int = 0
    cache_hits: int = 0
    cost_usd: Decimal = Decimal("0")
    saved_usd: Decimal = Decimal("0")
    total_latency_ms: int = 0
    last_used_at: str = ""


class OpsIntelligenceHub:
    """Read-only operational triage, source-grounded Second Brain, and workflow recommender."""

    def __init__(self, repo_root: pathlib.Path | None = None):
        if repo_root is None:
            repo_root = pathlib.Path(__file__).resolve().parents[2]
        self._root = repo_root
        self._lock = threading.Lock()
        self._doc_entries: list[dict[str, Any]] = []
        self._operator_notes: list[dict[str, Any]] = []
        self._hitl_decisions: list[dict[str, Any]] = []
        self._hitl_seq: int = 0
        self._workflow_stats: dict[tuple[str, str], WorkflowStat] = {}
        self.reindex_documents()

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    # ------------------------------------------------------------------
    # Pillar 2: Source-Grounded Engineering Second Brain
    # ------------------------------------------------------------------
    def reindex_documents(self) -> int:
        """Idempotently parse allowlisted project Markdown docs into cited knowledge entries."""
        entries: list[dict[str, Any]] = []
        ts = self._now_iso()

        # 1. Parse docs/ADR.md (ADR-001 .. ADR-006)
        adr_path = self._root / "docs" / "ADR.md"
        if adr_path.exists():
            txt = adr_path.read_text(encoding="utf-8", errors="ignore")
            blocks = re.split(r"(?m)^##\s+(ADR-\d+:\s+.+)$", txt)
            for idx in range(1, len(blocks), 2):
                heading = blocks[idx].strip()
                body = blocks[idx + 1] if idx + 1 < len(blocks) else ""
                adr_id = heading.split(":", 1)[0].strip()
                clean_heading = self._strip_md_inline(heading)
                decision = self._extract_bullet_section(body, ("결정", "맥락"))
                constraints = self._extract_bullet_section(body, ("되돌림 기준", "정직한 제약", "기각한 대안"))
                raw_decision = decision or self._compact_lines(body, 260)
                raw_rationale = self._extract_bullet_section(body, ("맥락", "기각한 대안")) or "아키텍처 트레이드오프 및 운영 불변식 보호"
                raw_constraints = constraints or "상용 확장 시 되돌림 기준(Reversal Threshold) 적용"
                entries.append(
                    {
                        "doc_id": adr_id,
                        "category": "adr",
                        "title": redact_pii(clean_heading)[0],
                        "decision": redact_pii(raw_decision)[0],
                        "rationale": redact_pii(raw_rationale)[0],
                        "constraints": redact_pii(raw_constraints)[0],
                        "source_path": "docs/ADR.md",
                        "section": redact_pii(f"## {clean_heading}")[0],
                        "scope": "public",
                        "persistence": "repository_markdown",
                        "indexed_at": ts,
                    }
                )

        # 2. Parse scenarios/S1_failover_postmortem.md & S4_security_postmortem.md
        for doc_id, rel_path, label in [
            ("S1-POSTMORTEM", "scenarios/S1_failover_postmortem.md", "S1 복합 장애 및 PG16 무재기동 페일오버 포스트모템"),
            ("S4-POSTMORTEM", "scenarios/S4_security_postmortem.md", "S4 유출 키 즉시 폐기 · PII 원문 0건 · 경보 전이 포스트모템"),
        ]:
            p = self._root / rel_path
            if p.exists():
                txt = p.read_text(encoding="utf-8", errors="ignore")
                first_h = self._extract_first_heading(txt) or label
                entries.append(
                    {
                        "doc_id": doc_id,
                        "category": "postmortem",
                        "title": label,
                        "decision": redact_pii(self._compact_lines(txt, 280))[0],
                        "rationale": "W14 7섹션 포스트모템 및 원인 3분류(트리거·잠재·증폭) 실측 기록",
                        "constraints": "내부 VIP .100 실측 vs 외부 NAT 정적 포워딩 경계, 비동기 복제 및 Alertmanager 미배치 한계 명시",
                        "source_path": rel_path,
                        "section": redact_pii(first_h)[0],
                        "scope": "public",
                        "persistence": "repository_markdown",
                        "indexed_at": ts,
                    }
                )

        # 3. Parse docs/finops_analysis.md & docs/DESIGN_SYSTEM.md
        for doc_id, rel_path, cat, label in [
            ("FINOPS-5VM", "docs/finops_analysis.md", "finops", "5-VM HA ($202/월) 손익분기 5.10% 및 2차원 민감도 모델"),
            ("SEED-DESIGN-V3", "docs/DESIGN_SYSTEM.md", "design", "당근 SEED v3 시맨틱 토큰(12색·7타이포·4반경) 및 AI 슬롭 방지 6대 규칙"),
        ]:
            p = self._root / rel_path
            if p.exists():
                txt = p.read_text(encoding="utf-8", errors="ignore")
                first_h = self._extract_first_heading(txt) or label
                entries.append(
                    {
                        "doc_id": doc_id,
                        "category": cat,
                        "title": label,
                        "decision": redact_pii(self._compact_lines(txt, 260))[0],
                        "rationale": "정량 측정 및 재현 가능한 설계 계약 유지",
                        "constraints": "합성 단가표 가정치 vs k6 실측 분리 · Strict Hash CSP(default-src 'none') 준수",
                        "source_path": rel_path,
                        "section": redact_pii(first_h)[0],
                        "scope": "public",
                        "persistence": "repository_markdown",
                        "indexed_at": ts,
                    }
                )

        with self._lock:
            self._doc_entries = entries
        return len(entries)

    @staticmethod
    def _strip_md_inline(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[*`]+", "", text or "")).strip()

    @staticmethod
    def _extract_first_heading(text: str) -> str:
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#"):
                return re.sub(r"[*`]+", "", s).strip()[:120]
        return ""

    @staticmethod
    def _compact_lines(text: str, limit: int = 260) -> str:
        cleaned = []
        for raw in text.splitlines():
            s = raw.strip()
            if not s or s.startswith(("#", "|---", "```", "![")):
                continue
            s = re.sub(r"[*`>]+", "", s).strip()
            if s:
                cleaned.append(s)
            if sum(len(x) for x in cleaned) >= limit:
                break
        joined = " ".join(cleaned)
        return (joined[: limit - 1] + "…") if len(joined) > limit else joined

    @staticmethod
    def _extract_bullet_section(body: str, prefixes: tuple[str, ...]) -> str:
        out: list[str] = []
        capture = False
        for line in body.splitlines():
            raw = line.rstrip()
            s = raw.strip()
            if not s:
                continue
            is_top_bullet = raw.startswith("- **")
            if is_top_bullet:
                capture = any(f"**{p}" in s for p in prefixes)
                if capture:
                    after_colon = s.split(":", 1)[1].strip() if ":" in s else ""
                    clean_top = re.sub(r"[*`]+", "", after_colon).strip()
                    if clean_top:
                        out.append(clean_top)
            elif capture:
                if s.startswith(("#", "|---", "```")):
                    continue
                sub = re.sub(r"^(?:[-*]|\d+\.)\s*", "", s)
                clean_sub = re.sub(r"[*`]+", "", sub).strip()
                if clean_sub:
                    out.append(clean_sub)
            if sum(len(x) for x in out) >= 260:
                break
        joined = " ".join(out)
        return (joined[:259] + "…") if len(joined) > 260 else joined

    def record_hitl_decision(
        self,
        *,
        run_id: str,
        tool_name: str,
        approved: bool,
        outcome_summary: str,
        target: str = "admin_only",
        execution_failed: bool = False,
    ) -> dict[str, Any]:
        """Record a sanitized HITL governance event into the node-local Second Brain view.

        Security rules:
        - Run `detect_pii()` BEFORE truncation across ALL free-text fields (`tool_name`, `target`, `outcome_summary`).
        - ALL HITL audit entries are strictly `'admin_only'` (never exposed to department API keys).
        - Separate approved+succeeded, approved+failed, and operator-rejected states.
        - Monotonic sequence ID assigned INSIDE `self._lock` so bounded-list pruning never causes ID collisions.
        """
        raw_tool = re.sub(r"\s+", " ", str(tool_name or "unknown_tool")).strip()
        raw_target = re.sub(r"\s+", " ", str(target or "admin_only")).strip().lower()
        raw_outcome = re.sub(r"\s+", " ", str(outcome_summary or "")).strip()

        # Check PII BEFORE slicing so boundary-split tokens (e.g., at char 180) cannot slip past detection!
        if detect_pii(f"{raw_tool}\n{raw_target}\n{raw_outcome}"):
            safe_summary = "[REDACTED_BY_PII_GUARD]"
        else:
            safe_summary = raw_outcome[:280]
        safe_tool = redact_pii(raw_tool)[0][:80]
        safe_target = redact_pii(raw_target)[0][:40]
        state_label = (
            "운영자 반려"
            if not approved
            else ("승인 후 실행 실패" if execution_failed else "승인 실행 완료")
        )

        with self._lock:
            self._hitl_seq += 1
            seq = self._hitl_seq
            entry = {
                "doc_id": f"HITL-{run_id[:8].upper()}-{seq}",
                "category": "hitl_decision",
                "title": f"HITL {state_label} · {safe_tool} ({safe_target})",
                "decision": safe_summary or state_label,
                "rationale": "PydanticAI requires_approval=True 운영자 승인 게이트 감사 요약 (영속 원장은 audit_logs 참조)",
                "constraints": "관리자 전용(admin_only) · 현재 게이트웨이 프로세스 로컬 메모리 뷰 (최대 50건 보관)",
                "source_path": f"runtime://node-local/hitl/{run_id[:12]}",
                "section": safe_tool,
                "scope": "admin_only",
                "persistence": "node_local_in_memory",
                "indexed_at": self._now_iso(),
            }
            self._hitl_decisions.insert(0, entry)
            del self._hitl_decisions[50:]
        return entry

    def add_operator_note(
        self,
        *,
        title: str,
        category: str,
        decision: str,
        rationale: str = "",
        constraints: str = "",
        scope: str = "admin_only",
    ) -> dict[str, Any]:
        """Add a node-local operator runbook/decision note after strict length & PII guard checks."""
        cat = (category or "runbook").strip().lower()
        if cat not in ALLOWED_NOTE_CATEGORIES:
            raise ValueError("invalid_category")
        sc = (scope or "admin_only").strip().lower()
        if sc not in ALLOWED_NOTE_SCOPES:
            raise ValueError("invalid_scope")
        # Normalize legacy 'fleet' note scope alias to 'admin_only' (never accidentally expose to all dept keys unless 'public')
        normalized_scope = "admin_only" if sc == "fleet" else sc

        t = (title or "").strip()
        d = (decision or "").strip()
        r = (rationale or "").strip()
        c = (constraints or "").strip()
        if not t or not d:
            raise ValueError("missing_required_fields")
        if len(t) > 120 or len(d) > 400 or len(r) > 400 or len(c) > 300:
            raise ValueError("field_too_long")

        combined = f"{t}\n{d}\n{r}\n{c}"
        pii_types = detect_pii(combined)
        if pii_types:
            err = ValueError("pii_detected")
            err.pii_types = list(pii_types)  # type: ignore[attr-defined]
            raise err

        entry = {
            "doc_id": f"NOTE-{uuid.uuid4().hex[:8].upper()}",
            "category": cat,
            "title": t,
            "decision": d,
            "rationale": r or "운영자 수동 의사결정·런북 기록",
            "constraints": c or "정의된 PII 패턴 스캔 통과 · 현재 노드 로컬 메모리 보관(재시작 시 초기화)",
            "source_path": "runtime://node-local/operator-notes",
            "section": cat,
            "scope": normalized_scope,
            "persistence": "node_local_in_memory",
            "indexed_at": self._now_iso(),
        }
        with self._lock:
            self._operator_notes.insert(0, entry)
            del self._operator_notes[100:]
        return entry

    def search_brain(
        self,
        query: str = "",
        *,
        allowed_scope: str,
        category: str = "",
        limit: int = 8,
        node_name: str = "gateway",
    ) -> dict[str, Any]:
        """Search cited ADRs, Postmortems, FinOps/Design docs, and authorized operator notes.

        `allowed_scope` is REQUIRED (no default):
        - `'fleet'` (authenticated X-Admin-Key): sees `'public'`, `'admin_only'`, and all department scopes.
        - `'mkt'|'dev'|'fin'|'hr'` (authenticated department API key): sees ONLY `'public'` and its own `allowed_scope`
          (never `'admin_only'` and never another department's notes/HITL records).
        """
        scope_norm = (allowed_scope or "").strip().lower()
        if scope_norm != "fleet" and scope_norm not in ALLOWED_DEPT_SCOPES:
            raise ValueError("invalid_allowed_scope")
        q = (query or "").strip().lower()[:160]
        cat = (category or "").strip().lower()
        lim = max(1, min(20, int(limit)))

        with self._lock:
            pool = list(self._hitl_decisions) + list(self._operator_notes) + list(self._doc_entries)

        if scope_norm == "fleet":
            visible = pool
        else:
            visible = [e for e in pool if e.get("scope") in ("public", scope_norm)]

        if cat and cat != "all":
            visible = [e for e in visible if e.get("category") == cat]

        if q:
            tokens = [tok for tok in re.split(r"[\s,./·\-_()]+", q) if len(tok) >= 2]
            scored: list[tuple[int, int, dict[str, Any]]] = []
            for idx, e in enumerate(visible):
                hay = " ".join(
                    str(e.get(k, "")) for k in ("doc_id", "title", "decision", "rationale", "constraints", "source_path", "category")
                ).lower()
                score = (5 if q in hay else 0) + sum(2 if tok in str(e.get("title", "")).lower() else (1 if tok in hay else 0) for tok in tokens)
                if score > 0:
                    scored.append((score, -idx, e))
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            matched = [item[2] for item in scored[:lim]]
        else:
            matched = visible[:lim]

        return {
            "as_of": self._now_iso(),
            "node": node_name,
            "scope": scope_norm,
            "runtime_notes_persistence": "node_local_in_memory",
            "query": query[:160],
            "category": cat or "all",
            "total_available": len(visible),
            "instruction_authority": "reference_only_never_execute",
            "entries": matched,
        }

    # ------------------------------------------------------------------
    # Pillar 1: Deterministic Operations Briefing
    # ------------------------------------------------------------------
    def build_briefing(
        self,
        *,
        depts_summary: list[dict[str, Any]],
        security_snap: dict[str, Any],
        upstream_faults: dict[str, Any],
        cache_enabled: bool,
        cache_ok: bool,
        store_backend: str,
        cache_backend: str,
        node_name: str,
        allowed_scope: str = "fleet",
    ) -> dict[str, Any]:
        """Evaluate reproducible operational rules over live ledger, reservations, keys & upstream."""
        as_of = self._now_iso()
        is_fleet = allowed_scope == "fleet"
        scoped_depts = (
            depts_summary
            if is_fleet
            else [d for d in depts_summary if d.get("dept_id") == allowed_scope]
        )

        items: list[dict[str, Any]] = []

        # 1. Node-cached upstream fault injection flag (never overclaim live external upstream health probe)
        if upstream_faults.get("frontier"):
            items.append(
                {
                    "rule_id": "OPS-UPSTREAM-503-ACTIVE",
                    "severity": "critical",
                    "target": "frontier",
                    "title": "현재 노드 장애 주입 캐시: frontier force_503=true 기록됨",
                    "metric_evidence": "관측(노드 로컬 마지막 응답 상태, 실시간 업스트림 직접 조회 아님): frontier.force_503=true · 조건부 영향: 장애 유지 시 sLLM 폴백 경로 진입",
                    "doc_ref": {"doc_id": "S1-POSTMORTEM", "source_path": "scenarios/S1_failover_postmortem.md"},
                    "action": {
                        "type": "hitl_prompt" if is_fleet else "open_brain",
                        "label": "장애 복구 승인 요청" if is_fleet else "S1 폴백 설계 근거 보기",
                        "payload": "메인 모델(frontier) 503 장애 주입 상태를 점검하고 정상 복구 승인을 요청해줘" if is_fleet else "S1-POSTMORTEM",
                    },
                }
            )

        # 2. Crash-orphaned expired reservations vs active in-flight holds (fleet admin view)
        exp_cnt = int(security_snap.get("expired_reservations_count") or 0)
        exp_usd = float(security_snap.get("expired_reservations_usd") or 0.0)
        act_cnt = int(security_snap.get("active_reservations_count") or 0)
        act_usd = float(security_snap.get("active_reservations_usd") or 0.0)
        if is_fleet and exp_cnt > 0:
            items.append(
                {
                    "rule_id": "OPS-ORPHAN-RESERVATION",
                    "severity": "warning",
                    "target": "ledger",
                    "title": f"만료 후 미정산 예약금 {exp_cnt}건 (${exp_usd:.6f}) 회수 대기",
                    "metric_evidence": f"만료 미해제 {exp_cnt}건(${exp_usd:.6f}) · 진행 중 활성 예약 {act_cnt}건(${act_usd:.6f}) 분리 집계",
                    "doc_ref": {"doc_id": "ADR-001", "source_path": "docs/ADR.md"},
                    "action": {
                        "type": "hitl_prompt",
                        "label": "예약 해제 승인 요청",
                        "payload": "만료된 고아 예산 예약금(budget_reservations)을 점검하고 회수 조치를 제안해줘",
                    },
                }
            )

        # 3. Per-department budget bottleneck (strictly separating spent_usd vs reserved_usd!)
        for d in scoped_depts:
            dept_id = str(d["dept_id"])
            limit_usd = float(d.get("monthly_budget_usd") or 0.0)
            spent_usd = float(d.get("spent_usd") or 0.0)
            res_usd = float(d.get("reserved_usd") or 0.0)
            ratio = float(d.get("budget_used_ratio") or 0.0)
            b429 = int(d.get("budget_blocked") or 0)
            if ratio >= 0.90 or b429 > 0:
                items.append(
                    {
                        "rule_id": "OPS-BUDGET-CRITICAL",
                        "severity": "critical",
                        "target": dept_id,
                        "title": f"{dept_id.upper()} 예산 소진율 {ratio * 100:.1f}% · 한도 차단 {b429}건",
                        "metric_evidence": f"확정 지출 ${spent_usd:.4f} + 미정산 예약 ${res_usd:.4f} / 월 한도 ${limit_usd:.2f} (429 차단 {b429}건)",
                        "doc_ref": {"doc_id": "ADR-001", "source_path": "docs/ADR.md"},
                        "action": {
                            "type": "open_workflows",
                            "label": f"{dept_id.upper()} 저비용 템플릿 보기",
                            "payload": dept_id,
                        },
                    }
                )
            elif ratio >= 0.80:
                items.append(
                    {
                        "rule_id": "OPS-BUDGET-SOFTCAP",
                        "severity": "warning",
                        "target": dept_id,
                        "title": f"{dept_id.upper()} 예산 80% Soft-Cap 구간 진입 ({ratio * 100:.1f}%)",
                        "metric_evidence": f"확정 지출 ${spent_usd:.4f} + 미정산 예약 ${res_usd:.4f} / 월 한도 ${limit_usd:.2f} (sLLM 절약 라우팅 권장)",
                        "doc_ref": {"doc_id": "ADR-002", "source_path": "docs/ADR.md"},
                        "action": {
                            "type": "open_brain",
                            "label": "Soft-Cap 정책 근거 보기",
                            "payload": "ADR-002",
                        },
                    }
                )

        # 4. PII block ratio & minimum sample rule
        pii_by_dept = security_snap.get("pii_blocked_by_dept") or {}
        rot_by_dept = security_snap.get("key_rotations_by_dept") or {}
        for d in scoped_depts:
            dept_id = str(d["dept_id"])
            pii_cnt = int(pii_by_dept.get(dept_id, d.get("pii_blocked", 0)) or 0)
            served = int(d.get("requests_served") or 0)
            total_attempts = served + pii_cnt + int(d.get("budget_blocked") or 0)
            pii_ratio = (pii_cnt / total_attempts) if total_attempts > 0 else 0.0
            if pii_cnt >= 3 and pii_ratio >= 0.03:
                items.append(
                    {
                        "rule_id": "OPS-PII-SPIKE",
                        "severity": "warning",
                        "target": dept_id,
                        "title": f"{dept_id.upper()} 개인정보 포함 질문 차단 {pii_cnt}건 (관측 분모 대비 {pii_ratio * 100:.1f}%)",
                        "metric_evidence": f"관측 분모(정상+PII차단+예산차단) {total_attempts}건 중 Step 2 PII 422 차단 {pii_cnt}건",
                        "doc_ref": {"doc_id": "S4-POSTMORTEM", "source_path": "scenarios/S4_security_postmortem.md"},
                        "action": {
                            "type": "hitl_prompt" if is_fleet else "open_brain",
                            "label": f"{dept_id.upper()} 키 교체 승인 요청" if is_fleet else "PII 차단 정책 보기",
                            "payload": f"{dept_id} 부서 키 유출 의심 보안 이상을 점검하고 키 교체 승인을 요청해줘" if is_fleet else "ADR-005",
                        },
                    }
                )

        # 5. Cache state distinction: disabled vs degraded vs insufficient sample vs low hit rate
        total_served = sum(int(d.get("requests_served") or 0) for d in scoped_depts)
        total_hits = sum(int(d.get("cache_hits") or 0) for d in scoped_depts)
        hit_rate = (total_hits / total_served) if total_served > 0 else 0.0
        if not cache_enabled:
            items.append(
                {
                    "rule_id": "OPS-CACHE-DISABLED",
                    "severity": "info",
                    "target": "cache",
                    "title": "프롬프트 캐시 비활성화 설정 상태 (CACHE_ENABLED=false)",
                    "metric_evidence": f"현재 캐시 백엔드: {cache_backend} · 모든 질의가 업스트림 모델을 직접 호출함",
                    "doc_ref": {"doc_id": "ADR-003", "source_path": "docs/ADR.md"},
                    "action": {"type": "open_brain", "label": "캐시 격리 설계 보기", "payload": "ADR-003"},
                }
            )
        elif not cache_ok:
            items.append(
                {
                    "rule_id": "OPS-CACHE-BYPASS",
                    "severity": "warning",
                    "target": "cache",
                    "title": "캐시 연결 점검 실패 — 서킷브레이커 BYPASS 우회 대상",
                    "metric_evidence": f"관측: {cache_backend}.ping()=false · 영향: Step 3 캐시 조회 생략(BYPASS) 경로 진입",
                    "doc_ref": {"doc_id": "ADR-002", "source_path": "docs/ADR.md"},
                    "action": {"type": "open_brain", "label": "서킷브레이커 기준 보기", "payload": "ADR-002"},
                }
            )
        elif total_served < 5:
            items.append(
                {
                    "rule_id": "OPS-CACHE-SAMPLE-LOW",
                    "severity": "info",
                    "target": "cache",
                    "title": f"캐시 효율 판정 표본 부족 (현재 정상 응답 {total_served}건)",
                    "metric_evidence": "최소 5건 이상 누적 시 부서별 적중률·절감 추세 판정이 활성화됩니다.",
                    "doc_ref": {"doc_id": "FINOPS-5VM", "source_path": "docs/finops_analysis.md"},
                    "action": {"type": "open_workflows", "label": "표준 프롬프트 템플릿 보기", "payload": scoped_depts[0]["dept_id"] if scoped_depts else "mkt"},
                }
            )
        elif hit_rate < 0.15:
            items.append(
                {
                    "rule_id": "OPS-CACHE-LOW-HIT",
                    "severity": "info",
                    "target": "cache",
                    "title": f"이번 달 답변 재사용률 {hit_rate * 100:.1f}% (알림 기준 15% 미만)",
                    "metric_evidence": f"이번 달 답변 {total_served}건 중 재사용 {total_hits}건 · 반복 업무와 양식을 확인하세요",
                    "doc_ref": {"doc_id": "FINOPS-5VM", "source_path": "docs/finops_analysis.md"},
                    "action": {"type": "open_workflows", "label": "표준 템플릿 추천 열기", "payload": scoped_depts[0]["dept_id"] if scoped_depts else "mkt"},
                }
            )

        # 6. Initial synthetic demo key rotation hygiene check (metadata only, zero raw key!)
        unrotated = [str(d["dept_id"]) for d in scoped_depts if int(rot_by_dept.get(str(d["dept_id"]), 0)) == 0]
        if unrotated:
            items.append(
                {
                    "rule_id": "OPS-DEMO-KEY-HYGIENE",
                    "severity": "info",
                    "target": ",".join(unrotated),
                    "title": f"초기 데모 키 교체 이력 없음 ({', '.join(x.upper() for x in unrotated)})",
                    "metric_evidence": "키 원문 미조회 · key_rotated 감사 이벤트 0건 기준 판정 (실운영 배포 직후 로테이션 권장)",
                    "doc_ref": {"doc_id": "S4-POSTMORTEM", "source_path": "scenarios/S4_security_postmortem.md"},
                    "action": {"type": "open_brain", "label": "키 교체 런북 보기", "payload": "S4-POSTMORTEM"},
                }
            )

        sev_rank = {"critical": 0, "warning": 1, "info": 2}
        items.sort(key=lambda x: sev_rank.get(x["severity"], 9))

        counts = {
            "critical": sum(1 for x in items if x["severity"] == "critical"),
            "warning": sum(1 for x in items if x["severity"] == "warning"),
            "info": sum(1 for x in items if x["severity"] == "info"),
        }
        return {
            "as_of": as_of,
            "freshness": "ledger_live_plus_node_cached_flags",
            "node": node_name,
            "scope": allowed_scope,
            "backends": {"store": store_backend, "cache": cache_backend},
            "summary_counts": counts,
            "items": items,
        }

    # ------------------------------------------------------------------
    # Pillar 3: Data-Driven Workflow Standardization Recommender
    # ------------------------------------------------------------------
    def record_workflow_execution(
        self,
        *,
        dept_id: str,
        workflow_id: str,
        cache_hit: bool,
        cost_usd: Decimal,
        saved_usd: Decimal,
        latency_ms: int,
    ) -> None:
        """Record execution count strictly for allowlisted `(dept_id, workflow_id)` pairs (bounded memory)."""
        wf_clean = (workflow_id or "").strip()
        if not WORKFLOW_ID_RE.match(wf_clean):
            return
        key = (dept_id, wf_clean)
        if key not in ALLOWED_WORKFLOW_KEYS:
            return
        ts = self._now_iso()
        with self._lock:
            st = self._workflow_stats.get(key)
            if st is None:
                st = WorkflowStat()
                self._workflow_stats[key] = st
            st.calls += 1
            if cache_hit:
                st.cache_hits += 1
            st.cost_usd += Decimal(str(cost_usd))
            st.saved_usd += Decimal(str(saved_usd))
            st.total_latency_ms += max(0, int(latency_ms))
            st.last_used_at = ts

    def recommend_workflows(
        self,
        *,
        dept_id: str,
        dept_summary: dict[str, Any] | None,
        node_name: str = "gateway",
    ) -> dict[str, Any]:
        """Return honest, telemetry-backed workflow standardization candidates for one department."""
        templates = CURATED_WORKFLOWS.get(dept_id, [])
        d_served = int((dept_summary or {}).get("requests_served") or 0)
        d_hits = int((dept_summary or {}).get("cache_hits") or 0)
        d_cost = float((dept_summary or {}).get("mock_cost_usd") or 0.0)
        d_saved = float((dept_summary or {}).get("mock_saved_usd") or 0.0)
        d_hit_rate = float((dept_summary or {}).get("cache_hit_rate") or 0.0)

        cards: list[dict[str, Any]] = []
        with self._lock:
            for tpl in templates:
                wf_id = tpl["workflow_id"]
                st = self._workflow_stats.get((dept_id, wf_id))
                calls = st.calls if st else 0
                hits = st.cache_hits if st else 0
                avg_ms = round(st.total_latency_ms / calls, 1) if (st and calls > 0) else None
                obs_cost = round(float(st.cost_usd), 9) if st else 0.0
                obs_saved = round(float(st.saved_usd), 9) if st else 0.0
                cards.append(
                    {
                        "workflow_id": wf_id,
                        "dept_id": dept_id,
                        "title": tpl["title"],
                        "category": tpl["category"],
                        "recommended_model": tpl["recommended_model"],
                        "readonly_context_preview": tpl.get("readonly_context_preview"),
                        "standardization_reason": tpl["standardization_reason"],
                        "prompt_template": tpl["prompt_template"],
                        "evidence_status": "measured" if calls > 0 else "curated_no_samples_yet",
                        "evidence_label": (
                            f"ID 태그 요청 {calls}건 · 캐시 적중 {hits}건 · 모의 절감 추정 ${obs_saved:.6f}"
                            if calls > 0
                            else "검증된 기본 템플릿 · ID 태그 요청 수집 전"
                        ),
                        "observed": {
                            "calls": calls,
                            "cache_hits": hits,
                            "avg_latency_ms": avg_ms,
                            "cost_usd": obs_cost,
                            "gross_saved_usd": obs_saved,
                            "last_used_at": st.last_used_at if st else None,
                        },
                        "guardrail_note": "입력창 적용 후 전송 시 기존 5단계 검문소(인증·PII·캐시·예산·폴백)를 동일하게 통과합니다.",
                    }
                )

        # Sort active tagged workflows first by observed call volume (usage-ordered, not quality-ranked)
        cards.sort(key=lambda c: (0 if c["observed"]["calls"] > 0 else 1, -c["observed"]["calls"]))
        return {
            "as_of": self._now_iso(),
            "node": node_name,
            "dept_id": dept_id,
            "workflow_telemetry_persistence": "node_local_in_memory",
            "department_telemetry": {
                "persistence": "shared_store_ledger",
                "requests_served": d_served,
                "cache_hits": d_hits,
                "cache_hit_rate": d_hit_rate,
                "observed_cost_usd": d_cost,
                "observed_gross_saved_usd": d_saved,
                "estimation_note": "부서 합계는 공유 원장(audit_logs) 실측이며, 워크플로우별 태그 건수는 현재 노드 로컬 메모리 집계(모의 단가 기준, 인프라 고정비 차감 전)입니다.",
            },
            "workflows": cards,
        }
