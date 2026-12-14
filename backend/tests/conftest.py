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
