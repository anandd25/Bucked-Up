import io

from conftest import SAMPLE, auth

B = "/api/v1"


def test_health_and_ready(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    r = client.get("/readyz").json()
    assert r["status"] == "ready" and r["backends"]["storage"] == "memory"


def test_security_headers_and_trace_id(client):
    r = client.get("/healthz", headers={"X-Request-ID": "trace-abc12345"})
    assert r.headers["x-request-id"] == "trace-abc12345" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_auth_required_and_rejects_garbage(client):
    assert client.get(f"{B}/me").status_code == 401
    assert client.get(f"{B}/me", headers={"Authorization": "Bearer nonsense-token"}).status_code == 401
    assert client.get(f"{B}/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_dev_auth_cannot_be_enabled_in_production():
    import pytest
    from conftest import make_settings
    with pytest.raises(ValueError, match="AUTH_MODE=dev"):
        make_settings(app_env="production", auth_mode="dev")


def test_import_flow_stage_then_approve(client, imported):
    staged, done = imported
    assert staged["needs_approval"] and staged["insights"]["quarantined"] == 2
    assert staged["insights"]["duplicate_utr"] == 1
    assert done["added"] > 100 and done["verified"] is True
    page = client.get(f"{B}/transactions?limit=200", headers=auth()).json()
    assert page["total"] >= done["added"] and all(t["category"] for t in page["items"])
    assert not any(t["txn_date"] > "2026-12-12" for t in page["items"])


def test_nothing_is_stored_until_approval(client):
    r = client.post(f"{B}/imports", files={"file": ("s.csv", SAMPLE.read_bytes(), "text/csv")}, headers=auth())
    assert r.status_code == 201
    assert client.get(f"{B}/transactions", headers=auth()).json()["total"] == 0
    client.post(f"{B}/imports/{r.json()['import_id']}/discard", headers=auth())
    ap = client.post(f"{B}/imports/{r.json()['import_id']}/approve", json={}, headers=auth())
    assert ap.status_code == 409  # discarded imports cannot be committed


def test_reimporting_same_statement_adds_nothing(client, imported):
    r = client.post(f"{B}/imports", files={"file": ("s.csv", SAMPLE.read_bytes(), "text/csv")}, headers=auth())
    ap = client.post(f"{B}/imports/{r.json()['import_id']}/approve", json={}, headers=auth()).json()
    assert ap["added"] == 0 and r.json()["insights"]["already_imported"] > 100


def test_idempotency_key_replays_same_result(client):
    h = {**auth(), "Idempotency-Key": "import-key-0001"}
    f = {"file": ("s.csv", SAMPLE.read_bytes(), "text/csv")}
    a = client.post(f"{B}/imports", files=f, headers=h).json()
    b = client.post(f"{B}/imports", files={"file": ("s.csv", SAMPLE.read_bytes(), "text/csv")}, headers=h).json()
    assert b["import_id"] == a["import_id"] and b["idempotent_replay"] is True


def test_upload_validation(client):
    big = b"Date,Narration,Debit\n" + b"01-12-2026,x,1\n" * 400000
    assert client.post(f"{B}/imports", files={"file": ("s.csv", big, "text/csv")}, headers=auth()).status_code in (413,)
    assert client.post(f"{B}/imports", files={"file": ("s.pdf", b"%PDF", "application/pdf")}, headers=auth()).status_code == 415
    assert client.post(f"{B}/imports", files={"file": ("s.csv", b"hello,world\n", "text/csv")}, headers=auth()).status_code == 400


def test_users_cannot_see_each_others_data(client, imported):
    assert client.get(f"{B}/transactions", headers=auth("bobby1")).json()["total"] == 0
    txn_id = client.get(f"{B}/transactions?limit=1", headers=auth()).json()["items"][0]["id"]
    r = client.patch(f"{B}/transactions/{txn_id}/category", json={"category": "Health"}, headers=auth("bobby1"))
    assert r.status_code == 404
    assert client.get(f"{B}/alerts", headers=auth("bobby1")).json() == []


def test_category_correction_is_learned_for_the_merchant(client, imported):
    items = client.get(f"{B}/transactions?q=zomato&limit=200", headers=auth()).json()["items"]
    assert items and all(i["category"] == "Food" for i in items)
    r = client.patch(f"{B}/transactions/{items[0]['id']}/category", json={"category": "Entertainment"}, headers=auth())
    assert r.status_code == 200 and r.json()["changed"] == len({i["id"] for i in items if i["status"] != "duplicate"} | {i["id"] for i in items})
    after = client.get(f"{B}/transactions?q=zomato&limit=200", headers=auth()).json()["items"]
    assert all(i["category"] == "Entertainment" and i["category_source"] == "user" for i in after)
    assert client.patch(f"{B}/transactions/{items[0]['id']}/category", json={"category": "Nope"}, headers=auth()).status_code == 400


def test_budgets_goals_and_recurring(client, imported):
    assert client.put(f"{B}/budgets/Food", json={"limit_amount": 6000}, headers=auth()).status_code == 200
    assert client.put(f"{B}/budgets/Income", json={"limit_amount": 6000}, headers=auth()).status_code == 400
    st = client.get(f"{B}/budgets", headers=auth()).json()
    assert st["rows"][0]["category"] == "Food" and st["days_elapsed"] == 12

    g = client.post(f"{B}/goals", json={"name": "Phone", "goal_type": "Mobile", "target_amount": 60000, "saved_amount": 8000, "target_date": "2027-05-05"}, headers=auth())
    assert g.status_code == 201
    plan = client.get(f"{B}/goals/plan", headers=auth()).json()
    assert plan["goals"][0]["remaining"] == 52000 and plan["required_monthly"] > 0
    c = client.post(f"{B}/goals/{g.json()['id']}/contributions", json={"amount": 60000}, headers=auth()).json()
    assert c["just_reached"] is True and c["saved_amount"] == 60000

    r = client.post(f"{B}/recurring", json={"name": "Electricity", "group": "Needs", "amount": 1850, "next_due": "2026-12-14", "remind_days_before": 3}, headers=auth())
    assert r.status_code == 201
    paid = client.post(f"{B}/recurring/{r.json()['id']}/paid", headers=auth()).json()
    assert paid["next_due"] == "2027-01-14"


def test_alerts_cover_duplicate_unusual_and_dismissal(client, imported):
    alerts = client.get(f"{B}/alerts", headers=auth()).json()
    kinds = {a["type"] for a in alerts}
    assert {"duplicate", "unusual"} <= kinds
    assert any("Croma" in a["title"] for a in alerts if a["type"] == "unusual")
    first = alerts[0]["id"]
    assert client.post(f"{B}/alerts/{first}/dismiss", headers=auth()).status_code == 204
    assert first not in {a["id"] for a in client.get(f"{B}/alerts", headers=auth()).json()}
    assert first in {a["id"] for a in client.get(f"{B}/alerts?include_dismissed=true", headers=auth()).json()}


def test_analytics_endpoints(client, imported):
    prof = client.put(f"{B}/me", json={"name": "A", "monthly_income": 85000, "current_balance": 60000, "alert_threshold": 80}, headers=auth())
    assert prof.status_code == 200
    s = client.get(f"{B}/analytics/summary?period=this_month", headers=auth()).json()
    assert s["debit"] > 0 and s["top_category"]
    f = client.get(f"{B}/analytics/forecast?horizon_days=30", headers=auth()).json()
    assert not f["needs_opening_balance"] and len(f["days"]) == 30
    w = client.post(f"{B}/analytics/what-if", json={"category_cuts_pct": {"Food": 50}}, headers=auth()).json()
    assert w["delta_end_balance"] >= 0
    h = client.get(f"{B}/analytics/health", headers=auth()).json()
    assert 0 <= h["score"] <= 100
    assert any(r["merchant"].lower().startswith("netflix") for r in client.get(f"{B}/analytics/recurring", headers=auth()).json())
    assert client.get(f"{B}/analytics/summary", headers=auth()).status_code == 400


def test_cache_is_invalidated_by_writes(client, imported):
    a = client.get(f"{B}/analytics/summary?period=this_month", headers=auth()).json()
    items = client.get(f"{B}/transactions?q=swiggy&limit=5", headers=auth()).json()["items"]
    client.patch(f"{B}/transactions/{items[0]['id']}/category", json={"category": "Shopping"}, headers=auth())
    b = client.get(f"{B}/analytics/summary?period=this_month", headers=auth()).json()
    assert a["by_category"] != b["by_category"]


def test_audit_chain_verifies_and_detects_tampering(client, container, imported):
    v = client.get(f"{B}/audit/verify", headers=auth()).json()
    assert v["ok"] is True and v["entries"] >= 2
    row = next(r for r in container.repo.tables["audit_logs"] if r["action"] == "import.approved")
    row["payload"]["added"] = 1  # an attacker edits history
    assert client.get(f"{B}/audit/verify", headers=auth()).json()["ok"] is False


def test_delete_my_data_requires_confirmation(client, imported):
    assert client.delete(f"{B}/me/data", headers=auth()).status_code == 400
    r = client.delete(f"{B}/me/data", headers={**auth(), "X-Confirm": "delete-my-data"})
    assert r.status_code == 200 and r.json()["deleted"]["transactions"] > 100
    assert client.get(f"{B}/transactions", headers=auth()).json()["total"] == 0
    assert client.get(f"{B}/audit/verify", headers=auth()).json()["ok"] is True  # trail retained, chain intact


def test_validation_errors_are_clean(client):
    r = client.post(f"{B}/goals", json={"name": "", "target_amount": -5, "target_date": "x"}, headers=auth())
    assert r.status_code == 422 and r.json()["detail"]["code"] == "validation_error"
    assert client.get(f"{B}/transactions?limit=9999", headers=auth()).status_code == 422
