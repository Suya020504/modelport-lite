"""Suya AI Desk AI Gateway — FastAPI application factory.

Run (production):  uvicorn --factory gateway.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import logging
import math
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.routing import Match

from . import __version__
from .agent import SREAgentController, SREAgentDeps
from .cache import CacheUnavailable, RedisCache, cache_key
from .config import SUPPORTED_MODELS, Settings
from .demo_seed import hash_key, key_prefix
from .metrics import CONTENT_TYPE_LATEST, Metrics
from .pii import detect_pii, redact_pii
from .ops_hub import WORKFLOW_ID_RE, OpsIntelligenceHub
from .store import (
    AuditRecord,
    BudgetExceeded,
    StoreUnavailable,
    UnknownDepartment,
    build_store,
    money,
)
from .upstream import UpstreamClient, UpstreamFailed
from .usage_sync import UsageSync

log = logging.getLogger("modelport.gateway")

_CORR_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_IDEM_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_DEPT_RE = re.compile(r"^[a-z]{2,8}$")
_CONSOLE_PATH = Path(__file__).parent / "static" / "console.html"


def estimate_prompt_tokens(prompt: str) -> int:
    """Conservative estimate (>= mock tokenizer's ceil(chars/4)) used for the reservation."""
    return max(1, math.ceil(len(prompt.encode("utf-8")) / 3))


def _extract_api_key(request: Request) -> str:
    """Accept both `X-API-Key` and OpenAI SDK standard `Authorization: Bearer <key>`."""
    key = request.headers.get("x-api-key", "").strip()
    if key:
        return key
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _extract_prompt(payload: object) -> tuple[str | None, str | None]:
    """Accept BOTH simplified `{prompt}` and OpenAI-compatible `{messages: [{role, content}]}`."""
    if not isinstance(payload, dict):
        return None, None
    model = payload.get("model", "frontier")
    if model not in SUPPORTED_MODELS:
        return None, None
    prompt = payload.get("prompt")
    if isinstance(prompt, str) and prompt.strip():
        return model, prompt
    messages = payload.get("messages")
    if isinstance(messages, list) and messages:
        parts: list[str] = []
        for msg in messages:
            if not isinstance(msg, dict):
                return None, None
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                role = str(msg.get("role", "user"))
                parts.append(f"{role}: {content}" if len(messages) > 1 else content)
        joined = "\n".join(parts).strip()
        if joined:
            return model, joined
    return None, None


def _error(status: int, err_type: str, message: str, request_id: str, **extra) -> JSONResponse:
    body = {"error": {"type": err_type, "message": message, **extra}, "request_id": request_id}
    headers = {"WWW-Authenticate": "ApiKey"} if status == 401 else None
    return JSONResponse(body, status_code=status, headers=headers)


def _csp_for(html: str) -> str:
    """Hash-based CSP for the single-file console (no 'unsafe-inline')."""

    def hashes(tag: str) -> str:
        blocks = re.findall(rf"<{tag}>(.*?)</{tag}>", html, flags=re.S)
        return " ".join(
            "'sha256-" + base64.b64encode(hashlib.sha256(b.encode("utf-8")).digest()).decode() + "'"
            for b in blocks
        )

    return (
        "default-src 'none'; "
        f"script-src {hashes('script') or chr(39) + 'none' + chr(39)}; "
        f"style-src {hashes('style') or chr(39) + 'none' + chr(39)}; "
        "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


def create_app(
    settings: Settings | None = None,
    store=None,
    cache=None,
    upstream_transport=None,
    ops_hub: OpsIntelligenceHub | None = None,
    sync_transport=None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # per-call upstream URLs are noise

    metrics = Metrics(settings.node_name)
    store = store or build_store(settings)
    if cache is None and settings.cache_enabled:
        cache = RedisCache.from_settings(settings)
    upstream = UpstreamClient(
        frontier_url=settings.mock_frontier_url,
        sllm_url=settings.mock_sllm_url,
        frontier_timeout_s=settings.frontier_timeout_s,
        sllm_timeout_s=settings.sllm_timeout_s,
        observer=metrics.observe_upstream,
        fault_token=settings.mock_fault_token,
        transport=upstream_transport,
        upstream_mode=settings.upstream_mode,
        openai_api_key=settings.openai_api_key,
        openai_base_url=settings.openai_base_url,
        openai_model=settings.openai_model,
        anthropic_api_key=settings.anthropic_api_key,
        anthropic_base_url=settings.anthropic_base_url,
        anthropic_model=settings.anthropic_model,
    )
    usage_sync = UsageSync(settings.sync, transport=sync_transport)
    # No data in the wake-up. Other workers see the same SQL ledger on the
    # bounded recheck. One shared event per verified scope, not one per write.
    usage_changed: dict[str, asyncio.Event] = {}

    def notify_usage(dept: str) -> None:
        for scope in (dept, "fleet"):
            pending = usage_changed.pop(scope, None)
            if pending is not None:
                pending.set()

    agent_controller = SREAgentController(settings)
    ops_hub = ops_hub if ops_hub is not None else OpsIntelligenceHub()
    console_html = _CONSOLE_PATH.read_text(encoding="utf-8") if _CONSOLE_PATH.exists() else "<h1>Suya AI Desk</h1>"
    console_csp = _csp_for(console_html)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        log.info("gateway starting node=%s backend=%s cache=%s",
                 settings.node_name, settings.store_backend, settings.cache_enabled)
        if not settings.admin_key:
            log.warning("ADMIN_KEY not set: /admin/* endpoints are disabled")
        # Reporting failures must not block serving chat requests or health checks.
        poller = (asyncio.create_task(usage_sync.refresh_forever())
                  if settings.sync.accounts and settings.admin_key else None)
        try:
            yield
        finally:
            if poller is not None:
                poller.cancel()
                await asyncio.gather(poller, return_exceptions=True)
            await usage_sync.close()
            await upstream.aclose()
            if cache is not None:
                cache.close()
            store.close()

    app = FastAPI(title="Suya AI Desk AI Gateway", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.usage_sync = usage_sync
    app.state.store = store
    app.state.cache = cache
    app.state.metrics = metrics
    app.state.upstream = upstream
    app.state.agent_controller = agent_controller
    app.state.ops_hub = ops_hub

    # ------------------------------------------------------------------
    # middleware: server-owned request_id, golden-signal metrics, safe log
    # ------------------------------------------------------------------
    def route_template(scope) -> str:
        for route in app.router.routes:
            match, _ = route.matches(scope)
            if match == Match.FULL:
                return getattr(route, "path", "other")
        return "other"

    @app.middleware("http")
    async def observe(request: Request, call_next):
        # Always mint a server-owned UUID for audit_logs & budget_reservations (prevents spoofing/collision).
        rid = uuid.uuid4().hex
        corr = request.headers.get("x-request-id", "")
        request.state.request_id = rid
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        finally:
            elapsed = time.perf_counter() - t0
            path = route_template(request.scope)
            labels = {"method": request.method, "path": path, "status": str(status)}
            metrics.http_requests.labels(**labels).inc()
            metrics.http_duration.labels(**labels).observe(elapsed)
            if path not in ("/healthz", "/metrics"):
                log.info("rid=%s %s %s status=%s dur_ms=%d", rid, request.method, path, status, elapsed * 1000)
        response.headers["X-Request-ID"] = rid
        if corr and _CORR_ID_RE.match(corr):
            response.headers["X-Correlation-ID"] = corr
        response.headers["X-ModelPort-Node"] = settings.node_name
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    # ------------------------------------------------------------------
    # liveness / readiness / metrics
    # ------------------------------------------------------------------
    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "node": settings.node_name, "version": __version__}

    @app.get("/readyz")
    async def readyz():
        pg_ok = await run_in_threadpool(store.ping)
        redis_ok = True if (cache is None or not settings.cache_enabled) else await run_in_threadpool(cache.ping)
        ok = pg_ok and redis_ok
        store_kind = (
            "postgresql"
            if type(store).__name__ == "PostgresStore"
            else ("sqlite" if "SQLite" in type(store).__name__ else settings.store_backend)
        )
        cache_client = getattr(cache, "_client", None) if cache is not None else None
        cache_kind = (
            "disabled"
            if (cache is None or not settings.cache_enabled)
            else ("local_memory" if type(cache_client).__name__ == "_LocalTTLRedisClient" else "redis")
        )
        return JSONResponse(
            {
                "status": "ready" if ok else "degraded",
                "node": settings.node_name,
                "upstream_mode": settings.upstream_mode,
                "providers": settings.active_provider_labels(),
                "agent_harness": "pydantic-ai",
                "backends": {
                    "store": store_kind,
                    "cache": cache_kind,
                },
                "checks": {
                    "postgres": "ok" if pg_ok else "down",
                    "redis": "disabled" if not settings.cache_enabled else ("ok" if redis_ok else "down"),
                },
            },
            status_code=200 if ok else 503,
        )

    @app.get("/metrics")
    async def prometheus_metrics():
        return Response(metrics.render(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.get("/", response_class=HTMLResponse)
    async def console():
        return HTMLResponse(
            console_html,
            headers={"Content-Security-Policy": console_csp, "X-Frame-Options": "DENY",
                     "Referrer-Policy": "no-referrer"},
        )

    # ------------------------------------------------------------------
    # the fixed 5-step pipeline
    # ------------------------------------------------------------------
    async def audit_best_effort(record: AuditRecord, stage: str) -> None:
        try:
            await run_in_threadpool(store.insert_audit, record)
            notify_usage(record.dept_id)
        except StoreUnavailable:
            metrics.db_errors.labels(stage=stage).inc()

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        rid = request.state.request_id
        t0 = time.perf_counter()

        def elapsed_ms() -> int:
            return int((time.perf_counter() - t0) * 1000)

        # ---- Step 1: department API key auth (SHA-256 lookup) ----------
        api_key = _extract_api_key(request)
        if not api_key or len(api_key) > 256:
            metrics.auth_failures.inc()
            return _error(401, "unauthorized", "Missing or invalid API key.", rid)
        try:
            dept = await run_in_threadpool(store.authenticate, hash_key(api_key))
        except StoreUnavailable:
            metrics.db_errors.labels(stage="auth").inc()
            return _error(503, "store_unavailable", "Key store unavailable (fail-closed).", rid)
        if dept is None:
            metrics.auth_failures.inc()
            return _error(401, "unauthorized", "Missing or invalid API key.", rid)

        # ---- request body (supports prompt AND OpenAI messages[]) ------
        try:
            payload = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            payload = None
        model, prompt = _extract_prompt(payload)
        want_stream = isinstance(payload, dict) and payload.get("stream") is True
        if model is None or prompt is None:
            return _error(
                400,
                "invalid_request",
                'Body must be JSON: {"model": "frontier"|"sllm", "prompt": "<text>"} or OpenAI {"messages": [...]}.',
                rid,
            )

        # Reject oversized prompts BEFORE regex scanning (CPU DoS guard)
        if len(prompt) > settings.max_prompt_chars:
            return _error(400, "invalid_request", f"Prompt exceeds {settings.max_prompt_chars} characters.", rid)

        # ---- Step 2: PII guardrail — BEFORE idempotency & cache --------
        pii_types = detect_pii(prompt)
        if pii_types:
            for t in pii_types:
                metrics.pii_blocked.labels(dept=dept, type=t).inc()
            metrics.requests.labels(dept=dept, model=model, outcome="pii_blocked").inc()
            await audit_best_effort(
                AuditRecord(rid, dept, "pii_blocked", 422, pii_type=",".join(pii_types),
                            latency_ms=elapsed_ms(), node=settings.node_name),
                stage="audit_pii",
            )
            del prompt, payload
            return _error(422, "pii_detected",
                          "Prompt blocked by PII guardrail. It was not cached, stored, logged or forwarded.",
                          rid, pii_types=pii_types)

        # ---- Step 2.5: Optional Idempotency-Key atomic claim ------------
        idem_key = request.headers.get("idempotency-key", "").strip()
        idem_body_hash = ""
        idem_claimed = False
        if idem_key:
            if not _IDEM_KEY_RE.match(idem_key):
                return _error(400, "invalid_request", "Invalid Idempotency-Key header format.", rid)
            idem_body_hash = hashlib.sha256(f"{model}\n{prompt}".encode("utf-8")).hexdigest()
            try:
                claim_state, st_code, raw_json = await run_in_threadpool(
                    store.claim_idempotency, dept, idem_key, idem_body_hash
                )
            except StoreUnavailable:
                metrics.db_errors.labels(stage="idempotency").inc()
                return _error(503, "store_unavailable", "Idempotency store unavailable (fail-closed).", rid)
            if claim_state == "mismatch":
                return _error(
                    422,
                    "idempotency_payload_mismatch",
                    "Idempotency-Key was already used with a different request payload.",
                    rid,
                )
            if claim_state == "in_progress":
                return _error(
                    409,
                    "idempotency_in_progress",
                    "A request with this Idempotency-Key is currently in flight. Retry shortly.",
                    rid,
                )
            if claim_state == "completed" and raw_json is not None and st_code is not None:
                metrics.idempotent_replays.labels(dept=dept).inc()
                replayed = json.loads(raw_json)
                mp = replayed.get("modelport", {})
                replay_headers = {
                    "X-ModelPort-Cache": str(mp.get("cache", "REPLAY")),
                    "X-ModelPort-Fallback": "true" if mp.get("fallback") else "false",
                    "X-ModelPort-Model": str(mp.get("model_used", model)),
                    "X-ModelPort-Cost-USD": f"{money(mp.get('mock_cost_usd', 0)):.9f}",
                    "X-ModelPort-Idempotent-Replay": "true",
                }
                if mp.get("output_pii_redacted"):
                    replay_headers["X-ModelPort-Output-Redacted"] = "true"
                replay_resp = JSONResponse(replayed, status_code=st_code, headers=replay_headers)
                return _sse_response(replay_resp) if want_stream else replay_resp
            idem_claimed = True

        async def release_idem_claim() -> None:
            if idem_claimed and idem_key:
                try:
                    await run_in_threadpool(store.release_idempotency, dept, idem_key)
                except StoreUnavailable:
                    metrics.db_errors.labels(stage="idempotency_release").inc()

        # ---- Step 3: Redis exact-match cache (graceful degradation) -----
        cache_state = "OFF"
        ckey = None
        if cache is not None and settings.cache_enabled:
            ckey = cache_key(dept, model, settings.policy_ver, prompt)
            try:
                hit = await run_in_threadpool(cache.get, ckey)
                cache_state = "MISS"
            except CacheUnavailable as exc:
                hit = None
                cache_state = "BYPASS"
                if not exc.breaker_open:
                    metrics.redis_errors.inc()
                metrics.cache_bypass.labels(dept=dept).inc()
            if hit is not None:
                saved = money(hit.get("cost_usd", "0"))
                metrics.cache_hits.labels(dept=dept).inc()
                metrics.mock_saved.labels(dept=dept).inc(float(saved))
                metrics.requests.labels(dept=dept, model=model, outcome="cache_hit").inc()
                await audit_best_effort(
                    AuditRecord(rid, dept, "cache_hit", 200, model_requested=model,
                                model_used=hit.get("model_used"), cache_hit=True,
                                prompt_tokens=0, completion_tokens=0,
                                usage_source="reused", price_source="none",
                                mock_cost_usd=Decimal(0), saved_usd=saved,
                                latency_ms=elapsed_ms(), node=settings.node_name),
                    stage="audit_cache",
                )
                resp = _completion_response(
                    rid, dept, model, hit.get("model_used", model), hit.get("upstream", ""),
                    hit.get("completion", ""), 0, 0, "HIT", False, None, Decimal(0), Decimal(0),
                    settings, saved=saved,
                )
                if idem_claimed and idem_key:
                    try:
                        await run_in_threadpool(
                            store.save_idempotency,
                            dept,
                            idem_key,
                            200,
                            resp.body.decode("utf-8"),
                            settings.idempotency_ttl_s,
                            body_sha256=idem_body_hash,
                        )
                    except StoreUnavailable:
                        metrics.db_errors.labels(stage="idempotency_save").inc()
                wf_hdr = request.headers.get("x-workflow-id", "").strip()
                if wf_hdr and WORKFLOW_ID_RE.match(wf_hdr):
                    try:
                        ops_hub.record_workflow_execution(
                            dept_id=dept,
                            workflow_id=wf_hdr,
                            cache_hit=True,
                            cost_usd=Decimal(0),
                            saved_usd=saved,
                            latency_ms=elapsed_ms(),
                        )
                    except Exception:  # noqa: BLE001 - hot-path fault isolation
                        pass
                return _sse_response(resp) if want_stream else resp
            if cache_state == "MISS":
                metrics.cache_misses.labels(dept=dept).inc()

        # ---- Step 3.5: Policy-driven Soft-Cap Auto-Downgrade (FinOps) ---
        routed_model = model
        policy_route: str | None = None
        if settings.soft_budget_downgrade and model == "frontier":
            try:
                cur_b = await run_in_threadpool(store.get_budget, dept)
                if cur_b.ratio >= settings.soft_budget_ratio:
                    routed_model = "sllm"
                    policy_route = "soft_budget_sllm"
                    metrics.policy_downgrades.labels(dept=dept, reason=policy_route).inc()
            except (StoreUnavailable, UnknownDepartment):
                pass  # Step 4 reserve() handles fail-closed authoritatively

        # ---- Step 4: concurrency-safe budget reservation (fail-closed) --
        est_prompt_tokens = estimate_prompt_tokens(prompt)
        reserve_usd = money((est_prompt_tokens + settings.max_completion_tokens) * settings.price_per_token(routed_model))
        reserve_params = inspect.signature(store.reserve).parameters
        tracked_res_rid = rid if "request_id" in reserve_params else None
        try:
            if tracked_res_rid is not None:
                budget = await run_in_threadpool(
                    store.reserve, dept, reserve_usd, request_id=tracked_res_rid, ttl_s=settings.reservation_ttl_s
                )
            else:
                budget = await run_in_threadpool(store.reserve, dept, reserve_usd)
        except BudgetExceeded as exc:
            await release_idem_claim()
            metrics.budget_blocked.labels(dept=dept).inc()
            metrics.set_budget(exc.budget)
            metrics.requests.labels(dept=dept, model=model, outcome="budget_blocked").inc()
            await audit_best_effort(
                AuditRecord(rid, dept, "budget_blocked", 429, model_requested=model,
                            reserved_cost_usd=reserve_usd, latency_ms=elapsed_ms(), node=settings.node_name),
                stage="audit_budget",
            )
            b = exc.budget
            return _error(429, "budget_exceeded", "Monthly department budget would be exceeded.", rid,
                          monthly_budget_usd=float(b.monthly_budget_usd), spent_usd=float(b.spent_usd),
                          reserved_usd=float(b.reserved_usd), requested_reserve_usd=float(reserve_usd))
        except (StoreUnavailable, UnknownDepartment):
            await release_idem_claim()
            metrics.db_errors.labels(stage="reserve").inc()
            return _error(503, "store_unavailable", "Budget store unavailable (fail-closed, no model call).", rid)
        metrics.set_budget(budget)

        # ---- Step 5: upstream call + single fallback + output PII scan --
        try:
            result = await upstream.complete(routed_model, prompt, settings.max_completion_tokens, rid)
        except UpstreamFailed as exc:
            await release_idem_claim()
            metrics.upstream_failures.labels(dept=dept).inc()
            metrics.requests.labels(dept=dept, model=model, outcome="upstream_failed").inc()
            record = AuditRecord(rid, dept, "upstream_failed", 502, model_requested=model,
                                 fallback=routed_model == "frontier", reserved_cost_usd=reserve_usd,
                                 latency_ms=elapsed_ms(), node=settings.node_name)
            try:
                metrics.set_budget(
                    await run_in_threadpool(store.release, dept, reserve_usd, record, request_id=tracked_res_rid)
                )
                notify_usage(dept)
            except StoreUnavailable:
                metrics.db_errors.labels(stage="release").inc()
            return _error(502, "upstream_unavailable", "All upstream models failed; reservation released.",
                          rid, attempts=exc.attempts)

        # Output completion PII defense (never cache or leak PII generated by upstream)
        clean_completion, out_pii = redact_pii(result.completion)
        if out_pii:
            for t in out_pii:
                metrics.output_pii_redacted.labels(dept=dept, type=t).inc()

        if result.fallback:
            metrics.fallback.labels(dept=dept).inc()
        # The reservation can cap the internal ledger, never the observed usage.
        completion_tokens = result.completion_tokens
        usage_source = "estimated" if result.estimated_usage else result.provider
        raw_calc_usd, pricing_source = settings.calculate_cost_usd(
            result.model_used, result.upstream_name, result.prompt_tokens, completion_tokens,
            provider=result.provider, cached_input_tokens=result.cached_input_tokens,
            cache_created_tokens=result.cache_created_tokens, cache_hour_tokens=result.cache_hour_tokens,
        )
        raw_actual_usd = money(raw_calc_usd)
        actual_usd = raw_actual_usd
        if actual_usd > reserve_usd:
            overrun = raw_actual_usd - reserve_usd
            metrics.budget_overrun_usd.labels(dept=dept).inc(float(overrun))
            log.warning("rid=%s upstream usage above reservation (overrun=%s); capped on ledger", rid, overrun)
            actual_usd = reserve_usd

        # Compute FinOps savings when policy-routed to sLLM instead of frontier
        saved_usd = Decimal(0)
        if policy_route == "soft_budget_sllm":
            frontier_equiv, _ = settings.calculate_cost_usd(
                "frontier", settings.openai_model, result.prompt_tokens, completion_tokens
            )
            saved_usd = max(Decimal(0), money(frontier_equiv) - actual_usd)
            metrics.mock_saved.labels(dept=dept).inc(float(saved_usd))

        record = AuditRecord(rid, dept, "completion", 200, model_requested=model, model_used=result.model_used,
                             fallback=result.fallback, prompt_tokens=result.prompt_tokens,
                             completion_tokens=completion_tokens, reserved_cost_usd=reserve_usd,
                             mock_cost_usd=actual_usd, saved_usd=saved_usd,
                             usage_source=usage_source, price_source=pricing_source,
                             estimated_charge_usd=raw_actual_usd, cached_input_tokens=result.cached_input_tokens,
                             cache_created_tokens=result.cache_created_tokens,
                             latency_ms=elapsed_ms(), node=settings.node_name)
        try:
            metrics.set_budget(
                await run_in_threadpool(store.settle, dept, reserve_usd, actual_usd, record, request_id=tracked_res_rid)
            )
            notify_usage(dept)
        except StoreUnavailable:
            metrics.settlement_failures.inc()
            metrics.db_errors.labels(stage="settle").inc()
            log.error("rid=%s settlement failed; reservation held until TTL sweeper reclaims", rid)
        metrics.token_charge.labels(dept=dept, provider=result.provider, source=pricing_source).inc(float(raw_actual_usd))
        metrics.mock_cost.labels(dept=dept, model=result.model_used).inc(float(actual_usd))
        metrics.tokens.labels(dept=dept, model=result.model_used, kind="prompt").inc(result.prompt_tokens)
        metrics.tokens.labels(dept=dept, model=result.model_used, kind="completion").inc(completion_tokens)
        metrics.requests.labels(dept=dept, model=model,
                                outcome="fallback" if result.fallback else "completion").inc()

        # Cache write (never for fallback answers, policy downgrades, or redacted outputs)
        if ckey is not None and not result.fallback and policy_route is None and not out_pii:
            value = {
                "completion": clean_completion,
                "model_used": result.model_used,
                "upstream": result.upstream_name,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": completion_tokens,
                "cost_usd": str(actual_usd),
                "cached_at": int(time.time()),
            }
            try:
                await run_in_threadpool(cache.set, ckey, value, settings.cache_ttl_s)
            except CacheUnavailable as exc:
                if not exc.breaker_open:
                    metrics.redis_errors.inc()

        resp = _completion_response(
            rid, dept, model, result.model_used, result.upstream_name, clean_completion,
            result.prompt_tokens, completion_tokens, cache_state, result.fallback, result.fallback_reason,
            actual_usd, reserve_usd, settings, saved=saved_usd, policy_route=policy_route,
            output_pii_redacted=out_pii, estimated_charge_usd=raw_actual_usd,
            usage_source=usage_source, price_source=pricing_source,
            cached_input_tokens=result.cached_input_tokens, cache_created_tokens=result.cache_created_tokens,
        )

        if idem_claimed and idem_key:
            try:
                await run_in_threadpool(
                    store.save_idempotency,
                    dept,
                    idem_key,
                    200,
                    resp.body.decode("utf-8"),
                    settings.idempotency_ttl_s,
                    body_sha256=idem_body_hash,
                )
            except StoreUnavailable:
                metrics.db_errors.labels(stage="idempotency_save").inc()

        wf_hdr = request.headers.get("x-workflow-id", "").strip()
        if wf_hdr and WORKFLOW_ID_RE.match(wf_hdr):
            try:
                ops_hub.record_workflow_execution(
                    dept_id=dept,
                    workflow_id=wf_hdr,
                    cache_hit=False,
                    cost_usd=actual_usd,
                    saved_usd=saved_usd,
                    latency_ms=elapsed_ms(),
                )
            except Exception:  # noqa: BLE001 - hot-path fault isolation
                pass

        return _sse_response(resp) if want_stream else resp

    # ------------------------------------------------------------------
    # Self-service department usage & OpenAI-compatible model catalog
    # ------------------------------------------------------------------
    @app.get("/v1/models")
    async def list_models():
        labels = settings.active_provider_labels()
        return {
            "object": "list",
            "upstream_mode": settings.upstream_mode,
            "data": [
                {
                    "id": "frontier",
                    "object": "model",
                    "owned_by": "modelport-lite",
                    "provider_model": labels["frontier"],
                    "price_per_1m_usd": float(settings.prices_per_1m["frontier"]),
                },
                {
                    "id": "sllm",
                    "object": "model",
                    "owned_by": "modelport-lite",
                    "provider_model": labels["sllm"],
                    "price_per_1m_usd": float(settings.prices_per_1m["sllm"]),
                },
            ],
        }

    @app.get("/v1/usage/me")
    async def usage_me(request: Request):
        """Self-service department usage & budget ledger (X-API-Key / Bearer only, tenant-isolated)."""
        rid = request.state.request_id
        raw_key = _extract_api_key(request)
        if not raw_key or len(raw_key) > 256:
            metrics.auth_failures.inc()
            return _error(401, "unauthorized", "Missing or invalid API key.", rid)
        try:
            dept = await run_in_threadpool(store.authenticate, hash_key(raw_key))
        except StoreUnavailable:
            metrics.db_errors.labels(stage="auth").inc()
            return _error(503, "store_unavailable", "Key store unavailable (fail-closed).", rid)
        if dept is None:
            metrics.auth_failures.inc()
            return _error(401, "unauthorized", "Missing or invalid API key.", rid)
        try:
            usage = await run_in_threadpool(store.dept_usage, dept, 10)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="usage").inc()
            return _error(503, "store_unavailable", "Usage store unavailable.", rid)
        usage["upstream_mode"] = settings.upstream_mode
        usage["providers"] = settings.active_provider_labels()
        usage["soft_budget_downgrade"] = settings.soft_budget_downgrade
        usage["soft_budget_ratio"] = settings.soft_budget_ratio
        usage["soft_downgrade_active"] = bool(
            settings.soft_budget_downgrade and usage["budget_used_ratio"] >= settings.soft_budget_ratio
        )
        return usage

    # ------------------------------------------------------------------
    # admin (X-Admin-Key)
    # ------------------------------------------------------------------
    def admin_denied(request: Request) -> JSONResponse | None:
        rid = request.state.request_id
        if not settings.admin_key:
            return _error(403, "admin_disabled", "ADMIN_KEY is not configured on this node.", rid)
        provided = request.headers.get("x-admin-key", "")
        if not hmac.compare_digest(provided.encode("utf-8"), settings.admin_key.encode("utf-8")):
            return _error(401, "unauthorized", "Invalid admin key.", rid)
        return None

    @app.get("/admin/summary")
    async def admin_summary(request: Request):
        if (denied := admin_denied(request)) is not None:
            return denied
        try:
            depts = await run_in_threadpool(store.summary)
            for b in await run_in_threadpool(store.budgets):
                metrics.set_budget(b)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="admin").inc()
            return _error(503, "store_unavailable", "Store unavailable.", request.state.request_id)
        totals = {
            "requests_served": sum(d["requests_served"] for d in depts),
            "cache_hits": sum(d["cache_hits"] for d in depts),
            "pii_blocked": sum(d["pii_blocked"] for d in depts),
            "budget_blocked": sum(d["budget_blocked"] for d in depts),
            "fallbacks": sum(d["fallbacks"] for d in depts),
            "mock_cost_usd": round(sum(d["mock_cost_usd"] for d in depts), 9),
            "mock_saved_usd": round(sum(d["mock_saved_usd"] for d in depts), 9),
        }
        totals["cache_hit_rate"] = (
            round(totals["cache_hits"] / totals["requests_served"], 4) if totals["requests_served"] else 0.0
        )
        return {
            "node": settings.node_name,
            "policy_ver": settings.policy_ver,
            "cache_enabled": settings.cache_enabled,
            "soft_budget_downgrade": settings.soft_budget_downgrade,
            "pricing_per_1m_usd_synthetic": {k: float(v) for k, v in settings.prices_per_1m.items()},
            "departments": depts,
            "totals": totals,
            "generated_at": int(time.time()),
        }

    @app.post("/admin/reap-reservations")
    async def admin_reap_reservations(request: Request):
        """Reclaim expired in-flight budget holds left by crashed workers."""
        if (denied := admin_denied(request)) is not None:
            return denied
        try:
            counts = await run_in_threadpool(store.reap_expired_reservations, settings.node_name)
            for dept_id, cnt in counts.items():
                metrics.reservations_reaped.labels(dept=dept_id).inc(cnt)
            for b in await run_in_threadpool(store.budgets):
                metrics.set_budget(b)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="reap").inc()
            return _error(503, "store_unavailable", "Store unavailable.", request.state.request_id)
        return {"reaped": counts, "total_reaped": sum(counts.values())}

    @app.post("/admin/keys/{dept_id}/rotate")
    async def admin_rotate_key(dept_id: str, request: Request):
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        if not _DEPT_RE.match(dept_id):
            return _error(404, "unknown_department", "Unknown department.", rid)
        grace_seconds = 0
        raw_body = await request.body()
        if raw_body:
            try:
                body = json.loads(raw_body)
                if isinstance(body, dict) and "grace_seconds" in body:
                    g = int(body["grace_seconds"])
                    if g < 0 or g > 86400:
                        return _error(400, "invalid_request", "grace_seconds must be between 0 and 86400.", rid)
                    grace_seconds = g
            except (ValueError, TypeError):
                return _error(400, "invalid_request", "Invalid JSON body.", rid)

        new_key = f"mp_live_{dept_id}_{secrets.token_urlsafe(24)}"
        record = AuditRecord(rid, dept_id, "key_rotated", 200, node=settings.node_name)
        try:
            revoked = await run_in_threadpool(
                store.rotate_key, dept_id, hash_key(new_key), key_prefix(new_key),
                record, grace_seconds=grace_seconds,
            )
        except UnknownDepartment:
            return _error(404, "unknown_department", "Unknown department.", rid)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="rotate").inc()
            return _error(503, "store_unavailable", "Store unavailable; key NOT rotated.", rid)
        log.warning("rid=%s api key rotated dept=%s affected=%d grace_s=%d", rid, dept_id, revoked, grace_seconds)
        return JSONResponse(
            {
                "dept_id": dept_id,
                "api_key": new_key,
                "key_prefix": key_prefix(new_key),
                "revoked_keys": revoked,
                "grace_seconds": grace_seconds,
                "rotated_at": int(time.time()),
                "note": (
                    f"Zero-downtime rotation: old keys expire in {grace_seconds}s."
                    if grace_seconds > 0
                    else "Shown once. Old keys are rejected (401) immediately on every gateway node."
                ),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/admin/upstream-fault")
    async def admin_upstream_fault(request: Request):
        """Convenience proxy for the console's fallback demo (S1 fault injection)."""
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            body = None
        if not isinstance(body, dict) or body.get("target", "frontier") not in SUPPORTED_MODELS:
            return _error(400, "invalid_request", 'Body: {"target": "frontier"|"sllm", "force_503": bool, '
                                                  '"latency_ms": int}', rid)
        target = body.pop("target", "frontier")
        allowed = {k: body[k] for k in ("force_503", "latency_ms", "jitter_ms", "fail_rate") if k in body}
        try:
            state = await upstream.set_fault(target, allowed)
        except Exception as exc:  # noqa: BLE001 - surfaced as 502 to the operator
            return _error(502, "upstream_unavailable", f"Could not reach mock-{target}: {type(exc).__name__}", rid)
        return {"target": target, "state": state}

    @app.post("/admin/agent/diagnose")
    async def admin_agent_diagnose(request: Request):
        """Run the PydanticAI HITL AIOps SRE triage agent (read-only tools + approval gate)."""
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        question = "전사 클러스터 상태, 부서별 예산·캐시 효율, 보안 이상을 종합 진단하고 필요한 조치를 제안해 주세요."
        raw = await request.body()
        if raw:
            try:
                body = json.loads(raw)
                if isinstance(body, dict) and isinstance(body.get("question"), str) and body["question"].strip():
                    question = body["question"].strip()[:1000]
            except ValueError:
                return _error(400, "invalid_request", "Body must be JSON.", rid)
        deps = SREAgentDeps(
            store=store,
            cache=cache,
            upstream=upstream,
            metrics=metrics,
            settings=settings,
            node_name=settings.node_name,
            ops_hub=ops_hub,
        )
        try:
            return await agent_controller.diagnose(question, deps)
        except StoreUnavailable:
            return _error(503, "store_unavailable", "Store unavailable during SRE diagnosis.", rid)

    @app.post("/admin/agent/runs/{run_id}/decide")
    async def admin_agent_decide(run_id: str, request: Request):
        """Approve or reject DeferredToolRequests from a paused PydanticAI SRE agent run."""
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        try:
            body = json.loads(await request.body())
        except ValueError:
            return _error(
                400, "invalid_request", 'Body must be JSON: {"approvals": {"<tool_call_id>": true|false}}.', rid
            )
        if not isinstance(body, dict) or not isinstance(body.get("approvals"), dict):
            return _error(400, "invalid_request", "Field 'approvals' must be an object mapping tool_call_id -> boolean.", rid)
        deps = SREAgentDeps(
            store=store,
            cache=cache,
            upstream=upstream,
            metrics=metrics,
            settings=settings,
            node_name=settings.node_name,
            ops_hub=ops_hub,
        )
        out = await agent_controller.decide(run_id, body["approvals"], deps)
        if out is None:
            return _error(404, "unknown_agent_run", "Agent run not found or expired.", rid)
        return out

    # ------------------------------------------------------------------
    # Operational Intelligence Hub (Read-Only Briefing · Second Brain · Workflows)
    # ------------------------------------------------------------------
    async def resolve_read_scope(request: Request) -> tuple[str | None, JSONResponse | None]:
        """Resolve server-verified access scope: 'fleet' for valid X-Admin-Key, or dept_id for valid API key."""
        rid = request.state.request_id
        provided_admin = request.headers.get("x-admin-key", "").strip()
        if provided_admin and settings.admin_key:
            if hmac.compare_digest(provided_admin.encode("utf-8"), settings.admin_key.encode("utf-8")):
                return "fleet", None
            return None, _error(401, "unauthorized", "Invalid admin key.", rid)
        api_key = _extract_api_key(request)
        if not api_key or len(api_key) > 256:
            return None, _error(401, "invalid_api_key", "Missing X-API-Key, Bearer token, or X-Admin-Key.", rid)
        try:
            dept_id = await run_in_threadpool(store.authenticate, hash_key(api_key))
        except StoreUnavailable:
            metrics.db_errors.labels(stage="ops_auth").inc()
            return None, _error(503, "store_unavailable", "Auth store unavailable (fail-closed).", rid)
        if dept_id is None:
            return None, _error(401, "invalid_api_key", "Invalid or revoked department API key.", rid)
        return dept_id, None

    @app.get("/v1/usage/exchange")
    async def usage_exchange(request: Request, refresh: bool = False):
        # No caller-supplied target URLs. The pair is always USD -> KRW.
        _, denied = await resolve_read_scope(request)
        if denied is not None:
            return denied
        snapshot = await usage_sync.exchange(force=refresh)
        return JSONResponse(snapshot, headers={"Cache-Control": "no-store"})

    @app.get("/v1/usage/providers")
    async def usage_providers(request: Request):
        if (denied := admin_denied(request)) is not None:
            return denied
        report = await usage_sync.reports("fleet")
        return JSONResponse(report, headers={"Cache-Control": "no-store"})

    @app.get("/v1/usage/month")
    async def monthly_usage(request: Request, watch: bool = False):
        """This month's dashboard. Only a verified administrator can read all teams."""
        scope, denied = await resolve_read_scope(request)
        if denied is not None or scope is None:
            return denied
        if watch:
            changed = usage_changed.setdefault(scope, asyncio.Event())
            try:
                await asyncio.wait_for(changed.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
            # A rotated key can expire while a dashboard is waiting.
            checked, denied = await resolve_read_scope(request)
            if denied is not None:
                return denied
            if checked != scope:
                return _error(401, "scope_changed", "Refresh access.", request.state.request_id)
        try:
            data = await run_in_threadpool(store.monthly_usage, None if scope == "fleet" else scope)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="usage").inc()
            return _error(503, "store_unavailable", "Usage store unavailable.", request.state.request_id)
        data["scope"] = scope
        data["soft_budget_downgrade"] = settings.soft_budget_downgrade
        data["soft_budget_ratio"] = settings.soft_budget_ratio
        return JSONResponse(data, headers={"Cache-Control": "no-store"})

    @app.get("/v1/ops/briefing")
    async def ops_briefing(request: Request):
        """Read-only deterministic operational triage briefing (zero mutations)."""
        scope, denied = await resolve_read_scope(request)
        if denied is not None or scope is None:
            return denied
        rid = request.state.request_id
        try:
            month = await run_in_threadpool(store.monthly_usage, None if scope == "fleet" else scope)
            depts = month["departments"]
            sec = await run_in_threadpool(store.security_snapshot)
            # Key rotation and expired holds have their own lifetimes. All usage
            # counters, including privacy rates, must use the same UTC month.
            sec["pii_blocked_by_dept"] = {d["dept_id"]: d["pii_blocked"] for d in depts}
            redis_ok = True if (cache is None or not settings.cache_enabled) else await run_in_threadpool(cache.ping)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="ops_briefing").inc()
            return _error(503, "store_unavailable", "Store unavailable during operational briefing.", rid)
        store_kind = (
            "postgresql"
            if type(store).__name__ == "PostgresStore"
            else ("sqlite" if "SQLite" in type(store).__name__ else settings.store_backend)
        )
        cache_client = getattr(cache, "_client", None) if cache is not None else None
        cache_kind = (
            "disabled"
            if (cache is None or not settings.cache_enabled)
            else ("local_memory" if type(cache_client).__name__ == "_LocalTTLRedisClient" else "redis")
        )
        return ops_hub.build_briefing(
            depts_summary=depts,
            security_snap=sec,
            upstream_faults=upstream.fault_status(),
            cache_enabled=settings.cache_enabled,
            cache_ok=redis_ok,
            store_backend=store_kind,
            cache_backend=cache_kind,
            node_name=settings.node_name,
            allowed_scope=scope,
        )

    @app.get("/v1/brain/entries")
    async def brain_entries(request: Request, q: str = "", category: str = "", limit: int = 12):
        """Read-only search over cited ADRs, S1/S4 Postmortems, FinOps models, and authorized runbook notes."""
        scope, denied = await resolve_read_scope(request)
        if denied is not None or scope is None:
            return denied
        return await run_in_threadpool(
            ops_hub.search_brain,
            q,
            category=category,
            allowed_scope=scope,
            limit=limit,
            node_name=settings.node_name,
        )

    @app.post("/admin/brain/notes")
    async def admin_add_brain_note(request: Request):
        """Record a sanitized operator decision/runbook note (X-Admin-Key required, PII Fail-Closed 422)."""
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        try:
            body = json.loads(await request.body() or b"{}")
        except ValueError:
            return _error(400, "invalid_request", "Body must be valid JSON.", rid)
        if not isinstance(body, dict):
            return _error(400, "invalid_request", "Body must be a JSON object.", rid)
        try:
            entry = await run_in_threadpool(
                ops_hub.add_operator_note,
                title=str(body.get("title", "")),
                category=str(body.get("category", "runbook")),
                decision=str(body.get("decision", "")),
                rationale=str(body.get("rationale", "")),
                constraints=str(body.get("constraints", "")),
                scope=str(body.get("scope", "admin_only")),
            )
        except ValueError as exc:
            code = str(exc)
            if code == "pii_detected":
                pii_types = getattr(exc, "pii_types", ["pii"])
                return _error(
                    422,
                    "pii_detected",
                    f"Operator note blocked: sensitive pattern detected ({', '.join(pii_types)}). Nothing stored.",
                    rid,
                    pii_types=pii_types,
                )
            return _error(400, code, f"Invalid note payload ({code}).", rid)
        return JSONResponse(
            {"status": "created", "node": settings.node_name, "persistence": "node_local_in_memory", "entry": entry},
            status_code=201,
        )

    @app.get("/v1/recommendations/workflows")
    async def recommend_workflows(request: Request, dept_id: str = ""):
        """Read-only telemetry-backed workflow standardization recommendations (strictly tenant-isolated)."""
        scope, denied = await resolve_read_scope(request)
        if denied is not None or scope is None:
            return denied
        rid = request.state.request_id
        requested_dept = (dept_id or "").strip().lower()
        if scope == "fleet":
            target_dept = requested_dept if requested_dept else "mkt"
            if not _DEPT_RE.match(target_dept) or target_dept not in ("mkt", "dev", "fin", "hr"):
                return _error(404, "unknown_department", "Unknown department.", rid)
        else:
            if requested_dept and requested_dept != scope:
                return _error(
                    403,
                    "forbidden_department_scope",
                    "Department API keys can only inspect their own workflow telemetry.",
                    rid,
                )
            target_dept = scope
        try:
            depts = await run_in_threadpool(store.summary)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="workflows").inc()
            return _error(503, "store_unavailable", "Store unavailable.", rid)
        dept_row = next((d for d in depts if d["dept_id"] == target_dept), None)
        return ops_hub.recommend_workflows(dept_id=target_dept, dept_summary=dept_row, node_name=settings.node_name)

    return app


def _completion_response(
    rid: str,
    dept: str,
    model: str,
    model_used: str,
    upstream_name: str,
    completion: str,
    prompt_tokens: int,
    completion_tokens: int,
    cache_state: str,
    fallback: bool,
    fallback_reason: str | None,
    cost: Decimal,
    reserved: Decimal,
    settings: Settings,
    saved: Decimal | None = None,
    policy_route: str | None = None,
    output_pii_redacted: list[str] | None = None,
    usage_source: str = "reused",
    price_source: str = "none",
    estimated_charge_usd: Decimal = Decimal(0),
    cached_input_tokens: int = 0,
    cache_created_tokens: int = 0,
) -> JSONResponse:
    body = {
        "id": f"chatcmpl-{rid}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": completion}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "modelport": {
            "request_id": rid,
            "dept_id": dept,
            "model_requested": model,
            "model_used": model_used,
            "upstream": upstream_name,
            "cache": cache_state,
            "fallback": fallback,
            "fallback_reason": fallback_reason,
            "policy_routed": policy_route,
            "output_pii_redacted": output_pii_redacted or [],
            "mock_cost_usd": float(cost),
            "token_cost_usd": float(estimated_charge_usd),
            "price_source": price_source,
            "usage_source": usage_source,
            "cached_input_tokens": cached_input_tokens,
            "cache_created_tokens": cache_created_tokens,
            "reserved_cost_usd": float(reserved),
            "mock_saved_usd": float(saved) if saved is not None else 0.0,
            "policy_ver": settings.policy_ver,
            "node": settings.node_name,
        },
    }
    headers = {
        "X-ModelPort-Cache": cache_state,
        "X-ModelPort-Fallback": "true" if fallback else "false",
        "X-ModelPort-Model": model_used,
        "X-ModelPort-Cost-USD": f"{cost:.9f}",
    }
    if policy_route:
        headers["X-ModelPort-Policy-Routed"] = policy_route
    if output_pii_redacted:
        headers["X-ModelPort-Output-Redacted"] = "true"
    return JSONResponse(body, headers=headers)


def _sse_response(resp: JSONResponse) -> StreamingResponse:
    """Emit spec-compliant OpenAI SSE chunks AFTER all 5 guardrails & output PII redaction complete.

    Security-first design (ADR-005): buffering & running `redact_pii()` before chunking prevents
    split-token PII leakage (e.g., an RRN or phone number spanning two streaming tokens) while
    preserving full drop-in compatibility with `openai.OpenAI(...).chat.completions.create(stream=True)`.
    """
    payload = json.loads(resp.body.decode("utf-8"))
    cmpl_id = payload["id"]
    created = payload["created"]
    model = payload["model"]
    text = str(payload["choices"][0]["message"]["content"])
    usage = payload.get("usage", {})
    mp = payload.get("modelport", {})

    # Split into clean readable SSE chunks (12-char / word-boundary friendly slices)
    chunks: list[str] = []
    if text:
        words = text.split(" ")
        buf = ""
        for idx, word in enumerate(words):
            piece = word if idx == 0 else " " + word
            if len(buf) + len(piece) > 18 and buf:
                chunks.append(buf)
                buf = piece
            else:
                buf += piece
        if buf:
            chunks.append(buf)

    async def event_stream():
        first_chunk = {
            "id": cmpl_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(first_chunk, ensure_ascii=False)}\n\n"
        for part in chunks:
            frame = {
                "id": cmpl_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {"content": part}, "finish_reason": None}],
            }
            yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
        final_frame = {
            "id": cmpl_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": usage,
            "modelport": mp,
        }
        yield f"data: {json.dumps(final_frame, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    headers = {
        k: v
        for k, v in resp.headers.items()
        if k.lower() not in {"content-length", "content-type"}
    }
    headers["X-Accel-Buffering"] = "no"
    headers["Cache-Control"] = "no-store"
    return StreamingResponse(event_stream(), status_code=resp.status_code, media_type="text/event-stream", headers=headers)
