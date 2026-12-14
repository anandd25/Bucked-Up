"""Groq LLM gateway: primary model, then fallback model, behind a circuit breaker.

The LLM is only used to (1) parse intent, (2) validate low-confidence categories and (3) explain
results in words. It never computes numbers; callers pass it verified figures to quote.
"""
import json
import logging
import re
from typing import Any, Protocol

from app.core.resilience import CircuitBreaker, CircuitOpenError, retry

log = logging.getLogger("llm")


class LLMUnavailable(RuntimeError):
    pass


class LLM(Protocol):
    available: bool

    def complete(self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 600) -> str: ...


class NullLLM:
    """Used when no Groq key is configured: callers fall back to deterministic logic."""

    available = False

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        raise LLMUnavailable("LLM disabled")


class GroqLLM:
    available = True

    def __init__(self, api_key: str, model: str, fallback_model: str, timeout_s: float = 20.0) -> None:
        from groq import Groq

        self.client = Groq(api_key=api_key, timeout=timeout_s, max_retries=0)
        self.models = [m for m in (model, fallback_model) if m]
        self.breaker = CircuitBreaker("groq", threshold=4, reset_s=30)

    def _one(self, model: str, system: str, user: str, json_mode: bool, max_tokens: int) -> str:
        kwargs: dict[str, Any] = dict(
            model=model, temperature=0.1, max_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        out = self.client.chat.completions.create(**kwargs)
        return (out.choices[0].message.content or "").strip()

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        last: Exception | None = None
        for model in self.models:
            try:
                return retry(lambda m=model: self.breaker.call(lambda: self._one(m, system, user, json_mode, max_tokens)),
                             attempts=2, base_s=0.3)
            except CircuitOpenError as exc:
                last = exc
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("llm model %s failed: %s", model, type(exc).__name__)
                last = exc
        raise LLMUnavailable(str(last))


def parse_json(text: str) -> dict:
    """Tolerant JSON extraction: strips code fences and trailing prose. Raises ValueError if unusable."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object")
    obj = json.loads(t[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    return obj
