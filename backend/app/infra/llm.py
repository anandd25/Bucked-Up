"""LLM gateway: Groq first, Gemini as the fallback, each behind its own circuit breaker.

The LLM is only used to (1) parse intent, (2) validate low-confidence categories, (3) plan tool calls and (4) explain
results in words. It never computes numbers; callers pass it verified figures to quote.

Every provider offers the same two methods, so callers don't care which one answers:
  complete(system, user, json_mode=, max_tokens=) -> str
  chat_tools(messages, tools, max_tokens=)        -> {"content": str, "tool_calls": [{"id", "name", "arguments"}]}
Messages and tool specs use the OpenAI-style shape; the Gemini adapter translates them to Interactions API steps.
"""
import json
import logging
import re
import uuid
from collections import OrderedDict
from typing import Any, Protocol

import httpx

from app.core.resilience import CircuitBreaker, CircuitOpenError, retry

log = logging.getLogger("llm")


class LLMUnavailable(RuntimeError):
    pass


class LLM(Protocol):
    available: bool

    def complete(self, system: str, user: str, *, json_mode: bool = False, max_tokens: int = 600) -> str: ...


NOT_CONFIGURED = "No AI model is configured on the server (GROQ_API_KEY and GEMINI_API_KEY are empty), so the copilot can't answer."
_ENV = {"Groq": ("GROQ_API_KEY", "GROQ_MODEL and GROQ_FALLBACK_MODEL"), "Gemini": ("GEMINI_API_KEY", "GEMINI_MODEL and GEMINI_FALLBACK_MODEL")}
_SECRET_RE = re.compile(r"(?:gsk_|AIza|AQ\.)[A-Za-z0-9_.\-]+")


def describe_error(exc: Exception, provider: str = "Groq") -> str:
    """A short, user-safe explanation of a provider failure. Never includes keys or request content."""
    key_var, model_vars = _ENV.get(provider, ("the API key", "the model settings"))
    resp = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(resp, "status_code", None)
    name = type(exc).__name__
    detail = ""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        detail = str(err.get("message", "")) if isinstance(err, dict) else str(err)
    if not detail and resp is not None:
        try:
            j = resp.json()
            err = j.get("error", j) if isinstance(j, dict) else {}
            detail = str(err.get("message", "")) if isinstance(err, dict) else ""
        except Exception:  # noqa: BLE001 - an error body that isn't JSON is fine
            detail = ""
    detail = _SECRET_RE.sub("***", detail)[:140]
    low = detail.lower()
    if isinstance(exc, CircuitOpenError):
        return f"{provider} failed several times in a row, so it is paused for about 30 seconds."
    if status == 401 or name == "AuthenticationError" or ("api key" in low and any(w in low for w in ("invalid", "expired", "not valid"))):
        return f"{provider} rejected the API key{f' ({status})' if status else ''}. Check {key_var} on the server."
    if status == 403 or name == "PermissionDeniedError":
        return f"{provider} refused access (403). The key may lack access to this model, or the account or region is restricted."
    if status == 429 or name == "RateLimitError":
        return f"{provider} rate limit or quota reached (429). It will work again after the limit resets."
    if status == 404 or name == "NotFoundError" or "decommission" in low:
        return f"{provider} model not found or retired. Check {model_vars}." + (f" ({detail})" if detail else "")
    if status == 400 or name == "BadRequestError":
        return f"{provider} rejected the request (400)." + (f" {detail}" if detail else "")
    if name in ("APITimeoutError", "Timeout", "ReadTimeout", "TimeoutException", "ConnectTimeout"):
        return f"{provider} timed out. It may be slow right now."
    if name in ("APIConnectionError", "ConnectError", "ConnectionError", "NetworkError", "RemoteProtocolError"):
        return f"Can't reach {provider} from the server (network error)."
    if status and int(status) >= 500:
        return f"{provider} is having problems on its side ({status})."
    return f"{provider} call failed ({name})."


class NullLLM:
    """Used when no provider is configured: callers fall back to deterministic logic."""

    available = False
    supports_tools = False
    label = "none"
    error_count = 0
    last_error: str | None = NOT_CONFIGURED

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        raise LLMUnavailable("LLM disabled")

    def status(self) -> dict:
        return {"configured": False, "ok": False, "issue": NOT_CONFIGURED, "recovered": False, "providers": []}


class _Gateway:
    """Shared behaviour: try each model in order, behind a circuit breaker, and remember the last failure for the UI."""

    provider = "LLM"
    retry_on: tuple = (Exception,)
    available = True

    def _init_gateway(self, models: list[str]) -> None:
        self.models = [m for m in models if m]
        self.breaker = CircuitBreaker(self.provider.lower(), threshold=4, reset_s=30)
        self.error_count = 0  # lets callers tell whether a failure happened during their own request
        self.last_error: str | None = None

    def status(self) -> dict:
        return {"configured": True, "ok": self.last_error is None, "issue": self.last_error, "recovered": False, "providers": [self.provider]}

    def _with_fallback(self, call):
        last: Exception | None = None
        for model in self.models:
            try:
                out = retry(lambda m=model: self.breaker.call(lambda: call(m)), attempts=2, base_s=0.3, retry_on=self.retry_on)
                self.last_error = None
                return out
            except CircuitOpenError as exc:
                last = exc
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("%s model %s failed: %s", self.provider, model, type(exc).__name__)
                last = exc
        self.error_count += 1
        self.last_error = describe_error(last, self.provider) if last else f"{self.provider} call failed."
        raise LLMUnavailable(self.last_error)


class GroqLLM(_Gateway):
    provider = "Groq"
    supports_tools = True  # OpenAI-style function calling (supported by openai/gpt-oss-120b and the llama models used as fallback)
    label = "groq"

    def __init__(self, api_key: str, model: str, fallback_model: str, timeout_s: float = 20.0) -> None:
        from groq import Groq

        self.client = Groq(api_key=api_key, timeout=timeout_s, max_retries=0)
        self._init_gateway([model, fallback_model])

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


# ====================================================================== Gemini (Interactions API)
class _Transient(httpx.HTTPStatusError):
    """429 and 5xx: worth one retry. Other 4xx (bad key, bad request) fail immediately."""


_TRANSIENT_CODES = {429, 500, 502, 503, 504}
_SCHEMA_KEEP = ("type", "description", "properties", "required", "items", "enum")


def _loads(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def gemini_schema(node: Any) -> Any:
    """Reduce a JSON schema to the subset Gemini accepts: no titles, defaults, bounds or free-form maps."""
    if isinstance(node, list):
        return [gemini_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    for k in _SCHEMA_KEEP:
        if k not in node:
            continue
        v = node[k]
        if k == "properties" and isinstance(v, dict):
            out[k] = {name: gemini_schema(sub) for name, sub in v.items()}
        elif k == "items":
            out[k] = gemini_schema(v)
        else:
            out[k] = v
    if node.get("format") == "date":
        out["description"] = (out.get("description", "") + " (YYYY-MM-DD)").strip()
    return out


class GeminiLLM(_Gateway):
    """Gemini through the Interactions API (stateless: store=false, full history sent each time)."""

    provider = "Gemini"
    supports_tools = True
    label = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
    retry_on = (httpx.TransportError, _Transient)

    def __init__(self, api_key: str, model: str, fallback_model: str = "", timeout_s: float = 30.0, revision: str = "",
                 client: httpx.Client | None = None) -> None:
        self._http = client or httpx.Client(timeout=httpx.Timeout(timeout_s, connect=5.0))
        self._headers = {"x-goog-api-key": api_key, "Content-Type": "application/json", **({"Api-Revision": revision} if revision else {})}
        self._init_gateway([model, fallback_model])
        # Model steps (thoughts, function calls) must be echoed back exactly as received, so keep them by call id.
        self._raw: OrderedDict[str, list[dict]] = OrderedDict()
        self._last_tools: list[dict] | None = None

    # ---------------------------------------------------------------- transport
    def _post(self, model: str, body: dict) -> dict:
        body = {**body, "model": model}
        for _ in range(2):
            r = self._http.post(self.URL, headers=self._headers, json=body)
            if r.status_code == 400 and "thinking" in r.text.lower() and "thinking_level" in body.get("generation_config", {}):
                gc = {k: v for k, v in body["generation_config"].items() if k != "thinking_level"}
                body = {**body, "generation_config": gc}  # this model has no thinking levels: retry once without
                continue
            break
        if r.status_code in _TRANSIENT_CODES:
            raise _Transient(f"HTTP {r.status_code}", request=r.request, response=r)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def _gen(max_tokens: int, **extra: Any) -> dict[str, Any]:
        # thinking tokens count toward the output limit, so leave headroom (same reason as gpt-oss on Groq)
        return {"max_output_tokens": max_tokens + 800, "thinking_level": "low", **extra}

    @staticmethod
    def _text(data: dict) -> str:
        parts = [c.get("text", "") for s in data.get("steps") or [] if s.get("type") == "model_output"
                 for c in s.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
        return "".join(parts).strip()

    # ---------------------------------------------------------------- public API
    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        body: dict[str, Any] = {"input": [{"type": "user_input", "content": user}], "system_instruction": system, "store": False,
                                "generation_config": self._gen(max_tokens)}
        if json_mode:
            body["response_format"] = {"type": "text", "mime_type": "application/json"}
        return self._text(self._with_fallback(lambda m: self._post(m, body)))

    def chat_tools(self, messages: list[dict], tools: list[dict] | None = None, *, max_tokens: int = 700) -> dict:
        system, steps = self._to_steps(messages)
        body: dict[str, Any] = {"input": steps, "store": False, "generation_config": self._gen(max_tokens)}
        if system:
            body["system_instruction"] = system
        if tools:
            self._last_tools = self._declarations(tools)
            body["tools"] = self._last_tools
        elif self._last_tools and any(s.get("type") == "function_call" for s in steps):
            # history mentions function calls, so the tools must still be declared; just forbid new calls
            body["tools"] = self._last_tools
            body["generation_config"]["tool_choice"] = "none"
        data = self._with_fallback(lambda m: self._post(m, body))
        out_steps = data.get("steps") or []
        calls = [{"id": s.get("id") or f"gemini_{uuid.uuid4().hex[:12]}", "name": s.get("name", ""), "arguments": json.dumps(s.get("arguments") or {})}
                 for s in out_steps if s.get("type") == "function_call"]
        for c in calls:
            self._raw[c["id"]] = out_steps
        while len(self._raw) > 256:
            self._raw.popitem(last=False)
        return {"content": self._text(data), "tool_calls": calls}

    # ---------------------------------------------------------------- translation
    @staticmethod
    def _declarations(tools: list[dict]) -> list[dict]:
        out = []
        for t in tools:
            fn = t.get("function", t)
            out.append({"type": "function", "name": fn["name"], "description": fn.get("description", ""),
                        "parameters": gemini_schema(fn.get("parameters") or {"type": "object", "properties": {}})})
        return out

    def _to_steps(self, messages: list[dict]) -> tuple[str, list[dict]]:
        """OpenAI-style messages -> Interactions steps.

        Gemini only accepts function calls that carry its own signed thought_signature, so a tool exchange is replayed as real
        function_call / function_result steps only when Gemini made it (we kept its exact steps). A tool exchange made by another
        provider (Groq answered the earlier rounds, then failed) is passed as plain text instead: the model still sees what was
        called and what came back, without a call it would reject.
        """
        system, steps, names = [], [], {}
        plain: set[str] = set()  # call ids whose exchange is replayed as text
        flat_user: dict | None = None  # the user_input step collecting consecutive plain tool results
        for m in messages:
            role, content = m.get("role"), m.get("content")
            if role != "tool":
                flat_user = None
            if role == "system":
                system.append(str(content or ""))
            elif role == "user":
                steps.append({"type": "user_input", "content": str(content or "")})
            elif role == "assistant":
                calls = m.get("tool_calls") or []
                for c in calls:
                    names[c["id"]] = c["function"]["name"]
                if calls:
                    raw = next((self._raw[c["id"]] for c in calls if c["id"] in self._raw), None)
                    if raw:  # exactly what Gemini returned, thought signatures included
                        steps.extend(raw)
                        continue
                    plain.update(c["id"] for c in calls)
                    said = "\n".join(filter(None, [str(content or "").strip(), *(
                        f"[Called tool {c['function']['name']} with {json.dumps(_loads(c['function'].get('arguments')))}]" for c in calls)]))
                    steps.append({"type": "model_output", "content": [{"type": "text", "text": said}]})
                elif content:
                    steps.append({"type": "model_output", "content": [{"type": "text", "text": str(content)}]})
            elif role == "tool":
                cid = m.get("tool_call_id", "")
                if cid in plain:
                    line = f"[Result of tool {names.get(cid, 'tool')}]: {content or ''}"
                    if flat_user is None:
                        flat_user = {"type": "user_input", "content": line}
                        steps.append(flat_user)
                    else:
                        flat_user["content"] += "\n" + line
                else:
                    steps.append({"type": "function_result", "name": names.get(cid, "tool"), "call_id": cid,
                                  "result": [{"type": "text", "text": str(content or "")}]})
        return "\n\n".join(s for s in system if s), steps


# ====================================================================== provider chain
class FallbackLLM:
    """Tries each provider in order (Groq, then Gemini). Remembers failures so the chat can say what went wrong,
    even when a later provider still answered."""

    available = True

    def __init__(self, providers: list[tuple[str, Any]]) -> None:
        self.providers = providers
        self.supports_tools = any(getattr(p, "supports_tools", False) for _, p in providers)
        self.label = "+".join(n.lower() for n, _ in providers)
        self.error_count = 0
        self.last_error: str | None = None
        self.recovered = False

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        return self._run(lambda p: p.complete(system, user, json_mode=json_mode, max_tokens=max_tokens), need_tools=False)

    def chat_tools(self, messages: list[dict], tools: list[dict] | None = None, *, max_tokens: int = 700) -> dict:
        return self._run(lambda p: p.chat_tools(messages, tools, max_tokens=max_tokens), need_tools=True)

    def _run(self, call, need_tools: bool):
        failures: list[str] = []
        for name, p in self.providers:
            if need_tools and not getattr(p, "supports_tools", False):
                continue
            try:
                out = call(p)
            except LLMUnavailable as exc:
                failures.append(str(exc))
                self.error_count += 1
                continue
            if failures:
                self.last_error, self.recovered = " ".join(failures) + f" {name} answered instead.", True
            else:
                self.last_error, self.recovered = None, False
            return out
        self.last_error, self.recovered = (" ".join(failures) or "No AI model is available."), False
        raise LLMUnavailable(self.last_error)

    def status(self) -> dict:
        return {"configured": True, "ok": self.last_error is None, "issue": self.last_error, "recovered": self.recovered,
                "providers": [n for n, _ in self.providers]}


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
