"""ModelPort Lite AI Gateway — FastAPI application factory.

Run (production):  uvicorn --factory gateway.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import base64
import hashlib
import hmac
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
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.routing import Match

from . import __version__
from .cache import CacheUnavailable, RedisCache, cache_key
from .config import SUPPORTED_MODELS, Settings
from .demo_seed import hash_key, key_prefix
from .metrics import CONTENT_TYPE_LATEST, Metrics
from .pii import detect_pii
from .store import (
    AuditRecord,
    BudgetExceeded,
    StoreUnavailable,
    UnknownDepartment,
    build_store,
    money,
)
from .upstream import UpstreamClient, UpstreamFailed

log = logging.getLogger("modelport.gateway")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DEPT_RE = re.compile(r"^[a-z]{2,8}$")
_CONSOLE_PATH = Path(__file__).parent / "static" / "console.html"


def estimate_prompt_tokens(prompt: str) -> int:
    """Conservative estimate (>= mock tokenizer's ceil(chars/4)) used for the reservation."""
    return max(1, math.ceil(len(prompt.encode("utf-8")) / 3))


def _request_id(request: Request) -> str:
    rid = request.headers.get("x-request-id", "")
    return rid if _REQUEST_ID_RE.match(rid) else uuid.uuid4().hex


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
) -> FastAPI:
    settings = settings or Settings.from_env()
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # per-call upstream URLs are noise

    metrics = Metrics(settings.node_name)
    store = store if store is not None else build_store(settings)
    if cache is None and settings.cache_enabled:
        cache = RedisCache.from_settings(settings)
    upstream = UpstreamClient(
        settings.mock_frontier_url,
        settings.mock_sllm_url,
        frontier_timeout_s=settings.frontier_timeout_s,
        sllm_timeout_s=settings.sllm_timeout_s,
        transport=upstream_transport,
        observer=metrics.observe_upstream,
        fault_token=settings.mock_fault_token,
    )
    console_html = _CONSOLE_PATH.read_text(encoding="utf-8") if _CONSOLE_PATH.exists() else "<h1>ModelPort</h1>"
    console_csp = _csp_for(console_html)
    gauge_state = {"refreshed": 0.0}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        log.info("gateway starting node=%s backend=%s cache=%s", settings.node_name, settings.store_backend,
                 settings.cache_enabled)
        if not settings.admin_key:
            log.warning("ADMIN_KEY not set: /admin/* endpoints are disabled")
        yield
        await upstream.aclose()
        if cache is not None:
            cache.close()
        store.close()

    app = FastAPI(title="ModelPort Lite AI Gateway", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.store = store
    app.state.cache = cache
    app.state.metrics = metrics
    app.state.upstream = upstream

    # ------------------------------------------------------------------
    # middleware: request id, golden-signal metrics, safe access log
    # ------------------------------------------------------------------
    def route_template(scope) -> str:
        for route in app.router.routes:
            match, _ = route.matches(scope)
            if match == Match.FULL:
                return getattr(route, "path", "other")
        return "other"  # unknown paths collapse into one label (no cardinality blow-up)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        rid = _request_id(request)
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
                # Never log bodies / prompts / keys — only metadata.
                log.info("rid=%s %s %s status=%s dur_ms=%d", rid, request.method, path, status, elapsed * 1000)
        response.headers["X-Request-ID"] = rid
        response.headers["X-ModelPort-Node"] = settings.node_name
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    # ------------------------------------------------------------------
    # liveness / readiness / metrics
    # ------------------------------------------------------------------
    @app.get("/healthz")
    async def healthz():
        # Liveness ONLY: no DB / Redis calls so a dependency outage cannot
        # cascade into Nginx / Keepalived marking every gateway dead.
        return {"status": "ok", "node": settings.node_name, "version": __version__}

    @app.get("/readyz")
    async def readyz():
        db_ok = await run_in_threadpool(store.ping)
        if cache is None:
            redis_state = "disabled"
        else:
            redis_state = "ok" if await run_in_threadpool(cache.ping) else "down"
        ready = db_ok and redis_state != "down"
        body = {
            "status": "ready" if ready else "not_ready",
            "node": settings.node_name,
            "checks": {"postgres": "ok" if db_ok else "down", "redis": redis_state},
        }
        return JSONResponse(body, status_code=200 if ready else 503)

    @app.get("/metrics")
    async def metrics_endpoint():
        now = time.monotonic()
        if now - gauge_state["refreshed"] > 15:
            gauge_state["refreshed"] = now
            try:
                for b in await run_in_threadpool(store.budgets):
                    metrics.set_budget(b)
            except StoreUnavailable:
                metrics.db_errors.labels(stage="metrics").inc()
        return Response(metrics.render(), media_type=CONTENT_TYPE_LATEST)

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
        except StoreUnavailable:
            metrics.db_errors.labels(stage=stage).inc()

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        rid = request.state.request_id
        t0 = time.perf_counter()

        def elapsed_ms() -> int:
            return int((time.perf_counter() - t0) * 1000)

        # ---- Step 1: department API key auth (SHA-256 lookup) ----------
        api_key = request.headers.get("x-api-key", "")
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

        # ---- request body (validated manually; never echoed back) -------
        try:
            payload = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            payload = None
        model = payload.get("model", "frontier") if isinstance(payload, dict) else None
        prompt = payload.get("prompt") if isinstance(payload, dict) else None
        if model not in SUPPORTED_MODELS or not isinstance(prompt, str) or not prompt.strip():
            return _error(400, "invalid_request",
                          'Body must be JSON: {"model": "frontier"|"sllm", "prompt": "<text>"}.', rid)

        # ---- Step 2: PII guardrail — BEFORE cache, nothing persisted ----
        pii_types = detect_pii(prompt)
        if pii_types:
            for t in pii_types:
                metrics.pii_blocked.labels(dept=dept, type=t).inc()
            metrics.requests.labels(dept=dept, model=model, outcome="pii_blocked").inc()
            # audit = {dept_id, pii_type, timestamp} only — no prompt, no hash of it
            await audit_best_effort(
                AuditRecord(rid, dept, "pii_blocked", 422, pii_type=",".join(pii_types),
                            latency_ms=elapsed_ms(), node=settings.node_name),
                stage="audit_pii",
            )
            del prompt, payload
            return _error(422, "pii_detected",
                          "Prompt blocked by PII guardrail. It was not cached, stored, logged or forwarded.",
                          rid, pii_types=pii_types)

        if len(prompt) > settings.max_prompt_chars:
            return _error(400, "invalid_request", f"Prompt exceeds {settings.max_prompt_chars} characters.", rid)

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
                                prompt_tokens=int(hit.get("prompt_tokens", 0)),
                                completion_tokens=int(hit.get("completion_tokens", 0)),
                                mock_cost_usd=Decimal(0), saved_usd=saved,
                                latency_ms=elapsed_ms(), node=settings.node_name),
                    stage="audit_cache",
                )
                return _completion_response(
                    rid, dept, model, hit.get("model_used", model), hit.get("upstream", ""),
                    hit.get("completion", ""), int(hit.get("prompt_tokens", 0)),
                    int(hit.get("completion_tokens", 0)), "HIT", False, None, Decimal(0), Decimal(0),
                    settings, saved=saved,
                )
            if cache_state == "MISS":
                metrics.cache_misses.labels(dept=dept).inc()

        # ---- Step 4: concurrency-safe budget reservation (fail-closed) --
        est_prompt_tokens = estimate_prompt_tokens(prompt)
        reserve_usd = money((est_prompt_tokens + settings.max_completion_tokens) * settings.price_per_token(model))
        try:
            budget = await run_in_threadpool(store.reserve, dept, reserve_usd)
        except BudgetExceeded as exc:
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
            metrics.db_errors.labels(stage="reserve").inc()
            return _error(503, "store_unavailable", "Budget store unavailable (fail-closed, no model call).", rid)
        metrics.set_budget(budget)

        # ---- Step 5: upstream call + single fallback + settlement -------
        try:
            result = await upstream.complete(model, prompt, settings.max_completion_tokens, rid)
        except UpstreamFailed as exc:
            metrics.upstream_failures.labels(dept=dept).inc()
            metrics.requests.labels(dept=dept, model=model, outcome="upstream_failed").inc()
            record = AuditRecord(rid, dept, "upstream_failed", 502, model_requested=model,
                                 fallback=model == "frontier", reserved_cost_usd=reserve_usd,
                                 latency_ms=elapsed_ms(), node=settings.node_name)
            try:
                metrics.set_budget(await run_in_threadpool(store.release, dept, reserve_usd, record))
            except StoreUnavailable:
                # reservation stays held -> conservative (can only under-spend)
                metrics.db_errors.labels(stage="release").inc()
            return _error(502, "upstream_unavailable", "All upstream models failed; reservation released.",
                          rid, attempts=exc.attempts)

        if result.fallback:
            metrics.fallback.labels(dept=dept).inc()
        completion_tokens = min(result.completion_tokens, settings.max_completion_tokens)
        actual_usd = money((result.prompt_tokens + completion_tokens) * settings.price_per_token(result.model_used))
        if actual_usd > reserve_usd:  # reservation is the hard cap -> budget invariant holds
            log.warning("rid=%s upstream usage above reservation; capped", rid)
            actual_usd = reserve_usd
        record = AuditRecord(rid, dept, "completion", 200, model_requested=model, model_used=result.model_used,
                             fallback=result.fallback, prompt_tokens=result.prompt_tokens,
                             completion_tokens=completion_tokens, reserved_cost_usd=reserve_usd,
                             mock_cost_usd=actual_usd, latency_ms=elapsed_ms(), node=settings.node_name)
        try:
            metrics.set_budget(await run_in_threadpool(store.settle, dept, reserve_usd, actual_usd, record))
        except StoreUnavailable:
            metrics.settlement_failures.inc()
            metrics.db_errors.labels(stage="settle").inc()
            log.error("rid=%s settlement failed; reservation kept (conservative)", rid)
        metrics.mock_cost.labels(dept=dept, model=result.model_used).inc(float(actual_usd))
        metrics.tokens.labels(dept=dept, model=result.model_used, kind="prompt").inc(result.prompt_tokens)
        metrics.tokens.labels(dept=dept, model=result.model_used, kind="completion").inc(completion_tokens)
        metrics.requests.labels(dept=dept, model=model,
                                outcome="fallback" if result.fallback else "completion").inc()

        # Cache write (never for fallback answers: frontier key must hold frontier output)
        if ckey is not None and not result.fallback:
            value = {
                "completion": result.completion,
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

        return _completion_response(
            rid, dept, model, result.model_used, result.upstream_name, result.completion,
            result.prompt_tokens, completion_tokens, cache_state, result.fallback, result.fallback_reason,
            actual_usd, reserve_usd, settings,
        )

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
            "pricing_per_1m_usd_synthetic": {k: float(v) for k, v in settings.prices_per_1m.items()},
            "departments": depts,
            "totals": totals,
            "generated_at": int(time.time()),
        }

    @app.post("/admin/keys/{dept_id}/rotate")
    async def admin_rotate_key(dept_id: str, request: Request):
        if (denied := admin_denied(request)) is not None:
            return denied
        rid = request.state.request_id
        if not _DEPT_RE.match(dept_id):
            return _error(404, "unknown_department", "Unknown department.", rid)
        new_key = f"mp_live_{dept_id}_{secrets.token_urlsafe(24)}"
        record = AuditRecord(rid, dept_id, "key_rotated", 200, node=settings.node_name)
        try:
            revoked = await run_in_threadpool(store.rotate_key, dept_id, hash_key(new_key), key_prefix(new_key),
                                              record)
        except UnknownDepartment:
            return _error(404, "unknown_department", "Unknown department.", rid)
        except StoreUnavailable:
            metrics.db_errors.labels(stage="rotate").inc()
            return _error(503, "store_unavailable", "Store unavailable; key NOT rotated.", rid)
        log.warning("rid=%s api key rotated dept=%s revoked=%d", rid, dept_id, revoked)  # key itself never logged
        return JSONResponse(
            {
                "dept_id": dept_id,
                "api_key": new_key,
                "key_prefix": key_prefix(new_key),
                "revoked_keys": revoked,
                "rotated_at": int(time.time()),
                "note": "Shown once. Old keys are rejected (401) immediately on every gateway node.",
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
            "mock_cost_usd": float(cost),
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
    return JSONResponse(body, headers=headers)
