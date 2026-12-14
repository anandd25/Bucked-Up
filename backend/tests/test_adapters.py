"""Adapter checks that need no network: SDK signatures we rely on, request shaping, and graceful degradation."""
import inspect
import json
from types import SimpleNamespace

import pytest

from app.infra.cache import Cache, RedisCache
from app.infra.db import SupabaseRepo, _jsonable
from app.infra.llm import GroqLLM, LLMUnavailable, parse_json
from app.infra.vectors import PineconeVectors


# ------------------------------------------------------------------ the installed SDKs still match what we call
def test_pinecone_sdk_signatures():
    from pinecone import Index, Pinecone
    assert {"vector", "top_k", "namespace", "include_metadata"} <= set(inspect.signature(Index.query).parameters)
    assert {"vectors", "namespace", "show_progress"} <= set(inspect.signature(Index.upsert).parameters)
    assert {"delete_all", "namespace"} <= set(inspect.signature(Index.delete).parameters)
    pc = Pinecone(api_key="dummy")
    assert {"model", "inputs", "parameters"} <= set(inspect.signature(pc.inference.embed).parameters)
    assert {"name", "dimension", "metric", "spec"} <= set(inspect.signature(pc.create_index).parameters)
    assert hasattr(pc, "has_index") and hasattr(pc, "list_indexes")


def test_supabase_query_builder_has_the_methods_we_use():
    from supabase import create_client
    c = create_client("https://example.supabase.co", "sb_secret_dummy_key_for_offline_test")
    q = c.table("transactions").select("*")
    for m in ("eq", "neq", "gte", "lte", "gt", "lt", "in_", "order", "range", "limit"):
        assert hasattr(q, m), m
    assert {"on_conflict", "ignore_duplicates"} <= set(inspect.signature(c.table("t").upsert).parameters)


def test_groq_client_constructs_and_has_chat_completions():
    llm = GroqLLM("gsk_dummy", "llama-3.3-70b-versatile", "llama-3.1-8b-instant")
    assert hasattr(llm.client.chat.completions, "create") and llm.models == ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]


# ------------------------------------------------------------------ Groq: model fallback and breaker
def test_groq_falls_back_to_second_model_then_reports_unavailable():
    llm = GroqLLM("gsk_dummy", "primary", "backup")
    calls = []

    def fake_create(**kw):
        calls.append(kw["model"])
        if kw["model"] == "primary":
            raise RuntimeError("503")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=" hello "))])
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    assert llm.complete("s", "u") == "hello" and "backup" in calls

    def always_fail(**kw):
        raise RuntimeError("down")
    llm.client.chat.completions.create = always_fail
    with pytest.raises(LLMUnavailable):
        llm.complete("s", "u")


def test_groq_json_mode_is_requested():
    llm = GroqLLM("gsk_dummy", "m", "")
    seen = {}

    def fake_create(**kw):
        seen.update(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])
    llm.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    llm.complete("s", "u", json_mode=True)
    assert seen["response_format"] == {"type": "json_object"} and seen["temperature"] <= 0.2


def test_parse_json_tolerates_fences_and_chatter():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"a": {"b": 2}} hope that helps') == {"a": {"b": 2}}
    for bad in ("no json", "[1,2]", ""):
        with pytest.raises(ValueError):
            parse_json(bad)


# ------------------------------------------------------------------ Pinecone request shaping
class FakeIndex:
    def __init__(self):
        self.upserts, self.queries, self.deletes = [], [], []

    def upsert(self, **kw):
        self.upserts.append(kw)

    def query(self, **kw):
        self.queries.append(kw)
        return SimpleNamespace(matches=[SimpleNamespace(score=0.93, metadata={"category": "Food"}), {"score": 0.5, "metadata": {"category": "Bills"}}])

    def delete(self, **kw):
        self.deletes.append(kw)


def test_pinecone_vectors_shape_requests_and_parse_responses():
    pv = PineconeVectors("dummy", "idx", "aws", "us-east-1", "multilingual-e5-large", 1024)
    idx = FakeIndex()
    pv._index = idx
    embeds = []

    def fake_embed(model, inputs, parameters=None):
        embeds.append((model, list(inputs), parameters))
        return SimpleNamespace(data=[{"values": [0.1] * 4} for _ in inputs])
    pv.pc = SimpleNamespace(inference=SimpleNamespace(embed=fake_embed), list_indexes=lambda: [])
    pv.upsert("user-1", [("rule:zomato", "Zomato", {"category": "Food"})])
    assert embeds[0][2]["input_type"] == "passage"
    up = idx.upserts[0]
    assert up["namespace"] == "user-1" and up["vectors"][0]["metadata"] == {"category": "Food", "text": "Zomato"} and up["show_progress"] is False
    hits = pv.query("user-1", "zomato order", top_k=2)
    assert embeds[1][2]["input_type"] == "query" and idx.queries[0]["include_metadata"] is True
    assert hits == [(0.93, {"category": "Food"}), (0.5, {"category": "Bills"})]  # supports object and dict matches
    pv.delete_namespace("user-1")
    assert idx.deletes[0] == {"delete_all": True, "namespace": "user-1"}


def test_pinecone_batches_embeddings_in_chunks():
    pv = PineconeVectors("dummy", "idx", "aws", "us-east-1", "m", 8)
    sizes = []
    pv.pc = SimpleNamespace(inference=SimpleNamespace(embed=lambda model, inputs, parameters=None: (sizes.append(len(inputs)) or SimpleNamespace(data=[{"values": [0.0]} for _ in inputs]))))
    pv._embed([f"t{i}" for i in range(200)], "passage")
    assert sizes == [90, 90, 20]


# ------------------------------------------------------------------ Supabase request shaping
class FakeQuery:
    def __init__(self, log, pages):
        self.log, self.pages, self._range = log, pages, None

    def __getattr__(self, name):
        def rec(*a, **kw):
            self.log.append((name, a, kw))
            if name == "range":
                self._range = a
            return self
        return rec

    def execute(self):
        s, e = self._range or (0, 9999)
        return SimpleNamespace(data=self.pages[s : e + 1])


class FakeClient:
    def __init__(self, pages):
        self.log, self.pages = [], pages

    def table(self, name):
        self.log.append(("table", (name,), {}))
        return FakeQuery(self.log, self.pages)


def make_repo(pages):
    repo = SupabaseRepo.__new__(SupabaseRepo)
    from app.core.resilience import CircuitBreaker
    repo.client, repo.breaker = FakeClient(pages), CircuitBreaker("t")
    return repo


def test_supabase_select_scopes_by_user_applies_filters_and_paginates():
    rows = [{"id": i, "user_id": "u"} for i in range(2500)]
    repo = make_repo(rows)
    out = repo.select("transactions", "u", {"txn_date__gte": __import__("datetime").date(2026, 12, 1), "status__neq": "duplicate", "id__in": [1, 2]}, order="txn_date", desc=True)
    assert len(out) == 2500
    ops = [(n, a) for n, a, _ in repo.client.log]
    assert ("eq", ("user_id", "u")) in ops and ("gte", ("txn_date", "2026-12-01")) in ops and ("neq", ("status", "duplicate")) in ops and ("in_", ("id", [1, 2])) in ops
    assert [a for n, a in ops if n == "range"] == [(0, 999), (1000, 1999), (2000, 2999)]


def test_supabase_insert_ignore_conflicts_uses_upsert_with_ignore_duplicates():
    repo = make_repo([])
    repo.insert("transactions", [{"a": 1}], ignore_conflicts=("user_id", "dedupe_hash"))
    name, args, kw = next(x for x in repo.client.log if x[0] == "upsert")
    assert kw == {"on_conflict": "user_id,dedupe_hash", "ignore_duplicates": True}


def test_jsonable_handles_money_dates_and_nesting():
    from datetime import date
    from decimal import Decimal
    assert _jsonable({"a": Decimal("1.50"), "b": [date(2026, 1, 2)]}) == {"a": "1.50", "b": ["2026-01-02"]}


# ------------------------------------------------------------------ Redis outage never breaks a request
def test_redis_down_degrades_to_miss_and_allow():
    cache = Cache(RedisCache("redis://127.0.0.1:1/0"))
    assert cache.get("u", "x") is None
    cache.put("u", "x", {"a": 1})
    cache.bump("u")
    assert cache.rate_limit("k", 1) is True and cache.rate_limit("k", 1) is True  # fail-open, logged
    assert cache.once("k") is True
    with cache.lock("name", wait_s=0.1):
        pass
    assert cache.ping() is False
    assert json.dumps(cache.version("u")) == "0"
