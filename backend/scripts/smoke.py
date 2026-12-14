"""Live smoke test against a running server:  python scripts/smoke.py [base_url] [bearer_token]
Defaults to http://127.0.0.1:8000 with dev auth. Walks import -> approve -> copilot -> proposal -> approve -> audit.
"""
import sys
from pathlib import Path

import httpx

base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
token = sys.argv[2] if len(sys.argv) > 2 else "dev:smoke-user"
H = {"Authorization": f"Bearer {token}"}
sample = Path(__file__).resolve().parents[1] / "sample_data" / "statement_sample.csv"


def step(name, r, expect=(200, 201, 204)):
    ok = r.status_code in expect
    print(f"[{'ok' if ok else 'FAIL'}] {name}: HTTP {r.status_code}")
    if not ok:
        print("   ", r.text[:300])
        sys.exit(1)
    return r.json() if r.content else None


with httpx.Client(base_url=base, timeout=60) as c:
    step("healthz", c.get("/healthz"))
    ready = step("readyz", c.get("/readyz"))
    print("    backends:", ready["backends"], "| llm:", ready["llm"])
    staged = step("stage import", c.post("/api/v1/imports", files={"file": ("statement.csv", sample.read_bytes(), "text/csv")}, headers=H))
    print("    insights:", {k: staged["insights"][k] for k in ("rows", "quarantined", "needs_review", "duplicate_utr", "unusual")})
    done = step("approve import", c.post(f"/api/v1/imports/{staged['import_id']}/approve", json={}, headers=H))
    print("    added:", done["added"], "verified:", done["verified"])
    chat = step("copilot: spend", c.post("/api/v1/copilot/chat", json={"message": "How much did I spend on food this month?"}, headers=H))
    print("    reply:", chat["reply"], "| mode:", chat["mode"])
    summ = step("summary", c.get("/api/v1/analytics/summary?period=this_month", headers=H))
    print("    summary Food:", summ["by_category"].get("Food"), "| copilot Food:", chat["facts"].get("total"))
    pay = step("copilot: payment is refused", c.post("/api/v1/copilot/chat", json={"message": "pay my electricity bill"}, headers=H))
    print("    reply:", pay["reply"][:90], "...")
    prop = step("copilot: propose budget", c.post("/api/v1/copilot/chat", json={"message": "set Food budget to 6000"}, headers=H))
    pid = prop["proposals"][0]["id"]
    print("    proposal pending:", pid)
    applied = step("approve proposal", c.post(f"/api/v1/proposals/{pid}/approve", headers=H))
    print("    status:", applied["status"])
    print("    audit chain:", step("audit verify", c.get("/api/v1/audit/verify", headers=H)))
    step("cleanup", c.delete("/api/v1/me/data", headers={**H, "X-Confirm": "delete-my-data"}))
print("smoke test passed")
