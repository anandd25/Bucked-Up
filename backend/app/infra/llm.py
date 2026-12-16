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


NOT_CONFIGURED = "Groq is not configured on the server (GROQ_API_KEY is empty), so the copilot is using rule-based mode."


def describe_error(exc: Exception) -> str:
    """A short, user-safe explanation of a Groq failure. Never includes keys or request content."""
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    name = type(exc).__name__
    detail = ""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        detail = str(err.get("message", "")) if isinstance(err, dict) else str(err)
    detail = re.sub(r"gsk_[A-Za-z0-9]+", "gsk_***", detail)[:140]
    if isinstance(exc, CircuitOpenError):
        return "Groq failed several times in a row, so it is paused for about 30 seconds."
    if status == 401 or name == "AuthenticationError":
        return "Groq rejected the API key (401). Check GROQ_API_KEY on the server."
    if status == 403 or name == "PermissionDeniedError":
        return "Groq refused access (403). The key may lack access to this model or the account is restricted."
    if status == 429 or name == "RateLimitError":
        return "Groq rate limit or quota reached (429). It will work again after the limit resets."
    if status == 404 or name == "NotFoundError" or "decommission" in detail.lower():
        return "Groq model not found or retired. Check GROQ_MODEL and GROQ_FALLBACK_MODEL." + (f" ({detail})" if detail else "")
    if status == 400 or name == "BadRequestError":
        return "Groq rejected the request (400)." + (f" {detail}" if detail else "")
    if name in ("APITimeoutError", "Timeout", "ReadTimeout", "TimeoutException"):
        return "Groq timed out. It may be slow right now."
    if name in ("APIConnectionError", "ConnectError", "ConnectionError"):
        return "Can't reach Groq from the server (network error)."
    if status and int(status) >= 500:
        return f"Groq is having problems on its side ({status})."
    return f"Groq call failed ({name})."


class NullLLM:
    """Used when no Groq key is configured: callers fall back to deterministic logic."""

    available = False
    supports_tools = False
    error_count = 0
    last_error: str | None = NOT_CONFIGURED

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        raise LLMUnavailable("LLM disabled")

    def status(self) -> dict:
        return {"configured": False, "ok": False, "issue": NOT_CONFIGURED}


class GroqLLM:
    available = True
    supports_tools = True  # OpenAI-style function calling (supported by openai/gpt-oss-120b and the llama models used as fallback)

    def __init__(self, api_key: str, model: str, fallback_model: str, timeout_s: float = 20.0) -> None:
        from groq import Groq

        self.client = Groq(api_key=api_key, timeout=timeout_s, max_retries=0)
        self.models = [m for m in (model, fallback_model) if m]
        self.breaker = CircuitBreaker("groq", threshold=4, reset_s=30)
        # Health for the UI: the last failure (cleared by the next success) and a counter so callers can tell
        # whether a failure happened during their own request.
        self.error_count = 0
        self.last_error: str | None = None

    def status(self) -> dict:
        return {"configured": True, "ok": self.last_error is None, "issue": self.last_error}

    @staticmethod
    def _tuned(model: str, max_tokens: int) -> dict[str, Any]:
        """Per-model settings. gpt-oss models think before answering and the thinking counts against the token limit, so
        without headroom a short reply can come back empty. Low effort keeps replies fast; the extra tokens cover the thinking."""
        if "gpt-oss" in model:
            return {"max_tokens": max_tokens + 800, "reasoning_effort": "low"}
        return {"max_tokens": max_tokens}

    def _one(self, model: str, system: str, user: str, json_mode: bool, max_tokens: int) -> str:
        kwargs: dict[str, Any] = dict(
            model=model, temperature=0.1, **self._tuned(model, max_tokens),
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        out = self.client.chat.completions.create(**kwargs)
        return (out.choices[0].message.content or "").strip()

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        return self._with_fallback(lambda m: self._one(m, system, user, json_mode, max_tokens))

    def chat_tools(self, messages: list[dict], tools: list[dict] | None = None, *, max_tokens: int = 700) -> dict:
        """One orchestration turn. Returns {"content": str, "tool_calls": [{"id", "name", "arguments"}]}."""
        return self._with_fallback(lambda m: self._tools_one(m, messages, tools, max_tokens))

    def _tools_one(self, model: str, messages: list[dict], tools: list[dict] | None, max_tokens: int) -> dict:
        kwargs: dict[str, Any] = dict(model=model, temperature=0.1, messages=messages, **self._tuned(model, max_tokens))
        if tools:
            kwargs.update(tools=tools, tool_choice="auto")
        msg = self.client.chat.completions.create(**kwargs).choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "arguments": c.function.arguments or "{}"} for c in (msg.tool_calls or [])]
        return {"content": (msg.content or "").strip(), "tool_calls": calls}

    def _with_fallback(self, call):
        last: Exception | None = None
        for model in self.models:
            try:
                out = retry(lambda m=model: self.breaker.call(lambda: call(m)), attempts=2, base_s=0.3)
                self.last_error = None
                return out
            except CircuitOpenError as exc:
                last = exc
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("llm model %s failed: %s", model, type(exc).__name__)
                last = exc
        self.error_count += 1
        self.last_error = describe_error(last) if last else "Groq call failed."
        raise LLMUnavailable(self.last_error)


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
