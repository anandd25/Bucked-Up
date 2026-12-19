"""AI categorisation layer for low-confidence rows: company names, hints, the LLM validator, and the approve-to-apply backfill."""
import json
from datetime import date

from app.domain.categorise import hint_category, keyword_category
from conftest import FakeLLM, auth

B = "/api/v1"


def row(merchant, amount=500, direction="debit", desc=None, kind="P2M"):
    return {"id": merchant, "merchant": merchant, "raw_description": desc or f"UPI/412398120001/{kind}/{merchant}/HDFC", "amount": amount,
            "direction": direction, "kind": kind, "status": "ok", "flags": [], "txn_date": date(2026, 12, 10)}


def stored(container, user, merchant, amount, day, kind="P2M", category="Other", source="none", conf=0.0, status="needs_review", desc=None):
    """A row as an older import would have saved it, before the AI layer existed."""
    return container.repo.insert("transactions", [{
        "user_id": user, "txn_date": day.isoformat(), "amount": str(amount), "direction": "debit", "merchant": merchant,
        "raw_description": desc or f"UPI/412398120001/{kind}/{merchant}/HDFC", "kind": kind, "category": category, "category_source": source,
        "category_confidence": conf, "status": status, "flags": ["low_confidence_category"] if status == "needs_review" else [],
        "dedupe_hash": f"{merchant}{day}{amount}"}])[0]


# ---------------------------------------------------------------- knowledge layers
def test_registered_company_names_are_recognised():
    assert keyword_category("UPI/412398120001/P2M/JUBILANT FOODWORKS L/HDFC") == ("Food", 0.93)
    assert keyword_category("Bundl Technologies Pvt")[0] == "Food"
    assert keyword_category("ANI TECHNOLOGIES PVT LTD")[0] == "Travel"
    assert keyword_category("Bigtree Entertainment")[0] == "Entertainment"


def test_hints_give_a_guess_for_review_instead_of_other(container):
    assert hint_category("Sri Balaji Sweets")[0] == "Food" and hint_category("Sri Balaji Sweets")[1] < 0.85
    r = container.categoriser.categorise("u1", [row("Sri Balaji Sweets")])[0]
    assert r["category"] == "Food" and r["category_source"] == "hint" and r["status"] == "needs_review"
    jub = container.categoriser.categorise("u1", [row("Jubilant Foodworks L")])[0]
    assert (jub["category"], jub["status"]) == ("Food", "ok")


def test_p2p_to_a_person_stays_other_unless_the_note_says_why(container):
    person = container.categoriser.categorise("u1", [row("P2P 90***@ptyes", 100, kind="P2P", desc="UPI/412398120001/P2P/90***@ptyes/UPI")])[0]
    assert person["category"] == "Other" and person["status"] == "needs_review"
    lunch = container.categoriser.categorise("u1", [row("P2P ra***@okaxis", 500, kind="P2P", desc="UPI/412398120002/P2P/ra***@okaxis/lunch")])[0]
    assert lunch["category"] == "Food" and lunch["status"] == "needs_review"


def test_llm_validator_sees_narration_and_cannot_regress_a_guess_to_other(container):
    llm = FakeLLM([json.dumps({"items": [{"id": "k0", "category": "Other", "confidence": 0.4, "reason": "unsure"}]})])
    container.llm = container.categoriser.llm = llm
    r = container.categoriser.categorise("u1", [row("Sri Balaji Sweets")])[0]
    assert r["category"] == "Food"  # an unsure "Other" does not overwrite the hint
    assert '"narration"' in llm.calls[0][1] and "Sweets" in llm.calls[0][1]
    llm2 = FakeLLM([json.dumps({"items": [{"id": "k0", "category": "Food", "confidence": 0.95, "reason": "Domino's"}]})])
    container.llm = container.categoriser.llm = llm2
    r2 = container.categoriser.categorise("u1", [row("Qwxzv Ventures")])[0]
    assert (r2["category"], r2["category_source"], r2["status"]) == ("Food", "llm", "ok") and r2["category_confidence"] <= 0.9


# ---------------------------------------------------------------- backfill of stored rows, approve to apply
def test_ai_categorise_endpoint_proposes_then_applies_after_approval(client, container):
    u = "carol01"
    jub = stored(container, u, "Jubilant Foodworks L", 415, date(2026, 12, 12))
    sweets = stored(container, u, "Sri Balaji Sweets", 120, date(2026, 12, 11))
    person = stored(container, u, "P2P 90***@ptyes", 100, date(2026, 12, 11), kind="P2P", desc="UPI/412398120003/P2P/90***@ptyes/UPI")
    mine = stored(container, u, "Jubilant Foodworks L", 300, date(2026, 12, 1), category="Shopping", source="user", conf=1.0, status="ok")

    r = client.post(f"{B}/transactions/ai-categorise", headers=auth(u))
    assert r.status_code == 200, r.text
    body = r.json()
    sug = {s["merchant"]: s for s in body["suggestions"]}
    assert sug["Jubilant Foodworks L"]["to"] == "Food" and sug["Jubilant Foodworks L"]["sure"] is True and sug["Jubilant Foodworks L"]["count"] == 1
    assert sug["Sri Balaji Sweets"]["to"] == "Food" and sug["Sri Balaji Sweets"]["sure"] is False
    assert "P2P 90***@ptyes" not in sug  # no better answer for an unknown person
    assert body["proposal"]["status"] == "pending" and body["proposal"]["type"] == "ai_recategorise"
    assert container.repo.get("transactions", u, jub["id"])["category"] == "Other"  # nothing changed yet

    ok = client.post(f"{B}/proposals/{body['proposal']['id']}/approve", headers=auth(u))
    assert ok.status_code == 200 and ok.json()["status"] == "applied"
    get = lambda x: container.repo.get("transactions", u, x["id"])  # noqa: E731
    assert (get(jub)["category"], get(jub)["status"]) == ("Food", "ok") and get(sweets)["category"] == "Food"
    assert get(person)["category"] == "Other"
    assert get(mine)["category"] == "Shopping"  # the user's own choice is never second-guessed
    patterns = {x["pattern"] for x in container.repo.select("merchant_rules", u)}
    assert "jubilant foodworks" in patterns and not any("ptyes" in p for p in patterns)  # learned for shops, never for a person


def test_ai_categorise_with_nothing_to_do(client, container):
    r = client.post(f"{B}/transactions/ai-categorise", headers=auth("empty01"))
    assert r.status_code == 200 and r.json()["proposal"] is None


# ---------------------------------------------------------------- copilot (scripted model), as in the screenshot
def test_pasted_row_change_category_targets_that_transaction(client, container):
    from conftest import FakeToolLLM, call, last_tool, say
    u = "dave01"
    jub = stored(container, u, "Jubilant Foodworks L", 415, date(2026, 12, 12))
    other_day = stored(container, u, "Jubilant Foodworks L", 415, date(2026, 12, 5))

    def move(messages):
        rows = last_tool(messages)["result"]["transactions"]
        assert [t["id"] for t in rows] == [jub["id"]]  # the search narrowed it to that one day
        return call("propose_recategorise_transactions", {"txn_ids": [rows[0]["id"]], "category": "Food"}, cid="c2")

    container.llm = FakeToolLLM([call("search_transactions", {"text": "Jubilant", "start_date": "2026-12-12", "end_date": "2026-12-12"}), move,
                                 say("I found that payment and prepared moving it to Food. Please approve.")])
    r = client.post(f"{B}/copilot/chat", json={"message": "12 Dec Jubilant Foodworks L -₹415 (Other) change the category to food"}, headers=auth(u)).json()
    p = r["proposals"][0]
    assert p["type"] == "recategorise_txns" and p["payload"]["txn_ids"] == [jub["id"]] and p["payload"]["category"] == "Food"
    client.post(f"{B}/proposals/{p['id']}/approve", headers=auth(u))
    assert container.repo.get("transactions", u, jub["id"])["category"] == "Food"
    assert container.repo.get("transactions", u, other_day["id"])["category"] == "Other"


def test_copilot_can_run_the_ai_layer(client, container):
    from conftest import FakeToolLLM, call, say
    u = "erin01"
    stored(container, u, "Jubilant Foodworks L", 415, date(2026, 12, 12))
    container.llm = FakeToolLLM([call("propose_ai_categorise", {}), say("I found a payment to recategorise. Please approve.")])
    r = client.post(f"{B}/copilot/chat", json={"message": "categorise my other transactions"}, headers=auth(u)).json()
    assert r["proposals"] and r["proposals"][0]["type"] == "ai_recategorise" and r["results"]


# ---------------------------------------------------------------- issues seen on a real statement (815 rows)
def test_office_canteen_and_vending_brands():
    for m in ("HUNGERBOX", "Daalchini Technologies", "Chai Point", "Sodexo meal", "Pluxee"):
        assert keyword_category(f"UPI/412398120001/P2M/{m}/YESB")[0] == "Food", m
    # substring traps: these must NOT pick up the brand
    assert keyword_category("MASTERCARD ANNUAL FEE") is None or keyword_category("MASTERCARD ANNUAL FEE")[0] != "Health"
    assert keyword_category("CHEQUE BOUNCED CHARGES") is None or keyword_category("CHEQUE BOUNCED CHARGES")[0] != "Travel"


def test_bank_masked_counterparty_is_not_used_as_the_merchant():
    from app.domain.normalise import parse_upi
    p = parse_upi("UPI/DR/412398120001/XXXXXXXXXXX/YESB/Payment")
    assert p["merchant"] == "Unknown payee"
    assert parse_upi("UPI/DR/412398120002/XXXXXX1234/SBIN/HUNGERBOX")["merchant"] == "Hungerbox"


def test_uncategorised_rows_are_one_alert_and_not_counted_as_unusual(container):
    from app.domain.alerts import build_alerts
    from app.infra.db import D
    txns = [{"id": f"t{i}", "txn_date": date(2026, 12, 1 + i % 10), "amount": D(100 + i), "direction": "debit", "merchant": f"Person {i}",
             "category": "Other", "status": "needs_review"} for i in range(40)]
    alerts = build_alerts(txns, {}, [], {}, date(2026, 12, 12))
    unc = [a for a in alerts if a["id"].startswith("uncategorised:")]
    assert len(unc) == 1 and "40 payments not categorised" in unc[0]["title"]
    assert not any(a["id"].startswith("unexpected:") for a in alerts)
