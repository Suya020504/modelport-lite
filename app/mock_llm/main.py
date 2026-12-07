"""Parameterised mock LLM server (mock-frontier / mock-sllm).

Purely synthetic: never calls a real model, never echoes the prompt back,
never logs prompt text. Behaviour is controlled by environment variables and
can be changed at runtime through POST /admin/fault for deterministic S1
fault injection.

Env: MODEL_NAME, BASE_LATENCY_MS, JITTER_MS, FAIL_RATE, FORCE_503,
     UNIT_PRICE_PER_1M, FAULT_TOKEN (optional: protects /admin/fault)

Run:  uvicorn --factory mock_llm.main:create_app --host 0.0.0.0 --port 8001
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import math
import os
import random
import threading
from dataclasses import asdict, dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

log = logging.getLogger("modelport.mock_llm")

_WORDS = (
    "synthetic insight budget cache latency gateway policy fallback cost token region department "
    "forecast summary metric reliability capacity guardrail compliance report draft analysis"
).split()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    return default if raw in (None, "") else raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class MockState:
    model_name: str = "mock-frontier"
    base_latency_ms: int = 350
    jitter_ms: int = 50
    fail_rate: float = 0.0
    force_503: bool = False
    unit_price_per_1m: float = 3.00

    @classmethod
    def from_env(cls) -> "MockState":
        return cls(
            model_name=os.getenv("MODEL_NAME", "mock-frontier"),
            base_latency_ms=int(os.getenv("BASE_LATENCY_MS", "350")),
            jitter_ms=int(os.getenv("JITTER_MS", "50")),
            fail_rate=float(os.getenv("FAIL_RATE", "0")),
            force_503=_env_bool("FORCE_503", False),
            unit_price_per_1m=float(os.getenv("UNIT_PRICE_PER_1M", "3.00")),
        )


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20000)
    max_tokens: int = Field(default=256, ge=1, le=4096)


class FaultRequest(BaseModel):
    force_503: bool | None = None
    latency_ms: int | None = Field(default=None, ge=0, le=60000)
    jitter_ms: int | None = Field(default=None, ge=0, le=10000)
    fail_rate: float | None = Field(default=None, ge=0.0, le=1.0)


def count_tokens(text: str) -> int:
    """Toy tokenizer: ~4 characters per token."""
    return max(1, math.ceil(len(text) / 4))


def create_app(state: MockState | None = None, fault_token: str | None = None) -> FastAPI:
    state = state or MockState.from_env()
    fault_token = fault_token if fault_token is not None else (os.getenv("FAULT_TOKEN") or None)
    lock = threading.Lock()
    rng = random.Random()

    registry = CollectorRegistry()
    m_requests = Counter("mock_llm_requests_total", "Mock generate calls", ["model", "status"], registry=registry)
    m_latency = Histogram(
        "mock_llm_latency_seconds", "Injected mock latency", ["model"], registry=registry,
        buckets=(0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.5, 5.0, 10.0),
    )
    m_force = Gauge("mock_llm_force_503", "1 when FORCE_503 fault is active", ["model"], registry=registry)
    m_force.labels(model=state.model_name).set(1 if state.force_503 else 0)

    app = FastAPI(title=f"ModelPort {state.model_name}", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.mock = state

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "model": state.model_name}

    @app.post("/generate")
    async def generate(req: GenerateRequest):
        with lock:
            force_503, fail_rate = state.force_503, state.fail_rate
            base, jitter = state.base_latency_ms, state.jitter_ms
        if force_503 or (fail_rate > 0 and rng.random() < fail_rate):
            m_requests.labels(model=state.model_name, status="503").inc()
            return JSONResponse({"error": "mock upstream unavailable (injected)"}, status_code=503)

        delay_s = max(0.0, (base + (rng.uniform(-jitter, jitter) if jitter else 0)) / 1000.0)
        if delay_s:
            await asyncio.sleep(delay_s)
        m_latency.labels(model=state.model_name).observe(delay_s)

        digest = hashlib.sha256(req.prompt.encode("utf-8")).hexdigest()
        completion_tokens = min(req.max_tokens, 24 + int(digest[:4], 16) % 104)
        words = [_WORDS[int(digest[i % 60: i % 60 + 2], 16) % len(_WORDS)] for i in range(completion_tokens)]
        completion = f"[{state.model_name}] synthetic answer {digest[:8]}: " + " ".join(words)
        prompt_tokens = count_tokens(req.prompt)
        m_requests.labels(model=state.model_name, status="200").inc()
        return {
            "model": state.model_name,
            "completion": completion,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "unit_price_per_1m": state.unit_price_per_1m,
            "latency_ms": int(delay_s * 1000),
        }

    def _fault_denied(request: Request) -> JSONResponse | None:
        if fault_token and not hmac.compare_digest(
            request.headers.get("x-fault-token", "").encode(), fault_token.encode()
        ):
            return JSONResponse({"error": "invalid fault token"}, status_code=401)
        return None

    @app.get("/admin/fault")
    async def get_fault(request: Request):
        if (denied := _fault_denied(request)) is not None:
            return denied
        return asdict(state)

    @app.post("/admin/fault")
    async def set_fault(req: FaultRequest, request: Request):
        if (denied := _fault_denied(request)) is not None:
            return denied
        with lock:
            if req.force_503 is not None:
                state.force_503 = req.force_503
            if req.latency_ms is not None:
                state.base_latency_ms = req.latency_ms
            if req.jitter_ms is not None:
                state.jitter_ms = req.jitter_ms
            if req.fail_rate is not None:
                state.fail_rate = req.fail_rate
            snapshot = asdict(state)
        m_force.labels(model=state.model_name).set(1 if state.force_503 else 0)
        log.warning("fault state changed: %s", snapshot)
        return snapshot

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    return app
