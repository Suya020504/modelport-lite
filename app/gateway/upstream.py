"""Step 5 — Multi-vendor upstream LLM adapter with single automatic failover.

Benchmarked against LiteLLM / Portkey provider-adapter patterns while keeping
the gateway hot path ultra-slim (direct httpx.AsyncClient, zero heavy proxy overhead).

Modes:
* ``upstream_mode="mock"`` (default — 0 API keys, 100% deterministic CI/k6/S1):
    frontier -> mock-frontier (:8001)  |  sllm -> mock-sllm (:8002)
* ``upstream_mode="live"`` (real multi-vendor AI failover via untracked local `.env`):
    frontier -> OpenAI-compatible `/chat/completions` (OpenAI gpt-6.2-sol / Ollama / vLLM)
    sllm     -> Anthropic Messages API `/v1/messages` (Claude claude-haiku-5-5)
    On OpenAI 5xx / timeout / injected S1 fault -> single automatic cross-vendor
    failover to Anthropic Claude (`X-ModelPort-Fallback: true`)!

The deadline is enforced twice: by httpx timeout and asyncio.wait_for.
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
    upstream_name: str  # e.g. "mock-frontier" | "gpt-6.2-sol" | "claude-haiku-5-5"
    completion: str
    prompt_tokens: int
    completion_tokens: int
    fallback: bool
    latency_s: float
    fallback_reason: str | None = None
    provider: str = "mock"
    estimated_usage: bool = False
    cached_input_tokens: int = 0
    cache_created_tokens: int = 0
    cache_hour_tokens: int = 0


def _tokens(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 2_147_483_647:
        raise ValueError("invalid usage count")
    return value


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
        *,
        upstream_mode: str = "mock",
        openai_api_key: str | None = None,
        openai_base_url: str = "https://api.openai.com/v1",
        openai_model: str = "gpt-6.2-sol",
        anthropic_api_key: str | None = None,
        anthropic_base_url: str = "https://api.anthropic.com",
        anthropic_model: str = "claude-haiku-5-5",
    ):
        self._fault_token = fault_token
        self.upstream_mode = upstream_mode
        self.urls = {"frontier": frontier_url.rstrip("/"), "sllm": sllm_url.rstrip("/")}
        self.timeouts = {"frontier": frontier_timeout_s, "sllm": sllm_timeout_s}
        self._openai_api_key = openai_api_key
        self._openai_base_url = openai_base_url.rstrip("/")
        self._openai_model = openai_model
        self._anthropic_api_key = anthropic_api_key
        self._anthropic_base_url = anthropic_base_url.rstrip("/")
        self._anthropic_model = anthropic_model
        # In-memory fault injection state for live mode S1 drills (never touches vendor servers)
        self._live_fault_503: dict[str, bool] = {"frontier": False, "sllm": False}

        self._client = httpx.AsyncClient(
            transport=transport,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        # observer(model, outcome, seconds) -> metrics hook
        self._observer = observer or (lambda *_: None)

    def _uses_live_provider(self, model: str) -> str | None:
        if self.upstream_mode != "live":
            return None
        if model == "frontier" and self._openai_api_key:
            return "openai"
        if model == "sllm" and self._anthropic_api_key:
            return "anthropic"
        # Graceful fallback if only one vendor key is present
        if model == "frontier" and self._anthropic_api_key:
            return "anthropic"
        if model == "sllm" and self._openai_api_key:
            return "openai"
        return None

    async def _call_openai(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
        timeout = self.timeouts[model]
        t0 = time.perf_counter()
        if self._live_fault_503.get(model):
            self._observer(model, "http_503", 0.001)
            raise _Retryable("http_503")
        is_reasoning_series = self._openai_model.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))
        body: dict = {
            "model": self._openai_model,
            "messages": [
                {
                    "role": "system",
                    "content": "당신은 기업용 AI 게이트웨이 Suya AI Desk에 연결된 친절하고 간결한 업무 어시스턴트입니다. 한국어로 핵심만 명확히 답하세요.",
                },
                {"role": "user", "content": prompt},
            ],
        }
        if is_reasoning_series:
            body["max_completion_tokens"] = max(max_tokens, 1024)
            body["reasoning_effort"] = "low"
        else:
            body["max_tokens"] = max_tokens
        try:
            resp = await asyncio.wait_for(
                self._client.post(
                    f"{self._openai_base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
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
        if resp.status_code != 200:
            self._observer(model, f"http_{resp.status_code}", elapsed)
            raise _Retryable(f"http_{resp.status_code}")
        try:
            data = resp.json()
            text = str(data["choices"][0]["message"]["content"] or "").strip()
            if not text:
                raise ValueError("empty openai completion")
            usage = data.get("usage") or {}
            if not isinstance(usage, dict):
                raise ValueError("invalid usage")
            estimated = usage.get("prompt_tokens") is None or usage.get("completion_tokens") is None
            details = usage.get("prompt_tokens_details") or {}
            if not isinstance(details, dict):
                raise ValueError("invalid token breakdown")
            cached = _tokens(details.get("cached_tokens") or 0)
            p_tok = _tokens(usage["prompt_tokens"]) if usage.get("prompt_tokens") is not None else max(cached, 1, len(prompt) // 4)
            c_tok = _tokens(usage["completion_tokens"]) if usage.get("completion_tokens") is not None else max(1, len(text) // 4)
            if cached > p_tok:
                raise ValueError("cached input exceeds total")
            model_id = str(data.get("model") or self._openai_model)
            result = UpstreamResult(
                provider="openai", estimated_usage=estimated, cached_input_tokens=cached,
                model_used=model,
                upstream_name=model_id,
                completion=text,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                fallback=False,
                latency_s=elapsed,
            )
        except (ValueError, KeyError, IndexError, TypeError):
            self._observer(model, "bad_response", elapsed)
            raise _Retryable("bad_response") from None
        self._observer(model, "ok", elapsed)
        return result

    async def _call_anthropic(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
        timeout = self.timeouts[model]
        t0 = time.perf_counter()
        if self._live_fault_503.get(model):
            self._observer(model, "http_503", 0.001)
            raise _Retryable("http_503")
        try:
            resp = await asyncio.wait_for(
                self._client.post(
                    f"{self._anthropic_base_url}/v1/messages",
                    headers={
                        "x-api-key": str(self._anthropic_api_key),
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self._anthropic_model,
                        "max_tokens": max(max_tokens, 512),
                        "thinking": {"type": "disabled"},
                        "system": "당신은 기업용 AI 게이트웨이 Suya AI Desk의 경량 백업(sLLM) 어시스턴트입니다. 한국어로 간결하고 정확하게 핵심만 답하세요.",
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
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
        if resp.status_code != 200:
            self._observer(model, f"http_{resp.status_code}", elapsed)
            raise _Retryable(f"http_{resp.status_code}")
        try:
            data = resp.json()
            blocks = data.get("content") or []
            parts = [str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            text = "\n".join(p for p in parts if p).strip()
            if not text:
                raise ValueError("empty anthropic completion")
            usage = data.get("usage") or {}
            if not isinstance(usage, dict):
                raise ValueError("invalid usage")
            estimated = usage.get("input_tokens") is None or usage.get("output_tokens") is None
            cached = _tokens(usage.get("cache_read_input_tokens") or 0)
            created = _tokens(usage.get("cache_creation_input_tokens") or 0)
            creation = usage.get("cache_creation") or {}
            if not isinstance(creation, dict):
                raise ValueError("invalid cache breakdown")
            hour = _tokens(creation.get("ephemeral_1h_input_tokens") or 0)
            detailed_created = hour + _tokens(creation.get("ephemeral_5m_input_tokens") or 0)
            if not created:
                created = detailed_created
            if detailed_created > created:
                raise ValueError("invalid cache write total")
            # Anthropic reports new input separately; OpenAI already includes cached input.
            uncached = _tokens(usage["input_tokens"]) if usage.get("input_tokens") is not None else max(1, len(prompt) // 4)
            p_tok = _tokens(uncached + cached + created)
            c_tok = _tokens(usage["output_tokens"]) if usage.get("output_tokens") is not None else max(1, len(text) // 4)
            model_id = str(data.get("model") or self._anthropic_model)
            result = UpstreamResult(
                provider="anthropic", estimated_usage=estimated, cached_input_tokens=cached,
                cache_created_tokens=created, cache_hour_tokens=hour,
                model_used=model,
                upstream_name=model_id,
                completion=text,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                fallback=False,
                latency_s=elapsed,
            )
        except (ValueError, KeyError, IndexError, TypeError):
            self._observer(model, "bad_response", elapsed)
            raise _Retryable("bad_response") from None
        self._observer(model, "ok", elapsed)
        return result

    async def _call_mock(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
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
        if resp.status_code != 200:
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

    async def _call(self, model: str, prompt: str, max_tokens: int, request_id: str) -> UpstreamResult:
        provider = self._uses_live_provider(model)
        if provider == "openai":
            return await self._call_openai(model, prompt, max_tokens, request_id)
        if provider == "anthropic":
            return await self._call_anthropic(model, prompt, max_tokens, request_id)
        return await self._call_mock(model, prompt, max_tokens, request_id)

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

    def fault_status(self) -> dict[str, bool]:
        return dict(self._live_fault_503)

    async def set_fault(self, target: str, payload: dict) -> dict:
        if self._uses_live_provider(target) is not None:
            if "force_503" in payload:
                self._live_fault_503[target] = bool(payload["force_503"])
            return {
                "mode": "live",
                "target": target,
                "force_503": self._live_fault_503.get(target, False),
            }
        headers = {"X-Fault-Token": self._fault_token} if self._fault_token else {}
        resp = await self._client.post(f"{self.urls[target]}/admin/fault", json=payload, headers=headers, timeout=2.0)
        resp.raise_for_status()
        data = resp.json()
        # Authoritative source is the upstream response payload, never the unverified request payload
        if isinstance(data, dict) and "force_503" in data:
            self._live_fault_503[target] = bool(data["force_503"])
        return data

    async def aclose(self) -> None:
        await self._client.aclose()
