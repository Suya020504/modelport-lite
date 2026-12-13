"""Small client for two preconfigured, trusted HTTPS entries to the same gateway.

The caller supplies the two verified TLS clients (typically ports 443 and 8443).
Do not follow redirects or replay a request that might already have been processed.
"""
from __future__ import annotations

import ssl
import threading
import time
from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class Delivery:
    entry: int
    attempts: tuple[int, ...]
    response: httpx.Response


def send_chat(first: httpx.Client, second: httpx.Client, *, team_key: str, prompt: str,
              model: str = "frontier", request_id: str | None = None) -> Delivery:
    """Retry once only when the TCP/TLS connection could not be established.

    A certificate validation failure is not a routing signal. A read/write timeout,
    an HTTP error or loss after sending is returned to the caller without a retry.
    """
    if (first.base_url.scheme != "https" or second.base_url.scheme != "https"
            or not first.base_url.host or first.base_url.host != second.base_url.host
            or first.base_url.port == second.base_url.port):
        raise ValueError("Use two different HTTPS ports at the same trusted host")
    headers = {"X-API-Key":team_key}
    if request_id:
        headers["Idempotency-Key"] = request_id
    for index, client in enumerate((first, second), 1):
        try:
            response=client.post("/v1/chat/completions", headers=headers, json={"model":model, "prompt":prompt},
                                 follow_redirects=False)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            if index == 2:
                raise
            cause = error
            while cause is not None:
                if isinstance(cause, ssl.SSLError) or "certificate" in str(cause).lower():
                    raise
                cause = cause.__cause__ or cause.__context__
            continue
        return Delivery(index,tuple(range(1,index+1)),response)
    raise RuntimeError("No entry available")


class PreferredEntry:
    """Remember the last reachable HTTPS port for a short cooldown.

    No prompt, user identifier or key is kept between calls. A temporary
    preference never disables the second path if the preferred port fails.
    """

    def __init__(self, first: httpx.Client, second: httpx.Client, *, seconds=60, clock=time.monotonic):
        if not 0 < seconds <= 300:
            raise ValueError("Use a cooldown between 0 and 300 seconds")
        self._clients = (first, second)
        self._clock = clock
        self._seconds = seconds
        self._lock = threading.Lock()
        self._until = 0.0

    def chat(self, *, team_key: str, prompt: str, model: str = "frontier",
             request_id: str | None = None) -> Delivery:
        with self._lock:
            prefer_second = self._clock() < self._until
        order = (2, 1) if prefer_second else (1, 2)
        result = send_chat(self._clients[order[0]-1], self._clients[order[1]-1],
                           team_key=team_key, prompt=prompt, model=model, request_id=request_id)
        target = order[result.entry-1]
        if len(result.attempts) > 1 and result.response.is_success:
            with self._lock:
                self._until = self._clock() + self._seconds if target == 2 else 0.0
        return Delivery(target, tuple(order[i-1] for i in result.attempts), result.response)
