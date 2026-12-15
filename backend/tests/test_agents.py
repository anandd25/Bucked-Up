"""The six-agent tool registry and the tool-calling orchestrator (with a scripted LLM), plus the rule-based fallback."""
import json
from decimal import Decimal

from app.agents.tools import AGENTS, TOOLS, Ctx, run_tool, specs
from app.domain.fmt import inr
from app.infra.llm import LLMUnavailable
from tests.conftest import TODAY, auth

B = "/api/v1"


class FakeToolLLM:
    """Scripted function-calling model. Each script step is a dict or a function(messages) -> dict."""
    available = True
    supports_tools = True

    def __init__(self, script=None, fail=False):
        self.script, self.fail, self.calls = list(script or []), fail, []

    def complete(self, system, user, *, json_mode=False, max_tokens=600):
        raise LLMUnavailable("not used in these tests")

    def chat_tools(self, messages, tools=None, *, max_tokens=700):
        self.calls.append(([dict(m) for m in messages], tools))
        if self.fail:
            raise LLMUnavailable("down")
        step = self.script.pop(0) if self.script else {"content": "Done.", "tool_calls": []}
        return step(messages) if callable(step) else step


def call(name, args, cid="c1"):
    return {"content": "", "tool_calls": [{"id": cid, "name": name, "arguments": json.dumps(args)}]}


def last_tool(messages):
    return json.loads(next(m for m in reversed(messages) if m["role"] == "tool")["content"])


def services(client):
    return client.app.state.services


def ctx_for(svc, message=""):
    return Ctx(svc.c, svc.ledger, svc.planning, svc.proposals, TODAY, message)


def chat(client, msg, user="alice1"):
    r = client.post(f"{B}/copilot/chat", json={"message": msg}, headers=auth(user))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- registry
def test_six_agents_and_every_working_agent_has_tools():
    assert list(AGENTS.values()) == ["Transaction Processing", "Categorisation", "Analysis & Anomaly", "Budgeting & Goals", "Reminder",
                                     "Verifier & Guardrail"]
    owners = {t.agent for t in TOOLS.values()}
    assert owners == {"processing", "categorisation", "analysis", "budgeting", "reminder"}  # the verifier checks, it isn't called
    for agent in owners:
        assert sum(1 for t in TOOLS.values() if t.agent == agent) >= 2, agent


def test_no_payment_capability_and_specs_are_plain_json():
    for t in TOOLS.values():
        assert not any(w in t.name for w in ("transfer", "send", "upi_pay", "make_payment")), t.name
    assert "propose_mark_paid" in TOOLS and "No money moves" in TOOLS["propose_mark_paid"].description
    raw = json.dumps(specs())
    assert "$ref" not in raw and '"title"' not in raw
    assert all(s["function"]["parameters"]["type"] == "object" for s in specs())


def test_run_tool_validates_and_scopes_to_the_user(client, imported):
    svc = services(client)
    ctx = ctx_for(svc)
    assert run_tool(ctx, "alice1", "wire_money", {})["ok"] is False
    bad = run_tool(ctx, "alice1", "propose_set_budget", {"category": "Crypto", "limit_amount": 10})
    assert bad["ok"] is False and "category" in bad["error"]
    assert run_tool(ctx, "alice1", "propose_set_budget", {"category": "Income", "limit_amount": 10})["ok"] is False
    alice_txn = svc.ledger.all("alice1")[0]["id"]
    other = run_tool(ctx, "bob99", "propose_recategorise_transactions", {"txn_ids": [alice_txn], "category": "Other"})
    assert other["ok"] is False  # bob cannot see or touch alice's rows


def test_search_and_compare_tools_compute_exact_numbers(client, imported):
    svc = services(client)
    ctx = ctx_for(svc)
    r = run_tool(ctx, "alice1", "search_transactions", {"text": "zomato", "direction": "debit"})
    rows = [t for t in svc.ledger.all("alice1") if "zomato" in t["merchant"].lower() and t["direction"] == "debit"]
    assert r["ok"] and r["data"]["match_count"] == len(rows)
    assert Decimal(str(r["data"]["total_spent"])) == sum((t["amount"] for t in rows), Decimal(0))
    big = run_tool(ctx, "alice1", "search_transactions", {"direction": "debit", "sort": "largest", "limit": 3})
    assert big["data"]["transactions"][0]["merchant"].lower().startswith("croma") and len(big["table"]["rows"]) == 3
    cmp_ = run_tool(ctx, "alice1", "compare_periods", {"period_a": "this_month", "period_b": "last_month", "category": "Food"})
    d = cmp_["data"]
    assert Decimal(str(d["difference"])) == Decimal(str(d["spent_a"])) - Decimal(str(d["spent_b"]))


# ---------------------------------------------------------------- rule-based fallback (no LLM) reaches the same tools
def test_rule_path_answers_data_questions(client, imported):
    r = chat(client, "show my 5 largest expenses")
    assert r["intent"] == "search_transactions" and len(r["results"][0]["rows"]) == 5
    assert r["results"][0]["rows"][0]["merchant"].lower().startswith("croma")
    m = chat(client, "how much did I spend on swiggy this month?")
    assert m["facts"]["merchant"] and "Swiggy" in m["reply"]
    assert chat(client, "where do I spend the most?")["intent"] == "top_merchants"
    c = chat(client, "compare this month with last month")
    assert c["intent"] == "compare_periods" and "vs" in c["reply"]
    assert chat(client, "what needs review?")["intent"] == "review_queue"
    above = chat(client, "show uber payments above 200")
    assert above["intent"] == "search_transactions" and all(row["amount"] >= 200 for row in above["results"][0]["rows"])


# ---------------------------------------------------------------- agentic path
def test_agentic_retrieves_from_the_database_and_reports_agents(client, imported):
    svc = services(client)

    def answer(messages):
        d = last_tool(messages)["result"]
        return {"content": f"You've paid Zomato {d['match_count']} times, {inr(Decimal(str(d['total_spent'])))} in total.", "tool_calls": []}

    svc.c.llm = FakeToolLLM([call("search_transactions", {"text": "zomato", "direction": "debit"}), answer])
    r = svc.copilot.chat("alice1", "how often do I order from zomato?")
    assert r["mode"] == "agentic" and r["intent"] == "agentic" and "Zomato" in r["reply"]
    assert "Analysis & Anomaly" in r["facts"]["agents"] and r["results"] and r["results"][0]["rows"]
    agents = [s["agent"] for s in r["steps"]]
    assert "Analysis & Anomaly" in agents and "Verifier & Guardrail" in agents
    # the tool list reached the model, and the user's id never did
    assert svc.c.llm.calls[0][1] and "alice1" not in json.dumps(svc.c.llm.calls[0][0])


def test_agentic_change_needs_approval_then_applies_and_verifies(client, imported):
    svc = services(client)
    svc.c.llm = FakeToolLLM([call("propose_recategorise_merchant", {"merchant": "Zomato", "category": "Entertainment"}),
                             {"content": "I've prepared moving your Zomato payments to Entertainment. Approve it to apply.", "tool_calls": []}])
    r = svc.copilot.chat("alice1", "zomato is entertainment for me, fix it")
    assert len(r["proposals"]) == 1 and r["proposals"][0]["type"] == "recategorise" and r["proposals"][0]["status"] == "pending"
    zomato = lambda: [t for t in svc.ledger.all("alice1", include_duplicates=True) if "zomato" in t["merchant"].lower()]  # noqa: E731
    assert all(t["category"] == "Food" for t in zomato())  # nothing changed before approval
    res = client.post(f"{B}/proposals/{r['proposals'][0]['id']}/approve", headers=auth())
    assert res.status_code == 200 and res.json()["status"] == "applied"
    assert all(t["category"] == "Entertainment" for t in zomato())


def test_agentic_multi_step_single_transaction_recategorise(client, imported):
    svc = services(client)

    def propose(messages):
        tid = last_tool(messages)["result"]["transactions"][0]["id"]
        return call("propose_recategorise_transactions", {"txn_ids": [tid], "category": "Other"}, cid="c2")

    svc.c.llm = FakeToolLLM([call("search_transactions", {"direction": "debit", "sort": "largest", "limit": 1}), propose,
                             {"content": "I found your biggest payment and prepared moving it to Other. Please approve.", "tool_calls": []}])
    r = svc.copilot.chat("alice1", "move my biggest payment to Other")
    p = r["proposals"][0]
    assert p["type"] == "recategorise_txns" and len(p["payload"]["txn_ids"]) == 1
    assert client.post(f"{B}/proposals/{p['id']}/approve", headers=auth()).json()["status"] == "applied"
    row = svc.c.repo.get("transactions", "alice1", p["payload"]["txn_ids"][0])
    assert row["category"] == "Other"
    assert not any("croma" in r_["pattern"] for r_ in svc.c.repo.select("merchant_rules", "alice1"))  # no merchant rule learned


def test_agentic_invented_numbers_are_replaced_by_verified_text(client, imported):
    svc = services(client)
    svc.c.llm = FakeToolLLM([call("spending_summary", {"category": "Food", "period": "this_month"}),
                             {"content": "You spent ₹12,345 on food.", "tool_calls": []},
                             {"content": "Sorry, it was ₹12,345.", "tool_calls": []}])
    r = svc.copilot.chat("alice1", "food this month?")
    assert r["mode"] == "agentic-verified-template" and "12,345" not in r["reply"] and "on Food this month" in r["reply"]


def test_agentic_unknown_or_payment_tools_are_refused(client, imported):
    svc = services(client)
    svc.c.llm = FakeToolLLM([call("transfer_money", {"to": "ramesh", "amount": 5000}),
                             {"content": "I can't move money, but I can set a reminder.", "tool_calls": []}])
    r = svc.copilot.chat("alice1", "help me sort out ramesh")
    assert r["proposals"] == [] and any("Unknown tool" in s["detail"] for s in r["steps"])


def test_agentic_falls_back_to_rules_when_llm_is_down(client, imported):
    svc = services(client)
    svc.c.llm = FakeToolLLM(fail=True)
    r = svc.copilot.chat("alice1", "How much did I spend on food this month?")
    assert r["intent"] == "spend_query" and r["mode"] == "deterministic" and "on Food this month" in r["reply"]
    assert any(s["step"] == "fallback" for s in r["steps"])


def test_agentic_tool_budget_is_enforced(client, imported):
    svc = services(client)
    svc.c.llm = FakeToolLLM([call("budget_status", {}, cid=f"c{i}") for i in range(12)])
    r = svc.copilot.chat("alice1", "loop forever")
    assert sum(1 for s in r["steps"] if s["step"] == "tool") <= 8
