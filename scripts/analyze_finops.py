#!/usr/bin/env python3
"""
ModelPort Lite — FinOps Cost Efficiency & SLO Analysis Script (Math/Econ Data Layer)

Reads actual k6 JSON summary exports (baseline vs improved) and generates:
1. Markdown comparison table (RPS, p95 latency, error rate, cache hit rate, mock cost)
2. Sensitivity analysis table: Cache Hit Rate (0% / 20% / 35% / 50%) x Monthly Mock AI Cost & Net Savings
3. Break-even analysis comparing Solid Cloud 4-VM equivalent cloud fixed cost vs LLM token savings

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
    infra_fixed_monthly_usd_4vm: float = 128.0  # NCP/AWS equivalent 3x Small + 1x Medium + 80GB SSD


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
        total_cost = api_cost + assumptions.infra_fixed_monthly_usd_4vm
        gross_savings = baseline_api_cost - api_cost
        net_savings = baseline_api_cost - total_cost
        cost_per_user = total_cost / 5000.0
        rows.append(
            {
                "cache_hit_pct": hr * 100.0,
                "baseline_api_usd": round(baseline_api_cost, 2),
                "optimized_api_usd": round(api_cost, 2),
                "infra_fixed_usd": round(assumptions.infra_fixed_monthly_usd_4vm, 2),
                "total_monthly_usd": round(total_cost, 2),
                "gross_api_savings_usd": round(gross_savings, 2),
                "net_savings_after_infra_usd": round(net_savings, 2),
                "savings_pct": round((net_savings / baseline_api_cost) * 100.0, 1),
                "cost_per_employee_usd": round(cost_per_user, 3),
            }
        )
    return rows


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
        lines.append("## 1. k6 부하 테스트 실측 비교 (Baseline vs Improved)\n")
        lines.append("| 지표 | Baseline (단일·캐시 OFF) | Improved (이중화·Redis ON) | 변화 |")
        lines.append("|---|---:|---:|---:|")
        lines.append(f"| 처리량 (RPS) | {baseline['rps']:.1f} | {improved['rps']:.1f} | +{rps_gain:.1f}% |")
        lines.append(f"| 응답지연 p95 (ms) | {baseline['p95_ms']:.1f} | {improved['p95_ms']:.1f} | -{p95_drop:.1f}% |")
        lines.append(f"| 오류율 (%) | {baseline['error_rate_pct']:.2f}% | {improved['error_rate_pct']:.2f}% | - |")
        lines.append(f"| 캐시 적중률 (%) | {baseline['cache_hit_pct']:.1f}% | {improved['cache_hit_pct']:.1f}% | - |\n")

    lines.append("## 2. 캐시 적중률별 월 AI 비용 및 손익분기 민감도 (5,000명 · 월 110만 건 가정)\n")
    lines.append(
        f"- 가정 단가: Frontier `${assumptions.frontier_usd_per_1m_tokens:.2f}/1M`, "
        f"sLLM `${assumptions.sllm_usd_per_1m_tokens:.2f}/1M`, 평균 `{assumptions.avg_tokens_per_request}` tokens/req, "
        f"4-VM 동급 클라우드 고정비 `${assumptions.infra_fixed_monthly_usd_4vm:.0f}/월` (sLLM 오프로딩 15% 가정)\n"
    )
    lines.append(
        "| 캐시 적중률 | 기준 API 비용 | 최적화 API 비용 | 4-VM 인프라 고정비 | 총 월 비용 | 인프라 차감 순절감 | 순절감률 | 임직원 1인당 월 비용 |"
    )
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in sensitivity_rows:
        lines.append(
            f"| {r['cache_hit_pct']:.0f}% | ${r['baseline_api_usd']:,.2f} | ${r['optimized_api_usd']:,.2f} "
            f"| ${r['infra_fixed_usd']:,.2f} | ${r['total_monthly_usd']:,.2f} "
            f"| ${r['net_savings_after_infra_usd']:,.2f} | {r['savings_pct']:.1f}% | ${r['cost_per_employee_usd']:.3f} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze ModelPort Lite FinOps & k6 metrics")
    parser.add_argument("--baseline", type=Path, help="Path to baseline k6 summary JSON")
    parser.add_argument("--improved", type=Path, help="Path to improved k6 summary JSON")
    parser.add_argument("--out", type=Path, default=Path("docs/finops_analysis.md"))
    args = parser.parse_args()

    assumptions = PricingAssumptions()
    baseline = load_k6_summary(args.baseline) if args.baseline and args.baseline.exists() else None
    improved = load_k6_summary(args.improved) if args.improved and args.improved.exists() else None
    rows = compute_finops_sensitivity(assumptions)
    report = render_markdown_report(assumptions, rows, baseline, improved)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
