"""Redis-backed cache, rate limiting, idempotency keys and locks, with an in-memory fallback.

Redis is an optimisation, never a hard dependency: if it is down every call degrades to a
cache miss (or "allowed"), and the failure is logged. Cache keys embed a per-user data version
that is bumped on every write, so one INCR invalidates all of that user's cached results.
"""
import json
import logging
import threading
import time
from contextlib import contextmanager
from typing import Any

from app.core.resilience import CircuitBreaker, CircuitOpenError

log = logging.getLogger("cache")


class MemoryCache:
    def __init__(self) -> None:
        self._d: dict[str, tuple[float | None, Any]] = {}
        self._lock = threading.RLock()

    def _live(self, key: str):
        item = self._d.get(key)
        if item is None:
            return None
        exp, val = item
        if exp is not None and exp < time.monotonic():
            self._d.pop(key, None)
            return None
        return item

    def get_json(self, key: str) -> Any | None:
        with self._lock:
            item = self._live(key)
            return json.loads(item[1]) if item else None

    def set_json(self, key: str, value: Any, ttl: int) -> None:
        with self._lock:
            self._d[key] = (time.monotonic() + ttl, json.dumps(value, default=str))

    def delete(self, key: str) -> None:
        with self._lock:
            self._d.pop(key, None)

    def incr(self, key: str, ttl: int | None = None) -> int:
        with self._lock:
            item = self._live(key)
            n = (int(item[1]) if item else 0) + 1
            exp = item[0] if item else (time.monotonic() + ttl if ttl else None)
            self._d[key] = (exp, str(n))
            return n

    def set_nx(self, key: str, ttl: int, value: str = "1") -> bool:
        with self._lock:
            if self._live(key):
                return False
            self._d[key] = (time.monotonic() + ttl, value)
            return True

    def ping(self) -> bool:
        return True


class RedisCache:
    def __init__(self, url: str) -> None:
        import redis

        self.r = redis.Redis.from_url(url, socket_timeout=1.5, socket_connect_timeout=1.5, decode_responses=True)
        self.breaker = CircuitBreaker("redis", threshold=3, reset_s=10)

    def _safe(self, fn, default):
        try:
            return self.breaker.call(fn)
        except CircuitOpenError:
            return default
        except Exception as exc:  # noqa: BLE001 - cache must never break a request
            log.warning("redis error: %s", type(exc).__name__)
            return default

    def get_json(self, key):
        raw = self._safe(lambda: self.r.get(key), None)
        return json.loads(raw) if raw else None

    def set_json(self, key, value, ttl):
        self._safe(lambda: self.r.set(key, json.dumps(value, default=str), ex=ttl), None)

    def delete(self, key):
        self._safe(lambda: self.r.delete(key), None)

    def incr(self, key, ttl=None):
        def go():
            n = self.r.incr(key)
            if n == 1 and ttl:
                self.r.expire(key, ttl)
            return n
        return self._safe(go, 0)  # 0 => limiter treats as "unknown, allow"

    def set_nx(self, key, ttl, value="1"):
        return bool(self._safe(lambda: self.r.set(key, value, nx=True, ex=ttl), True))

    def ping(self) -> bool:
        return bool(self._safe(lambda: self.r.ping(), False))


class Cache:
    """Facade used by services. Adds per-user versioning, locks and rate limiting on top of a backend."""

    def __init__(self, backend: MemoryCache | RedisCache) -> None:
        self.b = backend
        self.kind = "redis" if isinstance(backend, RedisCache) else "memory"

    # --- versioned per-user cache ---
    def version(self, user_id: str) -> int:
        v = self.b.get_json(f"ver:{user_id}")
        return int(v) if v else 0

    def bump(self, user_id: str) -> None:
        """Invalidate every cached result for this user (called after any data write)."""
        self.b.incr(f"ver:{user_id}")

    def get(self, user_id: str, name: str):
        return self.b.get_json(f"c:{user_id}:{self.version(user_id)}:{name}")

    def put(self, user_id: str, name: str, value: Any, ttl: int = 120) -> None:
        self.b.set_json(f"c:{user_id}:{self.version(user_id)}:{name}", value, ttl)

    # --- generic ---
    def get_raw(self, key: str):
        return self.b.get_json(key)

    def put_raw(self, key: str, value: Any, ttl: int):
        self.b.set_json(key, value, ttl)

    def rate_limit(self, key: str, limit: int, window_s: int = 60) -> bool:
        n = self.b.incr(f"rl:{key}:{int(time.time() // window_s)}", ttl=window_s + 1)
        return n == 0 or n <= limit

    def once(self, key: str, ttl: int = 86400) -> bool:
        """True the first time `key` is seen (idempotency)."""
        return self.b.set_nx(f"idem:{key}", ttl)

    def forget(self, key: str) -> None:
        self.b.delete(f"idem:{key}")

    @contextmanager
    def lock(self, name: str, ttl: int = 10, wait_s: float = 3.0):
        key, deadline = f"lock:{name}", time.monotonic() + wait_s
        while not self.b.set_nx(key, ttl):
            if time.monotonic() > deadline:
                break  # proceed without the lock rather than fail the request
            time.sleep(0.05)
        try:
            yield
        finally:
            self.b.delete(key)

    def ping(self) -> bool:
        return self.b.ping()
