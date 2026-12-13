"""Prometheus metrics (W13 PromQL-compatible names + ModelPort FinOps metrics).

A dedicated CollectorRegistry per app instance keeps unit tests isolated.
Run uvicorn with a single worker per node (1 vCPU VMs) so counters are
consistent between scrapes.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, disable_created_metrics, generate_latest
from prometheus_client import CONTENT_TYPE_LATEST  # noqa: F401  (re-export)

# Drop the noisy *_created series (keeps the AX portal queries simple).
disable_created_metrics()

LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.5, 5.0, 10.0)


class Metrics:
    def __init__(self, node: str):
        r = self.registry = CollectorRegistry(auto_describe=True)
        # --- W13 standard HTTP golden signals -----------------------------
        self.http_requests = Counter(
            "http_requests_total", "HTTP requests", ["method", "path", "status"], registry=r
        )
        self.http_duration = Histogram(
            "http_request_duration_seconds",
            "HTTP request latency (seconds)",
            ["method", "path", "status"],
            buckets=LATENCY_BUCKETS,
            registry=r,
        )
        # --- ModelPort pipeline -------------------------------------------
        self.auth_failures = Counter(
            "modelport_auth_failures_total", "Rejected department credentials (HTTP 401)", registry=r
        )
        self.pii_blocked = Counter(
            "modelport_pii_blocked_total", "Prompts blocked by PII guardrail (422)", ["dept", "type"], registry=r
        )
        self.output_pii_redacted = Counter(
            "modelport_output_pii_redacted_total",
            "Upstream completions redacted by output PII guardrail",
            ["dept", "type"],
            registry=r,
        )
        self.cache_hits = Counter("modelport_cache_hits_total", "Prompt cache hits", ["dept"], registry=r)
        self.cache_misses = Counter("modelport_cache_misses_total", "Prompt cache misses", ["dept"], registry=r)
        self.cache_bypass = Counter(
            "modelport_cache_bypass_total", "Requests served while Redis was unavailable", ["dept"], registry=r
        )
        self.redis_errors = Counter("modelport_redis_errors_total", "Redis connection/timeout errors", registry=r)
        self.db_errors = Counter(
            "modelport_db_errors_total", "PostgreSQL errors (fail-closed 503)", ["stage"], registry=r
        )
        self.budget_blocked = Counter(
            "modelport_budget_blocked_total", "Requests rejected by budget reservation (429)", ["dept"], registry=r
        )
        self.policy_downgrades = Counter(
            "modelport_policy_downgrades_total",
            "Soft-cap budget policy downgrades (frontier -> sllm)",
            ["dept", "reason"],
            registry=r,
        )
        self.budget_overrun_usd = Counter(
            "modelport_budget_overrun_usd_total",
            "Upstream billed delta exceeding conservative reservation estimate (USD)",
            ["dept"],
            registry=r,
        )
        self.reservations_reaped = Counter(
            "modelport_reservations_reaped_total",
            "Expired orphaned reservations reclaimed by TTL sweeper",
            ["dept"],
            registry=r,
        )
        self.idempotent_replays = Counter(
            "modelport_idempotent_replays_total",
            "Duplicate requests replayed via Idempotency-Key without re-billing",
            ["dept"],
            registry=r,
        )
        self.fallback = Counter(
            "modelport_fallback_total", "Automatic mock-frontier -> mock-sllm fallbacks", ["dept"], registry=r
        )
        self.upstream_failures = Counter(
            "modelport_upstream_failures_total", "Requests failing on every upstream (502)", ["dept"], registry=r
        )
        self.upstream_requests = Counter(
            "modelport_upstream_requests_total", "Upstream model calls", ["model", "outcome"], registry=r
        )
        self.upstream_duration = Histogram(
            "modelport_upstream_duration_seconds",
            "Upstream model call latency (seconds)",
            ["model"],
            buckets=LATENCY_BUCKETS,
            registry=r,
        )
        self.mock_cost = Counter(
            "modelport_mock_cost_usd_total", "Synthetic model cost charged (USD)", ["dept", "model"], registry=r
        )
        self.mock_saved = Counter(
            "modelport_mock_saved_usd_total", "Synthetic cost avoided by cache hits (USD)", ["dept"], registry=r
        )
        self.token_charge = Counter(
            "modelport_token_estimate_usd_total", "Token cost estimate before internal reservation cap",
            ["dept", "provider", "source"], registry=r
        )
        self.tokens = Counter("modelport_tokens_total", "Model input and output tokens, including estimates; excludes local answer reuse", ["dept", "model", "kind"], registry=r)
        self.requests = Counter(
            "modelport_requests_total", "Pipeline outcomes", ["dept", "model", "outcome"], registry=r
        )
        self.settlement_failures = Counter(
            "modelport_settlement_failures_total",
            "Settlements that could not be written (reservation held until TTL sweeper reclaims)",
            registry=r,
        )
        self.budget_ratio = Gauge(
            "modelport_dept_budget_ratio", "(spent + reserved) / monthly budget", ["dept"], registry=r
        )
        self.budget_spent = Gauge("modelport_dept_spent_usd", "Spent synthetic USD", ["dept"], registry=r)
        self.budget_limit = Gauge("modelport_dept_budget_usd", "Monthly synthetic budget USD", ["dept"], registry=r)
        self.build_info = Gauge("modelport_build_info", "Build info", ["node", "version"], registry=r)
        from . import __version__

        self.build_info.labels(node=node, version=__version__).set(1)

    def observe_upstream(self, model: str, outcome: str, seconds: float) -> None:
        self.upstream_requests.labels(model=model, outcome=outcome).inc()
        self.upstream_duration.labels(model=model).observe(seconds)

    def set_budget(self, budget) -> None:
        self.budget_ratio.labels(dept=budget.dept_id).set(budget.ratio)
        self.budget_spent.labels(dept=budget.dept_id).set(float(budget.spent_usd))
        self.budget_limit.labels(dept=budget.dept_id).set(float(budget.monthly_budget_usd))

    def render(self) -> bytes:
        return generate_latest(self.registry)
