"""Step 5 — upstream mock model call with a single automatic fallback.

frontier request:
    call mock-frontier (timeout = FRONTIER_TIMEOUT_S, default 1.5s)
    on 503 / any 5xx / timeout / connection error -> retry ONCE on mock-sllm
sllm request:
    call mock-sllm only (no further fallback)

The deadline is enforced twice: by the httpx timeout and by asyncio.wait_for
(total wall-clock budget, so a slow-drip upstream cannot hold the request).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger("modelport.upstream")


class UpstreamFailed(Exception):
    def __init__(self, reason: str, attempts: list[str]):
        super().__init__(reason)
        self.attempts = attempts


@dataclass
class UpstreamResult:
    model_used: str  # "frontier" | "sllm"
    upstream_name: str  # e.g. "mock-frontier"
    completion: str
    prompt_tokens: int
    completion_tokens: int
    fallback: bool
    latency_s: float
    fallback_reason: str | None = None


class _Retryable(Exception):
    pass


class UpstreamClient:
    def __init__(
        self,
        frontier_url: str,
        sllm_url: str,
        frontier_timeout_s: float = 1.5,
        sllm_timeout_s: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
        observer=None,
        fault_token: str | None = None,
    ):
        self._fault_token = fault_token
        self.urls = {"frontier": frontier_url.rstrip("/"), "sllm": sllm_url.rstrip("/")}
        self.timeouts = {"frontier": frontier_timeout_s, "sllm": sllm_timeout_s}
        self._client = httpx.AsyncClient(
            transport=transport,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        # observer(model, outcome, seconds) -> metrics hook
        self._observer = observer or (lambda *_: None)

    async def _call(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
        timeout = self.timeouts[model]
        t0 = time.perf_counter()
        try:
            resp = await asyncio.wait_for(
                self._client.post(
                    f"{self.urls[model]}/generate",
                    json={"prompt": prompt, "max_tokens": max_tokens},
                    headers={"X-Request-ID": request_id},
                    timeout=httpx.Timeout(timeout, connect=min(timeout, 1.0)),
                ),
                timeout=timeout,
            )
        except (asyncio.TimeoutError, httpx.TimeoutException):
            self._observer(model, "timeout", time.perf_counter() - t0)
            raise _Retryable("timeout") from None
        except httpx.TransportError as exc:
            self._observer(model, "connect_error", time.perf_counter() - t0)
            raise _Retryable(type(exc).__name__) from None
        elapsed = time.perf_counter() - t0
        if resp.status_code != 200:  # 503 (spec) and any other 5xx/unexpected status
            self._observer(model, f"http_{resp.status_code}", elapsed)
            raise _Retryable(f"http_{resp.status_code}")
        try:
            data = resp.json()
            result = UpstreamResult(
                model_used=model,
                upstream_name=str(data.get("model", f"mock-{model}")),
                completion=str(data["completion"]),
                prompt_tokens=int(data["prompt_tokens"]),
                completion_tokens=int(data["completion_tokens"]),
                fallback=False,
                latency_s=elapsed,
            )
        except (ValueError, KeyError, TypeError):
            self._observer(model, "bad_response", elapsed)
            raise _Retryable("bad_response") from None
        self._observer(model, "ok", elapsed)
        return result

    async def complete(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
        attempts: list[str] = []
        try:
            return await self._call(model, prompt, max_tokens, request_id)
        except _Retryable as exc:
            attempts.append(f"{model}:{exc}")
            if model != "frontier":
                raise UpstreamFailed("sllm failed", attempts) from None
            primary_reason = str(exc)
        log.warning("frontier failed (%s) -> single fallback to sllm rid=%s", primary_reason, request_id)
        try:
            result = await self._call("sllm", prompt, max_tokens, request_id)
        except _Retryable as exc:
            attempts.append(f"sllm:{exc}")
            raise UpstreamFailed("frontier and sllm failed", attempts) from None
        result.fallback = True
        result.fallback_reason = primary_reason
        return result

    async def set_fault(self, target: str, payload: dict) -> dict:
        headers = {"X-Fault-Token": self._fault_token} if self._fault_token else {}
        resp = await self._client.post(
            f"{self.urls[target]}/admin/fault", json=payload, headers=headers, timeout=3.0
        )
        resp.raise_for_status()
        return resp.json()

    async def aclose(self) -> None:
        await self._client.aclose()
