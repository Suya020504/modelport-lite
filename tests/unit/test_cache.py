"""RedisCache unit tests: key isolation, fail-fast outage handling, circuit breaker."""

from __future__ import annotations

import time

import pytest

from app.gateway.cache import CacheUnavailable, RedisCache, cache_key
from app.gateway.config import Settings
from tests.fakes import FakeRedis, FakeServer


def test_cache_key_isolates_dept_model_policy_and_hides_prompt():
    prompt = "분기 보고서 요약"
    k = cache_key("mkt", "frontier", "p1", prompt)
    assert k.startswith("mp:v1:mkt:frontier:p1:") and len(k.rsplit(":", 1)[1]) == 64
    assert prompt not in k
    assert k != cache_key("dev", "frontier", "p1", prompt)
    assert k != cache_key("mkt", "sllm", "p1", prompt)
    assert k != cache_key("mkt", "frontier", "p2", prompt)
    assert k == cache_key("mkt", "frontier", "p1", "  분기   보고서 요약  ")  # normalised


def test_real_redis_client_fails_fast_when_redis_is_down():
    """No redis-py retry storm: an unreachable Redis must cost ~one socket timeout."""
    cache = RedisCache.from_settings(Settings(redis_host="127.0.0.1", redis_port=1, redis_timeout_s=0.25))
    t0 = time.perf_counter()
    with pytest.raises(CacheUnavailable) as exc:
        cache.get("mp:v1:x")
    assert not exc.value.breaker_open
    assert time.perf_counter() - t0 < 2.0
    # breaker is now open: the next call is rejected instantly without touching the network
    t1 = time.perf_counter()
    with pytest.raises(CacheUnavailable) as exc2:
        cache.get("mp:v1:x")
    assert exc2.value.breaker_open and time.perf_counter() - t1 < 0.05
    assert cache.ping() is False


def test_breaker_closes_again_after_recovery():
    now = [0.0]
    server = FakeServer()
    cache = RedisCache(FakeRedis(server=server), breaker_s=5.0, clock=lambda: now[0])
    server.connected = False
    with pytest.raises(CacheUnavailable):
        cache.set("k", {"a": 1}, 60)
    server.connected = True
    with pytest.raises(CacheUnavailable):
        cache.get("k")  # still inside the 5s breaker window
    now[0] = 6.0
    assert cache.get("k") is None  # breaker closed, Redis reachable again
    cache.set("k", {"a": 1}, 60)
    assert cache.get("k") == {"a": 1}
