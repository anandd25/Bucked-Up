"""Gemini (Interactions API) as the fallback LLM: request shape, function calling, errors, and the Groq -> Gemini chain."""
import json
from types import SimpleNamespace

import httpx
import pytest

from app.agents.tools import specs
from app.config import Settings
from app.container import build_llm
from app.infra.llm import FallbackLLM, GeminiLLM, GroqLLM, LLMUnavailable, NullLLM, describe_error, gemini_schema
from conftest import auth

B = "/api/v1"
KEY = "AQ.test-key-not-real"


def model_output(text):
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}


def gemini(handler, **kw):
    llm = GeminiLLM(KEY, "gemini-3.8-flash", "gemini-3.1-flash-lite", client=httpx.Client(transport=httpx.MockTransport(handler)), revision="2026-05-20", **kw)
    return llm


def reply(steps, status="completed"):
    return httpx.Response(200, json={"id": "v1_x", "status": status, "steps": steps, "object": "interaction"})


# ---------------------------------------------------------------- request / response shape
def test_complete_sends_an_interactions_request_and_reads_model_output():
    seen = {}

    def handler(req):
        seen.update(url=str(req.url), headers=dict(req.headers), body=json.loads(req.content))
        return reply([{"type": "thought", "signature": "sig"}, model_output('{"intent": "smalltalk"}')])

    out = gemini(handler).complete("You classify.", "hello", json_mode=True, max_tokens=220)
    assert out == '{"intent": "smalltalk"}'
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert seen["headers"]["x-goog-api-key"] == KEY and seen["headers"]["api-revision"] == "2026-05-20"
    b = seen["body"]
    assert b["model"] == "gemini-3.8-flash" and b["store"] is False and b["system_instruction"] == "You classify."
    assert b["input"] == [{"type": "user_input", "content": "hello"}]
    assert b["response_format"] == {"type": "text", "mime_type": "application/json"}
    assert b["generation_config"] == {"max_output_tokens": 1020, "thinking_level": "low"}


def test_function_calling_round_trip_keeps_thought_signatures_and_results():
    bodies = []
    thought = {"type": "thought", "signature": "SIG-123"}
    call = {"type": "function_call", "id": "call_1", "name": "search_transactions", "arguments": {"text": "zomato"}}

    def handler(req):
        bodies.append(json.loads(req.content))
        return reply([thought, call], "requires_action") if len(bodies) == 1 else reply([model_output("You paid Zomato 3 times.")])

    llm = gemini(handler)
    tools = specs()
    msgs = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "how often zomato?"}]
    first = llm.chat_tools(msgs, tools)
    assert first["tool_calls"] == [{"id": "call_1", "name": "search_transactions", "arguments": json.dumps({"text": "zomato"})}]

    msgs += [{"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                                                                  "function": {"name": "search_transactions", "arguments": first["tool_calls"][0]["arguments"]}}]},
             {"role": "tool", "tool_call_id": "call_1", "content": '{"result": {"match_count": 3}}'}]
    final = llm.chat_tools(msgs, tools)
    assert final == {"content": "You paid Zomato 3 times.", "tool_calls": []}

    second = bodies[1]
    assert second["system_instruction"] == "SYS"
    assert second["input"][0] == {"type": "user_input", "content": "how often zomato?"}
    assert thought in second["input"] and call in second["input"]  # echoed back exactly as received
    assert second["input"][-1] == {"type": "function_result", "name": "search_transactions", "call_id": "call_1",
                                   "result": [{"type": "text", "text": '{"result": {"match_count": 3}}'}]}
    assert second["tools"] and all(t["type"] == "function" and "name" in t and "function" not in t for t in second["tools"])


def test_tool_calls_made_by_another_provider_are_sent_as_text_not_unsigned_function_calls():
    """Gemini rejects function calls without its own thought_signature (HTTP 400), so Groq's calls must not be replayed as such."""
    bodies = []
    llm = gemini(lambda req: (bodies.append(json.loads(req.content)), reply([model_output("ok")]))[1])
    groq_style = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "q"},
                  {"role": "assistant", "content": None, "tool_calls": [
                      {"id": "call_g1", "type": "function", "function": {"name": "budget_status", "arguments": "{}"}},
                      {"id": "call_g2", "type": "function", "function": {"name": "goal_plan", "arguments": "{}"}}]},
                  {"role": "tool", "tool_call_id": "call_g1", "content": '{"result": {"budgets": []}}'},
                  {"role": "tool", "tool_call_id": "call_g2", "content": '{"result": {"goals": []}}'}]
    assert llm.chat_tools(groq_style, specs())["content"] == "ok"
    steps = bodies[0]["input"]
    assert not any(s["type"] in ("function_call", "function_result") for s in steps)
    assert [s["type"] for s in steps] == ["user_input", "model_output", "user_input"]  # results merged into one user turn
    assert "[Called tool budget_status with {}]" in steps[1]["content"][0]["text"] and "[Called tool goal_plan" in steps[1]["content"][0]["text"]
    assert steps[2]["content"].count("[Result of tool") == 2 and '"budgets": []' in steps[2]["content"]
    assert bodies[0]["tools"]  # new calls are still possible; Gemini will sign those itself


def test_gemini_calls_stay_real_function_calls_and_later_foreign_ones_become_text():
    bodies = []
    call = {"type": "function_call", "id": "gem_1", "name": "search_transactions", "arguments": {"text": "x"}}
    thought = {"type": "thought", "signature": "SIG"}

    def handler(req):
        bodies.append(json.loads(req.content))
        return reply([thought, call], "requires_action") if len(bodies) == 1 else reply([model_output("ok")])

    llm = gemini(handler)
    first = llm.chat_tools([{"role": "user", "content": "q"}], specs())
    gid = first["tool_calls"][0]["id"]
    assert gid == "gem_1"
    history = [{"role": "user", "content": "q"},
               {"role": "assistant", "content": None, "tool_calls": [{"id": gid, "type": "function", "function": {"name": "search_transactions", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": gid, "content": "{}"},
               {"role": "assistant", "content": None, "tool_calls": [{"id": "call_groq", "type": "function", "function": {"name": "budget_status", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "call_groq", "content": "{}"}]
    llm.chat_tools(history, specs())
    types = [s["type"] for s in bodies[1]["input"]]
    assert types == ["user_input", "thought", "function_call", "function_result", "model_output", "user_input"]
    assert thought in bodies[1]["input"] and call in bodies[1]["input"]  # Gemini's own steps, signature intact


def test_gemini_call_ids_are_unique_when_the_api_omits_them():
    llm = gemini(lambda req: reply([{"type": "function_call", "name": "budget_status", "arguments": {}}], "requires_action"))
    a = llm.chat_tools([{"role": "user", "content": "q"}], specs())["tool_calls"][0]["id"]
    b = llm.chat_tools([{"role": "user", "content": "q"}], specs())["tool_calls"][0]["id"]
    assert a != b and a.startswith("gemini_")


def test_final_turn_without_tools_still_declares_them_when_gemini_calls_are_in_the_history():
    bodies = []
    call = {"type": "function_call", "id": "gem_9", "name": "budget_status", "arguments": {}}
    llm = gemini(lambda req: (bodies.append(json.loads(req.content)), reply([call], "requires_action") if len(bodies) == 1 else reply([model_output("ok")]))[1])
    first = llm.chat_tools([{"role": "user", "content": "q"}], specs())
    msgs = [{"role": "user", "content": "q"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": first["tool_calls"][0]["id"], "type": "function", "function": {"name": "budget_status", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "gem_9", "content": "{}"}]
    llm.chat_tools(msgs, None)
    assert bodies[1]["tools"] and bodies[1]["generation_config"]["tool_choice"] == "none"


def test_schemas_are_reduced_to_what_gemini_accepts():
    for s in specs():
        raw = json.dumps(gemini_schema(s["function"]["parameters"]))
        for banned in ("title", "default", "exclusiveMinimum", "additionalProperties", "anyOf", "$ref", "minimum", "maximum"):
            assert f'"{banned}"' not in raw, (s["function"]["name"], banned)
    what_if = next(s for s in specs() if s["function"]["name"] == "what_if")["function"]["parameters"]
    cuts = gemini_schema(what_if)["properties"]["cuts"]
    assert cuts["type"] == "array" and set(cuts["items"]["properties"]) == {"category", "percent"}
    d = gemini_schema({"type": "object", "properties": {"d": {"type": "string", "format": "date", "description": "due"}}})
    assert d["properties"]["d"] == {"type": "string", "description": "due (YYYY-MM-DD)"}


def test_models_without_thinking_levels_are_retried_without_the_setting():
    bodies = []

    def handler(req):
        body = json.loads(req.content)
        bodies.append(body)
        if "thinking_level" in body["generation_config"]:
            return httpx.Response(400, json={"error": {"message": "thinking_level is not supported for this model"}})
        return reply([model_output("fine")])

    assert gemini(handler).complete("s", "u") == "fine" and len(bodies) == 2 and "thinking_level" not in bodies[1]["generation_config"]


def test_second_model_is_tried_when_the_first_is_missing():
    models = []

    def handler(req):
        m = json.loads(req.content)["model"]
        models.append(m)
        return httpx.Response(404, json={"error": {"message": "model not found"}}) if m == "gemini-3.8-flash" else reply([model_output("from lite")])

    assert gemini(handler).complete("s", "u") == "from lite" and models == ["gemini-3.8-flash", "gemini-3.1-flash-lite"]


# ---------------------------------------------------------------- errors
@pytest.mark.parametrize("status, body, expect", [
    (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "rejected the API key"),
    (403, {"error": {"message": "denied"}}, "refused access (403)"),
    (404, {"error": {"message": "models/x is not found"}}, "model not found or retired"),
    (429, {"error": {"message": "quota exceeded"}}, "rate limit or quota"),
    (503, {"error": {"message": "overloaded"}}, "problems on its side (503)"),
])
def test_gemini_errors_are_explained_without_leaking_the_key(status, body, expect):
    llm = gemini(lambda req: httpx.Response(status, json=body))
    llm.models = ["gemini-3.8-flash"]
    with pytest.raises(LLMUnavailable) as e:
        llm.complete("s", "u")
    msg = str(e.value)
    assert msg.startswith("Gemini") and expect in msg and KEY not in msg and llm.status()["issue"] == msg


def test_error_text_masks_key_shaped_strings():
    err = SimpleNamespace(status_code=400, body={"error": {"message": f"bad key {KEY} and AIzaSyABC-123"}})
    msg = describe_error(err, "Gemini")
    assert KEY not in msg and "AIzaSyABC" not in msg and "***" in msg


# ---------------------------------------------------------------- the chain
class Stub:
    supports_tools = True
    available = True

    def __init__(self, fail=None, text="ok"):
        self.fail, self.text, self.calls = fail, text, 0

    def _go(self):
        self.calls += 1
        if self.fail:
            raise LLMUnavailable(self.fail)
        return self.text

    def complete(self, *a, **k):
        return self._go()

    def chat_tools(self, *a, **k):
        return {"content": self._go(), "tool_calls": []}


def test_gemini_answers_when_groq_fails_and_the_chat_is_told():
    chain = FallbackLLM([("Groq", Stub(fail="Groq rejected the API key (401). Check GROQ_API_KEY on the server.")), ("Gemini", Stub(text="from gemini"))])
    assert chain.complete("s", "u") == "from gemini"
    s = chain.status()
    assert s["recovered"] is True and "Groq rejected the API key (401)" in s["issue"] and s["issue"].endswith("Gemini answered instead.")
    assert chain.error_count == 1 and s["providers"] == ["Groq", "Gemini"]


def test_chain_recovers_and_reports_when_everything_fails():
    groq, gem = Stub(fail="Groq timed out."), Stub(fail="Gemini rate limit or quota reached (429).")
    chain = FallbackLLM([("Groq", groq), ("Gemini", gem)])
    with pytest.raises(LLMUnavailable) as e:
        chain.chat_tools([], None)
    assert "Groq timed out." in str(e.value) and "Gemini rate limit" in str(e.value) and chain.status()["recovered"] is False
    groq.fail = None
    assert chain.complete("s", "u") == "ok" and chain.status()["issue"] is None  # the next success clears the notice
    assert gem.calls == 1  # Gemini is only called when Groq fails


def test_copilot_reports_a_recovered_failure(client):
    svc = client.app.state.services
    svc.c.llm = FallbackLLM([("Groq", Stub(fail="Groq rate limit or quota reached (429). It will work again after the limit resets.")),
                             ("Gemini", Stub(text='{"intent": "smalltalk"}'))])
    r = client.post(f"{B}/copilot/chat", json={"message": "hey there"}, headers=auth()).json()
    assert r["llm"]["configured"] is True and "429" in r["llm"]["issue"] and "Gemini answered instead" in r["llm"]["issue"]
    assert r["llm"]["used"] is True and r["llm"]["recovered"] is True


# ---------------------------------------------------------------- configuration
def settings(**kw):
    return Settings(_env_file=None, app_env="test", auth_mode="dev", storage_backend="memory", cache_backend="memory", vector_backend="memory", **kw)


def test_build_llm_chain_follows_the_keys_that_are_set():
    assert isinstance(build_llm(settings()), NullLLM)
    only_gem = build_llm(settings(gemini_api_key=KEY))
    assert isinstance(only_gem, GeminiLLM) and only_gem.models == ["gemini-3.8-flash", "gemini-3.1-flash-lite"]
    both = build_llm(settings(groq_api_key="gsk_dummy", gemini_api_key=KEY))
    assert isinstance(both, FallbackLLM) and [n for n, _ in both.providers] == ["Groq", "Gemini"]
    assert isinstance(both.providers[0][1], GroqLLM) and both.label == "groq+gemini"
    assert isinstance(build_llm(settings(groq_api_key="gsk_dummy", gemini_api_key=KEY, llm_backend="groq")), GroqLLM)
    assert isinstance(build_llm(settings(groq_api_key="gsk_dummy", gemini_api_key=KEY, llm_backend="none")), NullLLM)
