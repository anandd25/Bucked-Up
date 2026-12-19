import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.container import build_container  # noqa: E402
from app.main import create_app  # noqa: E402

TODAY = date(2026, 12, 12)
SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "statement_sample.csv"


class FakeLLM:
    """Scriptable stand-in for Groq. `replies` is a list of strings returned in order (last one repeats)."""
    available = True

    def __init__(self, replies=None, fail=False):
        self.replies, self.fail, self.calls = list(replies or []), fail, []

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        from app.infra.llm import LLMUnavailable
        self.calls.append((system[:40], user, json_mode))
        if self.fail:
            raise LLMUnavailable("down")
        return self.replies.pop(0) if len(self.replies) > 1 else (self.replies[0] if self.replies else "{}")


class FakeToolLLM:
    """Scripted function-calling model for the copilot. Each script step is a dict or a function(messages) -> dict.
    A step is {"content": str, "tool_calls": [{"id", "name", "arguments"}]}; once the script runs out it answers "Done."."""
    available = True
    supports_tools = True

    def __init__(self, script=None, fail=False):
        self.script, self.fail, self.calls = list(script or []), fail, []
        self.error_count, self.last_error = 0, None

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        from app.infra.llm import LLMUnavailable
        raise LLMUnavailable("not used in these tests")

    def chat_tools(self, messages, tools=None, *, max_tokens=700):
        from app.infra.llm import LLMUnavailable
        self.calls.append(([dict(m) for m in messages], tools))
        if self.fail:
            self.error_count += 1
            self.last_error = "Groq timed out. It may be slow right now."
            raise LLMUnavailable(self.last_error)
        step = self.script.pop(0) if self.script else {"content": "Done.", "tool_calls": []}
        return step(messages) if callable(step) else step

    def status(self):
        return {"configured": True, "ok": self.last_error is None, "issue": self.last_error, "recovered": False, "providers": ["Groq"]}


def call(name, args, cid="c1"):
    import json
    return {"content": "", "tool_calls": [{"id": cid, "name": name, "arguments": json.dumps(args)}]}


def say(text):
    return {"content": text, "tool_calls": []}


def last_tool(messages):
    import json
    return json.loads(next(m for m in reversed(messages) if m["role"] == "tool")["content"])


def make_settings(**kw) -> Settings:
    base = dict(app_env="test", auth_mode="dev", storage_backend="memory", cache_backend="memory", vector_backend="memory",
                llm_backend="none", log_level="CRITICAL", _env_file=None)
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def container():
    c = build_container(make_settings())
    c.today = lambda: TODAY
    return c


@pytest.fixture
def client(container):
    app = create_app(container.settings, container)
    with TestClient(app) as tc:
        yield tc


def auth(user="alice1"):
    return {"Authorization": f"Bearer dev:{user}"}


@pytest.fixture
def imported(client):
    """Alice with the sample statement approved."""
    csv = SAMPLE.read_bytes()
    r = client.post("/api/v1/imports", files={"file": ("statement.csv", csv, "text/csv")}, headers=auth())
    assert r.status_code == 201, r.text
    ap = client.post(f"/api/v1/imports/{r.json()['import_id']}/approve", json={}, headers=auth())
    assert ap.status_code == 200, ap.text
    return r.json(), ap.json()
