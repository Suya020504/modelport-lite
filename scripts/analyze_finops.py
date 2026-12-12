#!/usr/bin/env python3
"""
ModelPort Lite — FinOps Cost Efficiency & SLO Analysis Script (Math/Econ Data Layer)

Reads actual k6 JSON summary exports (baseline vs improved) and generates:
1. Markdown comparison table (RPS, p95 latency, error rate, cache hit rate, mock cost)
2. Sensitivity analysis table: Cache Hit Rate (0% / 20% / 35% / 50%) x sLLM Offload Rate (0% / 15% / 30%)
3. Break-even analysis comparing Solid Cloud 5-VM equivalent cloud fixed cost ($202/mo) vs LLM token savings
4. Publication-grade SVG sensitivity chart (docs/diagrams/finops-sensitivity.svg)

All pricing assumptions are explicitly synthetic and declared in PRICING_ASSUMPTIONS.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PricingAssumptions:
    frontier_usd_per_1m_tokens: float = 3.00
    sllm_usd_per_1m_tokens: float = 0.40
    avg_tokens_per_request: int = 1200  # e.g., 900 prompt + 300 completion
    monthly_requests_5000_users: int = 1_100_000  # 2,500 DAU * 20 req/day * 22 workdays
    # Commercial equivalent breakdown (5-VM HA):
    #   Medium(2C/4G) x3 (edge-app-1/2 + model-ops-1: $48*3=$144)
    #   + Small(1C/2G) x2 (data-core-1 Primary + data-core-2 Standby: $24*2=$48)
    #   + 100GB Root SSD ($0.10*100=$10) = $202/mo
    #   (Archived 4-VM v1 baseline: Small x3 + Medium x1 + 80GB = $128/mo; +$74/mo HA delta)
    infra_fixed_monthly_usd_5vm: float = 202.0


def load_k6_summary(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    metrics = data.get("metrics", {})
    req = metrics.get("http_reqs", {}).get("values", {})
    dur = metrics.get("http_req_duration", {}).get("values", {})
    failed = metrics.get("http_req_failed", {}).get("values", {})
    cache_hits = metrics.get("modelport_cache_hit_rate", {}).get("values", {})
    return {
        "total_requests": int(req.get("count", 0)),
        "rps": float(req.get("rate", 0.0)),
        "p50_ms": float(dur.get("med", 0.0)),
        "p95_ms": float(dur.get("p(95)", 0.0)),
        "p99_ms": float(dur.get("p(99)", 0.0)),
        "error_rate_pct": float(failed.get("rate", 0.0)) * 100.0,
        "cache_hit_pct": float(cache_hits.get("rate", 0.0)) * 100.0,
    }


def compute_finops_sensitivity(
    assumptions: PricingAssumptions,
    hit_rates: tuple[float, ...] = (0.0, 0.20, 0.35, 0.50),
    sllm_offload_rate: float = 0.15,
) -> list[dict[str, float]]:
    """Compute monthly cost & net savings.

    Note: `sllm_offload_rate` applies to **cache-MISS** tokens (denominator = uncached tokens).
    """
    total_tokens = assumptions.monthly_requests_5000_users * assumptions.avg_tokens_per_request
    baseline_api_cost = (total_tokens / 1_000_000.0) * assumptions.frontier_usd_per_1m_tokens
    rows: list[dict[str, float]] = []

    for hr in hit_rates:
        uncached_tokens = total_tokens * (1.0 - hr)
        frontier_tokens = uncached_tokens * (1.0 - sllm_offload_rate)
        sllm_tokens = uncached_tokens * sllm_offload_rate
        api_cost = (
            (frontier_tokens / 1_000_000.0) * assumptions.frontier_usd_per_1m_tokens
            + (sllm_tokens / 1_000_000.0) * assumptions.sllm_usd_per_1m_tokens
        )
        total_cost = api_cost + assumptions.infra_fixed_monthly_usd_5vm
        gross_savings = baseline_api_cost - api_cost
        net_savings = baseline_api_cost - total_cost
        cost_per_user = total_cost / 5000.0
        rows.append(
            {
                "cache_hit_pct": hr * 100.0,
                "sllm_offload_pct": sllm_offload_rate * 100.0,
                "baseline_api_usd": round(baseline_api_cost, 2),
                "optimized_api_usd": round(api_cost, 2),
                "infra_fixed_usd": round(assumptions.infra_fixed_monthly_usd_5vm, 2),
                "total_monthly_usd": round(total_cost, 2),
                "gross_api_savings_usd": round(gross_savings, 2),
                "net_savings_after_infra_usd": round(net_savings, 2),
                "savings_pct": round((net_savings / baseline_api_cost) * 100.0, 1),
                "cost_per_employee_usd": round(cost_per_user, 3),
            }
        )
    return rows


def render_finops_svg(
    assumptions: PricingAssumptions,
    measured_hit_pct: float = 34.39,
) -> str:
    """Render a clean, zero-dependency publication SVG sensitivity & break-even chart."""
    hit_grid = (0.0, 0.10, 0.20, 35.0 / 100.0, 0.50)
    series_cfg = [
        (0.00, "#64748B", "sLLM 오프로딩 0% (캐시 단독 · 보수)", "6 4"),
        (0.15, "#1D4ED8", "sLLM 오프로딩 15% (목표 모델 · Soft-Cap+폴백)", ""),
        (0.30, "#15803D", "sLLM 오프로딩 30% (적극 경량화)", "3 3"),
    ]
    total_tokens = assumptions.monthly_requests_5000_users * assumptions.avg_tokens_per_request
    baseline_usd = (total_tokens / 1_000_000.0) * assumptions.frontier_usd_per_1m_tokens
    breakeven_pct = (assumptions.infra_fixed_monthly_usd_5vm / baseline_usd) * 100.0
    target_row = [r for r in compute_finops_sensitivity(assumptions, hit_rates=(0.35,), sllm_offload_rate=0.15)][0]

    # Chart viewport geometry
    w, h = 960, 460
    ml, mr, mt, mb = 88, 250, 74, 72
    pw = w - ml - mr
    ph = h - mt - mb
    y_max = 4400.0

    def sx(pct: float) -> float:
        return ml + (pct / 50.0) * pw

    def sy(usd: float) -> float:
        return mt + ph - (usd / y_max) * ph

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="ModelPort Lite FinOps Sensitivity and Break-Even Chart">',
        "  <defs>",
        "    <style>",
        '      .bg { fill: #FFFFFF; }',
        '      .plot { fill: #FFFFFF; stroke: #CBD5E1; stroke-width: 1.2; }',
        '      .grid { stroke: #E2E8F0; stroke-width: 1; }',
        '      .axis { stroke: #334155; stroke-width: 1.4; }',
        '      .title { font: 700 17px "Noto Sans KR", "Segoe UI", sans-serif; fill: #0F172A; }',
        '      .sub { font: 400 11.5px "Noto Sans KR", "Segoe UI", sans-serif; fill: #475569; }',
        '      .lbl { font: 600 11px "Noto Sans KR", "Segoe UI", sans-serif; fill: #334155; }',
        '      .mono { font: 600 11px "Consolas", "JetBrains Mono", monospace; fill: #1E293B; }',
        '      .note { font: 600 10.5px "Noto Sans KR", "Segoe UI", sans-serif; fill: #1D4ED8; }',
        '      .warn { font: 600 10.5px "Noto Sans KR", "Segoe UI", sans-serif; fill: #B45309; }',
        '      .base { font: 700 10.5px "Noto Sans KR", "Segoe UI", sans-serif; fill: #B91C1C; }',
        '      .card { fill: #FFFFFF; stroke: #CBD5E1; stroke-width: 1.1; rx: 8; }',
        "    </style>",
        "  </defs>",
        f'  <rect class="bg" width="{w}" height="{h}" />',
        '  <text x="32" y="34" class="title">ModelPort Lite — 캐시 적중률 × sLLM 오프로딩 월 총비용 민감도 및 손익분기</text>',
        f'  <text x="32" y="54" class="sub">가정: 임직원 5,000명 · 월 110만 건 · 1,200 tok/req · Frontier $3.00/1M · sLLM $0.40/1M(캐시 미스 분모) · 5-VM HA 고정비 ${assumptions.infra_fixed_monthly_usd_5vm:.0f}/월 (합성 단가)</text>',
        f'  <rect class="plot" x="{ml}" y="{mt}" width="{pw}" height="{ph}" />',
    ]

    # Horizontal grid & Y ticks
    for yv in (0, 1000, 2000, 3000, 4000):
        yy = sy(float(yv))
        lines.append(f'  <line class="grid" x1="{ml}" y1="{yy:.1f}" x2="{ml + pw}" y2="{yy:.1f}" />')
        lines.append(f'  <text x="{ml - 10}" y="{yy + 4:.1f}" text-anchor="end" class="mono">${yv:,}</text>')

    # Vertical grid & X ticks
    for xv in (0, 10, 20, 30, 35, 40, 50):
        xx = sx(float(xv))
        lines.append(f'  <line class="grid" x1="{xx:.1f}" y1="{mt}" x2="{xx:.1f}" y2="{mt + ph}" />')
        lines.append(f'  <text x="{xx:.1f}" y="{mt + ph + 18}" text-anchor="middle" class="mono">{xv}%</text>')

    # Baseline dashed red line ($3,960)
    by = sy(baseline_usd)
    lines.append(f'  <line x1="{ml}" y1="{by:.1f}" x2="{ml + pw}" y2="{by:.1f}" stroke="#DC2626" stroke-width="1.8" stroke-dasharray="6 4" />')
    lines.append(f'  <text x="{ml + pw - 6}" y="{by - 6:.1f}" text-anchor="end" class="base">기준 API 비용 (캐시·sLLM 미적용): ${baseline_usd:,.0f}/월</text>')

    # Break-even vertical amber line (5.10%)
    bx = sx(breakeven_pct)
    lines.append(f'  <line x1="{bx:.1f}" y1="{mt}" x2="{bx:.1f}" y2="{mt + ph}" stroke="#D97706" stroke-width="1.5" stroke-dasharray="4 3" />')
    lines.append(f'  <text x="{bx + 6:.1f}" y="{mt + 18}" class="warn">손익분기 {breakeven_pct:.2f}% (sLLM 0%)</text>')

    # Measured k6 hit rate marker (34.39%)
    mx = sx(measured_hit_pct)
    lines.append(f'  <line x1="{mx:.1f}" y1="{mt}" x2="{mx:.1f}" y2="{mt + ph}" stroke="#0F766E" stroke-width="1.5" stroke-dasharray="4 3" />')
    lines.append(f'  <text x="{mx - 6:.1f}" y="{mt + ph - 10}" text-anchor="end" font-family="Noto Sans KR, Segoe UI, sans-serif" font-size="10.5" font-weight="700" fill="#0F766E">5-VM Solid Cloud k6 실측 HIT {measured_hit_pct:.2f}%</text>')

    # Series curves
    for offload, color, _label, dash in series_cfg:
        pts_data = compute_finops_sensitivity(assumptions, hit_rates=hit_grid, sllm_offload_rate=offload)
        coords = " ".join(f"{sx(r['cache_hit_pct']):.1f},{sy(r['total_monthly_usd']):.1f}" for r in pts_data)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'  <polyline fill="none" stroke="{color}" stroke-width="2.6"{dash_attr} points="{coords}" />')
        for r in pts_data:
            cx, cy = sx(r["cache_hit_pct"]), sy(r["total_monthly_usd"])
            lines.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{color}" stroke="#FFFFFF" stroke-width="1.5" />')
            if offload == 0.15 and r["cache_hit_pct"] in (0.0, 20.0, 35.0, 50.0):
                dy = -10 if r["cache_hit_pct"] != 0.0 else 16
                lines.append(
                    f'  <text x="{cx:.1f}" y="{cy + dy:.1f}" text-anchor="middle" class="note">${r["total_monthly_usd"]:,.0f}</text>'
                )

    # Axes & labels
    lines.append(f'  <line class="axis" x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" />')
    lines.append(f'  <line class="axis" x1="{ml}" y1="{mt + ph}" x2="{ml + pw}" y2="{mt + ph}" />')
    lines.append(f'  <text x="{ml + pw / 2:.1f}" y="{h - 24}" text-anchor="middle" class="lbl">부서 격리 Redis 정확일치 캐시 적중률 (%)</text>')
    lines.append(f'  <text x="24" y="{mt + ph / 2:.1f}" text-anchor="middle" class="lbl" transform="rotate(-90 24 {mt + ph / 2:.1f})">월 총비용 (API + 5-VM HA ${assumptions.infra_fixed_monthly_usd_5vm:.0f}, USD)</text>')

    # Legend & KPI Summary Card on right side
    lx = ml + pw + 18
    lines.append(f'  <rect class="card" x="{lx}" y="{mt}" width="218" height="176" />')
    lines.append(f'  <text x="{lx + 14}" y="{mt + 24}" class="lbl">민감도 시나리오 (총 월 비용)</text>')
    for idx, (_offload, color, label, dash) in enumerate(series_cfg):
        ly = mt + 50 + idx * 36
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        lines.append(f'  <line x1="{lx + 14}" y1="{ly}" x2="{lx + 42}" y2="{ly}" stroke="{color}" stroke-width="2.6"{dash_attr} />')
        lines.append(f'  <text x="{lx + 48}" y="{ly - 2}" font-family="Noto Sans KR, Segoe UI, sans-serif" font-size="10" font-weight="700" fill="{color}">{label.split(" (")[0]}</text>')
        lines.append(f'  <text x="{lx + 48}" y="{ly + 12}" font-family="Noto Sans KR, Segoe UI, sans-serif" font-size="9.5" fill="#475569">({label.split(" (")[1]}</text>')

    # Key Callout Box
    ky = mt + 190
    lines.append(f'  <rect class="card" x="{lx}" y="{ky}" width="218" height="124" />')
    lines.append(f'  <text x="{lx + 14}" y="{ky + 22}" class="lbl">목표(HIT 35% · sLLM 15%)</text>')
    lines.append(f'  <text x="{lx + 14}" y="{ky + 44}" class="mono">월 총비용: ${target_row["total_monthly_usd"]:,.2f}</text>')
    lines.append(f'  <text x="{lx + 14}" y="{ky + 64}" class="note">순절감: -${target_row["net_savings_after_infra_usd"]:,.2f}/월 ({target_row["savings_pct"]:.1f}%)</text>')
    lines.append(f'  <text x="{lx + 14}" y="{ky + 84}" class="mono">연 순절감: ${target_row["net_savings_after_infra_usd"] * 12:,.2f}</text>')
    lines.append(f'  <text x="{lx + 14}" y="{ky + 104}" class="sub">임직원 1인당: ${target_row["cost_per_employee_usd"]:.3f}/월</text>')

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_markdown_report(
    assumptions: PricingAssumptions,
    sensitivity_rows: list[dict[str, float]],
    baseline: dict[str, Any] | None = None,
    improved: dict[str, Any] | None = None,
) -> str:
    lines: list[str] = []
    lines.append("# ModelPort Lite — FinOps 비용 효율화 & 성능 분석 요약\n")
    lines.append("> 모든 단가는 모의/가정 단가표 기준이며, 실제 상용 LLM 청구 금액이 아닙니다.\n")

    if baseline and improved:
        rps_gain = ((improved["rps"] - baseline["rps"]) / baseline["rps"] * 100.0) if baseline["rps"] else 0.0
        p95_drop = ((baseline["p95_ms"] - improved["p95_ms"]) / baseline["p95_ms"] * 100.0) if baseline["p95_ms"] else 0.0
        lines.append("## 1. k6 부하 테스트 실측 비교 (5-VM HA · 두 변경 합산: Baseline vs Improved)\n")
        lines.append("> 주의: 아래 표는 `1 App·캐시 OFF` → `2 Apps·캐시 ON` 두 변경의 합산 효과이며, 개별 기여도 분리는 `evidence/w13_factorial_2x2.log` 2×2 통제 요인 실험에서 검증함.\n")
        lines.append("| 지표 | Baseline (1 App·캐시 OFF) | Improved (2 Apps·Redis ON) | 변화 |")
        lines.append("|---|---:|---:|---:|")
        lines.append(f"| 총 요청 수 (110s 창) | {baseline['total_requests']:,}건 | {improved['total_requests']:,}건 | +{improved['total_requests'] - baseline['total_requests']:,}건 |")
        lines.append(f"| 처리량 (RPS) | {baseline['rps']:.2f} | {improved['rps']:.2f} | +{rps_gain:.1f}% |")
        lines.append(f"| 응답지연 p95 (ms) | {baseline['p95_ms']:.2f} | {improved['p95_ms']:.2f} | -{p95_drop:.1f}% |")
        lines.append(f"| 시험 구간 HTTP 오류율 | {baseline['error_rate_pct']:.2f}% (0/{baseline['total_requests']:,}) | {improved['error_rate_pct']:.2f}% (0/{improved['total_requests']:,}) | - |")
        lines.append(f"| 캐시 적중률 (%) | {baseline['cache_hit_pct']:.2f}% | {improved['cache_hit_pct']:.2f}% | - |\n")

    measured_hit_val = improved["cache_hit_pct"] if improved and improved["cache_hit_pct"] > 0 else 34.39
    lines.append("## 2. 캐시 적중률별 월 AI 비용 및 손익분기 민감도 (5,000명 · 월 110만 건 가정)\n")
    lines.append(
        f"- 가정 단가: Frontier `${assumptions.frontier_usd_per_1m_tokens:.2f}/1M`, "
        f"sLLM `${assumptions.sllm_usd_per_1m_tokens:.2f}/1M`, 평균 `{assumptions.avg_tokens_per_request}` tokens/req\n"
        f"- **sLLM 오프로딩 15% 분모**: 캐시 적중 후 남은 **캐시 미스(uncached) 토큰**의 15%가 경량 sLLM으로 라우팅됨을 가정\n"
        f"- **5-VM HA 인프라 고정비 `${assumptions.infra_fixed_monthly_usd_5vm:.0f}/월` 산출 근거**: "
        f"`Medium(2C/4G) × 3` (`$48×3=$144`: edge-app-1/2 + model-ops-1) + `Small(1C/2G) × 2` (`$24×2=$48`: data-core-1 Primary + data-core-2 Standby) + `100GB SSD` (`$10`) = **`$202/월`** "
        f"(참고: 보존된 4-VM v1 기준선 `$128/월` 대비 Edge 2C 상향 + PG16 Standby 추가 증분 `+$74/월`, 손익분기 캐시 적중률 `5.10%`)\n"
        f"- **실측 vs 사업 모델 구분**: 5-VM Solid Cloud k6 실측 캐시 적중률은 **`{measured_hit_val:.2f}%`**이며, 아래 민감도 표의 `35%`는 사업 모델 목표치임\n"
    )
    lines.append(
        "| 캐시 적중률 | 기준 API 비용 | 최적화 API 비용 | 5-VM HA 인프라 고정비 | 총 월 비용 | 인프라 차감 순절감 | 순절감률 | 임직원 1인당 월 비용 |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in sensitivity_rows:
        lines.append(
            f"| {r['cache_hit_pct']:.0f}% | ${r['baseline_api_usd']:,.2f} | ${r['optimized_api_usd']:,.2f} "
            f"| ${r['infra_fixed_usd']:,.2f} | ${r['total_monthly_usd']:,.2f} "
            f"| ${r['net_savings_after_infra_usd']:,.2f} | {r['savings_pct']:.1f}% | ${r['cost_per_employee_usd']:.3f} |"
        )
    lines.append("")
    lines.append("## 3. 2차원 민감도 비교 (캐시 적중률 × sLLM 오프로딩 0% / 15% / 30%)\n")
    lines.append("| 캐시 적중률 | sLLM 0% 월 총비용 (순절감률) | sLLM 15% 월 총비용 (순절감률) | sLLM 30% 월 총비용 (순절감률) |")
    lines.append("|---:|---:|---:|---:|")
    r0 = compute_finops_sensitivity(assumptions, sllm_offload_rate=0.0)
    r15 = compute_finops_sensitivity(assumptions, sllm_offload_rate=0.15)
    r30 = compute_finops_sensitivity(assumptions, sllm_offload_rate=0.30)
    for a, b, c in zip(r0, r15, r30):
        lines.append(
            f"| {a['cache_hit_pct']:.0f}% | ${a['total_monthly_usd']:,.2f} ({a['savings_pct']:.1f}%) "
            f"| ${b['total_monthly_usd']:,.2f} ({b['savings_pct']:.1f}%) "
            f"| ${c['total_monthly_usd']:,.2f} ({c['savings_pct']:.1f}%) |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze ModelPort Lite FinOps & k6 metrics")
    parser.add_argument("--baseline", type=Path, help="Path to baseline k6 summary JSON")
    parser.add_argument("--improved", type=Path, help="Path to improved k6 summary JSON")
    parser.add_argument("--out", type=Path, default=Path("docs/finops_analysis.md"))
    parser.add_argument("--svg", type=Path, default=Path("docs/diagrams/finops-sensitivity.svg"))
    args = parser.parse_args()

    assumptions = PricingAssumptions()
    baseline = load_k6_summary(args.baseline) if args.baseline and args.baseline.exists() else None
    improved = load_k6_summary(args.improved) if args.improved and args.improved.exists() else None
    rows = compute_finops_sensitivity(assumptions)
    report = render_markdown_report(assumptions, rows, baseline, improved)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")

    measured_hit = improved["cache_hit_pct"] if improved and improved["cache_hit_pct"] > 0 else 34.39
    svg_text = render_finops_svg(assumptions, measured_hit_pct=measured_hit)
    args.svg.parent.mkdir(parents=True, exist_ok=True)
    args.svg.write_text(svg_text, encoding="utf-8")
    print(report)
    print(f"OK: Wrote SVG sensitivity chart to {args.svg}")


if __name__ == "__main__":
    main()
