"""The chat tells the user when Groq is off or failing, with a safe reason."""
from types import SimpleNamespace

import pytest

from app.core.resilience import CircuitOpenError
from app.infra.llm import NOT_CONFIGURED, GroqLLM, LLMUnavailable, describe_error
from conftest import auth

B = "/api/v1"


class HttpErr(Exception):
    def __init__(self, status, message=""):
        super().__init__(message)
        self.status_code = status
        self.body = {"error": {"message": message}}


def test_not_configured_is_reported_on_chat_and_status(client):
    r = client.post(f"{B}/copilot/chat", json={"message": "hi"}, headers=auth()).json()
    assert r["llm"] == {"configured": False, "used": False, "issue": NOT_CONFIGURED, "recovered": False}
    s = client.get(f"{B}/copilot/status", headers=auth()).json()["llm"]
    assert s["configured"] is False and s["issue"] == NOT_CONFIGURED
    assert client.get("/readyz").json()["llm_issue"] == NOT_CONFIGURED


@pytest.mark.parametrize("exc, expect", [
    (HttpErr(401, "Invalid API Key gsk_abc123"), "rejected the API key (401)"),
    (HttpErr(429, "Rate limit reached"), "rate limit"),
    (HttpErr(404, "The model `llama-x` has been decommissioned"), "model not found or retired"),
    (HttpErr(400, "tool_use_failed"), "rejected the request (400)"),
    (HttpErr(503, "overloaded"), "problems on its side (503)"),
    (CircuitOpenError("groq"), "paused"),
])
def test_errors_are_explained_without_secrets(exc, expect):
    msg = describe_error(exc)
    assert expect in msg and "gsk_abc123" not in msg


def test_groq_gateway_records_the_last_failure_and_clears_it_on_success():
    llm = GroqLLM("gsk_dummy", "m1", "m2")

    def boom(**kw):
        raise HttpErr(401, "Invalid API Key")

    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=boom)))
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")
    assert llm.error_count == 1 and "401" in llm.status()["issue"] and llm.status()["ok"] is False

    ok = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="hello", tool_calls=None))])
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: ok)))
    llm.breaker = type(llm.breaker)("groq-test", threshold=4, reset_s=30)
    assert llm.complete("s", "u") == "hello" and llm.status()["ok"] is True and llm.status()["issue"] is None


def test_failure_during_a_chat_is_shown_on_that_answer(client):
    svc = client.app.state.services

    class FailingGroq:
        available, supports_tools, error_count, last_error = True, True, 0, None

        def _fail(self):
            self.error_count += 1
            self.last_error = "Groq rejected the API key (401). Check GROQ_API_KEY on the server."
            raise LLMUnavailable(self.last_error)

        def complete(self, *a, **k):
            self._fail()

        def chat_tools(self, *a, **k):
            self._fail()

        def status(self):
            return {"configured": True, "ok": self.last_error is None, "issue": self.last_error}

    svc.c.llm = FailingGroq()
    r = client.post(f"{B}/copilot/chat", json={"message": "how much did I spend on food this month?"}, headers=auth()).json()
    assert r["mode"] == "unavailable" and r["reply"] == "AI services are temporarily unavailable. Please try again in a moment."
    assert r["llm"]["configured"] is True and r["llm"]["used"] is False and "401" in r["llm"]["issue"]


def test_gpt_oss_is_the_default_and_gets_reasoning_headroom():
    from app.config import Settings
    s = Settings(_env_file=None)
    assert s.groq_model == "openai/gpt-oss-120b" and s.groq_fallback_model == "llama-3.3-70b-versatile"
    seen = []

    def create(**kw):
        seen.append(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None))])

    llm = GroqLLM("gsk_dummy", s.groq_model, s.groq_fallback_model)
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    llm.complete("s", "u", max_tokens=220)
    llm.chat_tools([{"role": "user", "content": "hi"}], None, max_tokens=700)
    assert all(k["model"] == "openai/gpt-oss-120b" and k["reasoning_effort"] == "low" for k in seen)
    assert seen[0]["max_tokens"] == 1020 and seen[1]["max_tokens"] == 1500  # thinking tokens count toward the limit
    seen.clear()
    llm2 = GroqLLM("gsk_dummy", "llama-3.3-70b-versatile", "llama-3.1-8b-instant")
    llm2.client = llm.client
    llm2.complete("s", "u", max_tokens=220)
    assert "reasoning_effort" not in seen[0] and seen[0]["max_tokens"] == 220  # llama models are left as they were
