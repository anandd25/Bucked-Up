"""Alert generation (Analysis + Reminder agents). Stable ids let a dismissal survive recomputation."""
from datetime import date, timedelta
from decimal import Decimal

from app.domain.analysis import add_months, anomalies, budget_status, recurring, suspect_duplicates
from app.infra.db import D

SEV = {"high": 0, "medium": 1, "low": 2}


def _inr(v) -> str:
    v = D(v)
    return f"₹{v:,.0f}"


def reminder_date(item: dict) -> date:
    return date.fromisoformat(str(item["next_due"])[:10]) - timedelta(days=int(item.get("remind_days_before") or 0))


def build_alerts(txns: list[dict], budgets: dict[str, Decimal], tracked: list[dict], profile: dict, today: date) -> list[dict]:
    out: list[dict] = []
    ids = lambda ts: [t["id"] for t in ts]  # noqa: E731

    flagged = anomalies(txns)
    for a in flagged:
        t = a["txn"]
        if a["type"] == "unusual":
            ratio = f", {a['ratio']}x your usual {t['category']} payment" if a.get("ratio") else ""
            out.append({"id": f"unusual:{t['id']}", "type": "unusual", "severity": "high" if t["amount"] >= 10000 else "medium",
                        "date": t["txn_date"], "title": f"Unusually large {t['category']} expense: {t['merchant']}",
                        "summary": f"{_inr(t['amount'])} on {t['txn_date']}{ratio}",
                        "explain": ["Compared with your other payments in the same category.", "Don't recognise it? Check your UPI app or bank."],
                        "txn_ids": [t["id"]], "actions": ["view_transactions", "dismiss"]})
        elif a.get("reason") != "uncategorised":
            out.append({"id": f"unexpected:{t['id']}", "type": "unexpected", "severity": "low",
                        "date": t["txn_date"], "title": "Large one-off payment: " + t["merchant"],
                        "summary": f"{_inr(t['amount'])} on {t['txn_date']}, first payment to this merchant",
                        "explain": ["Valid? Dismiss it.", "Not yours? Contact your bank. Never share your PIN or OTP."],
                        "txn_ids": [t["id"]], "actions": ["view_transactions", "dismiss"]})
    # Uncategorised rows become ONE alert: a real statement can have hundreds, and one alert each would bury the useful ones.
    unknown = [a["txn"] for a in flagged if a.get("reason") == "uncategorised"]
    if unknown:
        total = sum((D(t["amount"]) for t in unknown), Decimal(0))
        latest = max(t["txn_date"] for t in unknown)
        out.append({"id": f"uncategorised:{len(unknown)}:{latest}", "type": "unexpected", "severity": "medium" if len(unknown) >= 10 else "low",
                    "date": latest, "title": f"{len(unknown)} payment{'s' if len(unknown) != 1 else ''} not categorised",
                    "summary": f"{_inr(total)} filed under Other",
                    "explain": ["AI categorise (Transactions page or the copilot) suggests categories; you approve before anything changes.",
                                "Transfers to people stay in Other unless the UPI note says what they were for."],
                    "txn_ids": ids(unknown)[:200], "actions": ["ai_categorise", "dismiss"]})

    for g in suspect_duplicates(txns):
        t = g[0]
        out.append({"id": "duplicate:" + "+".join(sorted(ids(g))), "type": "duplicate", "severity": "medium", "date": t["txn_date"],
                    "title": f"Possible duplicate: {t['merchant']} {_inr(t['amount'])}", "summary": f"{len(g)} identical payments on {t['txn_date']}",
                    "explain": [f"{len(g)} payments share the same date, amount and merchant.", "Marked copies stay listed but leave totals."],
                    "txn_ids": ids(g), "actions": ["mark_duplicate", "dismiss"],
                    "data": {"overcount": D(t["amount"]) * (len(g) - 1)}})

    names = [i["name"].lower() for i in tracked]
    for r in recurring(txns, today):
        if any(r["merchant"].lower() in n or n in r["merchant"].lower() for n in names):
            continue
        out.append({"id": f"recurring:{r['key']}|{r['amount']}", "type": "recurring", "severity": "low", "date": r["last_date"],
                    "title": f"Recurring payment detected: {r['merchant']}", "summary": f"{_inr(r['amount'])} {r['cycle'].lower()}, seen {r['occurrences']} times, not tracked yet",
                    "explain": [f"Same amount to {r['merchant']} on a {r['cycle'].lower()} cycle.", "Track it to get a reminder before the next charge."],
                    "txn_ids": r["txn_ids"], "actions": ["track_recurring", "dismiss"],
                    "data": {"merchant": r["merchant"], "amount": r["amount"], "cycle": r["cycle"], "next_due": r["next_due"], "category": r["category"]}})

    threshold = int(profile.get("alert_threshold") or 80)
    for row in budget_status(txns, budgets, today, threshold)["rows"]:
        if not row["limit"] or row["status"] == "on_track":
            continue
        s = row["status"]
        out.append({"id": f"budget:{row['category']}:{today:%Y-%m}:{s}", "type": "budget", "severity": "high" if s == "over" else "medium",
                    "date": today,
                    "title": {"over": f"{row['category']} budget exceeded", "near": f"{row['category']} spending is near its limit",
                              "will_exceed": f"{row['category']} is on pace to exceed its budget"}[s],
                    "summary": f"{_inr(row['spent'])} of {_inr(row['limit'])} used ({row['pct']:.0f}%)"
                               + (f", projected {_inr(row['projected'])}" if s == "will_exceed" else ""),
                    "explain": [f"Alert threshold is {threshold}%.", f"Stay under {_inr(row['safe_daily'])}/day to be safe." if row["safe_daily"] else "Consider raising the limit.",
                                "Estimate: spent / days elapsed x days in month."],
                    "txn_ids": [], "actions": ["view_budgets", "dismiss"], "data": {"category": row["category"]}})

    for item in tracked:
        if not item.get("remind_enabled", True):
            continue
        due = date.fromisoformat(str(item["next_due"])[:10])
        if reminder_date(item) > today:
            continue
        d = (due - today).days
        out.append({"id": f"reminder:{item['id']}:{due}", "type": "reminder", "severity": "high" if d < 0 else "medium" if d <= 1 else "low",
                    "date": reminder_date(item),
                    "title": f"{item['name']} is overdue" if d < 0 else f"{item['name']} is due today" if d == 0 else f"{item['name']} is due in {d} day{'s' if d > 1 else ''}",
                    "summary": f"{_inr(item['amount'])} {str(item['cycle']).lower()} {item['kind']}, due {due}",
                    "explain": ["Pay it yourself in your UPI app, then mark it as paid.", "This system never makes payments."],
                    "txn_ids": [], "actions": ["mark_paid", "dismiss"], "data": {"recurring_id": item["id"]}})
    out.sort(key=lambda a: str(a["date"]), reverse=True)  # newest first...
    out.sort(key=lambda a: SEV[a["severity"]])  # ...then by severity (stable)
    return out
