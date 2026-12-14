"""Circuit breaker and retry-with-backoff used around every external dependency."""
import logging
import random
import threading
import time
from collections.abc import Callable
from typing import TypeVar

log = logging.getLogger("resilience")
T = TypeVar("T")


class CircuitOpenError(RuntimeError):
    pass


class CircuitBreaker:
    """closed -> open after `threshold` consecutive failures -> half-open after `reset_s`."""

    def __init__(self, name: str, threshold: int = 4, reset_s: float = 30.0):
        self.name, self.threshold, self.reset_s = name, threshold, reset_s
        self._fails = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            return "half-open" if time.monotonic() - self._opened_at >= self.reset_s else "open"

    def call(self, fn: Callable[[], T]) -> T:
        if self.state == "open":
            raise CircuitOpenError(f"{self.name} circuit is open")
        try:
            out = fn()
        except Exception:
            with self._lock:
                self._fails += 1
                if self._fails >= self.threshold:
                    if self._opened_at is None:
                        log.warning("circuit opened: %s", self.name)
                    self._opened_at = time.monotonic()
            raise
        with self._lock:
            self._fails, self._opened_at = 0, None
        return out


def retry(fn: Callable[[], T], attempts: int = 3, base_s: float = 0.2, retry_on: tuple = (Exception,)) -> T:
    """Exponential backoff with jitter. The last error is re-raised."""
    for i in range(attempts):
        try:
            return fn()
        except retry_on as exc:
            if i == attempts - 1 or isinstance(exc, CircuitOpenError):
                raise
            time.sleep(base_s * (2**i) + random.uniform(0, base_s))
    raise RuntimeError("unreachable")
