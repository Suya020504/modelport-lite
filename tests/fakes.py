"""Redis test double.

Uses `fakeredis` when installed (tests/requirements.txt). If it is missing — e.g. a CI job
that only installs app/*/requirements.txt + pytest — a tiny in-repo fallback with the same
surface (FakeServer.connected, get/setex/keys/dbsize/ping/close) keeps the suite runnable.
"""

from __future__ import annotations

import fnmatch
import threading
import time

try:  # pragma: no cover - exercised implicitly
    import fakeredis

    FakeServer = fakeredis.FakeServer
    FakeRedis = fakeredis.FakeRedis
except ImportError:  # pragma: no cover
    import redis

    class FakeServer:  # type: ignore[no-redef]
        def __init__(self):
            self.data: dict[bytes, tuple[bytes, float | None]] = {}
            self.lock = threading.Lock()
            self.connected = True

    class FakeRedis:  # type: ignore[no-redef]
        def __init__(self, server: FakeServer | None = None):
            self._s = server or FakeServer()

        def _check(self):
            if not self._s.connected:
                raise redis.ConnectionError("FakeRedis: server disconnected")

        @staticmethod
        def _b(v) -> bytes:
            return v if isinstance(v, bytes) else str(v).encode("utf-8")

        def _live(self):
            now = time.monotonic()
            for k in [k for k, (_, exp) in self._s.data.items() if exp is not None and exp <= now]:
                del self._s.data[k]

        def get(self, key):
            self._check()
            with self._s.lock:
                self._live()
                item = self._s.data.get(self._b(key))
                return item[0] if item else None

        def setex(self, key, ttl, value):
            self._check()
            with self._s.lock:
                self._s.data[self._b(key)] = (self._b(value), time.monotonic() + int(ttl))
            return True

        def keys(self, pattern="*"):
            self._check()
            with self._s.lock:
                self._live()
                return [k for k in self._s.data if fnmatch.fnmatchcase(k.decode(), pattern)]

        def dbsize(self):
            return len(self.keys("*"))

        def ping(self):
            self._check()
            return True

        def close(self):
            pass
