"""Step 3 — Redis exact-match prompt cache with graceful degradation.

Key: mp:v1:{dept_id}:{model}:{policy_ver}:{sha256(normalized_prompt)}
  * tenant isolation  -> dept_id is part of the key
  * model isolation   -> model is part of the key
  * policy isolation  -> bumping POLICY_VER invalidates every cached answer

Only the SHA-256 of the prompt appears in the key and the cached value never
contains the prompt. On Redis connection/timeout errors the caller bypasses
the cache (fail-open for availability). A small circuit breaker avoids
paying the Redis timeout on every request while Redis is down.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
from typing import Any, Callable

log = logging.getLogger("modelport.cache")

_WS = re.compile(r"\s+")


class CacheUnavailable(Exception):
    def __init__(self, reason: str, breaker_open: bool = False):
        super().__init__(reason)
        self.breaker_open = breaker_open


def normalize_prompt(prompt: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", prompt)).strip()


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(normalize_prompt(prompt).encode("utf-8")).hexdigest()


def cache_key(dept_id: str, model: str, policy_ver: str, prompt: str) -> str:
    return f"mp:v1:{dept_id}:{model}:{policy_ver}:{prompt_sha256(prompt)}"


class RedisCache:
    def __init__(self, client: Any, breaker_s: float = 5.0, clock: Callable[[], float] = time.monotonic):
        self._client = client
        self._breaker_s = breaker_s
        self._clock = clock
        self._open_until = 0.0
        self._lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings) -> "RedisCache":
        import redis  # imported lazily so unit tests can inject fakeredis
        from redis.backoff import NoBackoff
        from redis.retry import Retry

        client = redis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password,
            db=settings.redis_db,
            socket_timeout=settings.redis_timeout_s,
            socket_connect_timeout=settings.redis_timeout_s,
            # redis-py >= 6 retries 3x with backoff by default (~7.6s per call while Redis is
            # down). Fail fast instead: the gateway bypasses the cache and the breaker opens.
            retry=Retry(NoBackoff(), 0),
            health_check_interval=0,
        )
        return cls(client, breaker_s=settings.redis_breaker_s)

    # -- circuit breaker -------------------------------------------------
    def _check_breaker(self) -> None:
        if self._clock() < self._open_until:
            raise CacheUnavailable("circuit open", breaker_open=True)

    def _trip(self, exc: Exception) -> CacheUnavailable:
        with self._lock:
            self._open_until = self._clock() + self._breaker_s
        log.warning("redis unavailable, bypassing cache: %s", type(exc).__name__)
        return CacheUnavailable(type(exc).__name__)

    def _reset(self) -> None:
        if self._open_until:
            with self._lock:
                self._open_until = 0.0

    # -- operations -------------------------------------------------------
    def get(self, key: str) -> dict | None:
        self._check_breaker()
        try:
            raw = self._client.get(key)
        except Exception as exc:  # redis.ConnectionError / TimeoutError / OSError
            raise self._trip(exc) from None
        self._reset()
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    def set(self, key: str, value: dict, ttl_s: int) -> None:
        self._check_breaker()
        try:
            self._client.setex(key, ttl_s, json.dumps(value, separators=(",", ":")))
        except Exception as exc:
            raise self._trip(exc) from None
        self._reset()

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
