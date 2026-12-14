"""Goal planning (Budgeting agent): how much to save per month and where spending can be trimmed.

Estimates built from past spending. They are shown with their assumptions and never as guarantees.
"""
import math
from datetime import date, timedelta
from decimal import Decimal

from app.domain.analysis import anomalies, in_range, q2, spend_by_category
from app.infra.db import D

# Share of a category's typical monthly spend that is realistically cuttable. Health is never suggested.
CUT_LIMITS = {"Entertainment": 0.5, "Shopping": 0.4, "Other": 0.4, "Travel": 0.25, "Food": 0.15, "Bills": 0.05}


def typical_month(txns: list[dict], profile: dict, today: date) -> dict:
    start = today - timedelta(days=89)
    window = in_range(txns, start, today)
    outliers = {a["txn"]["id"] for a in anomalies(window) if a["type"] == "unusual"}
    kept = [t for t in window if t["id"] not in outliers]
    first = min((t["txn_date"] for t in window), default=today)
    span_days = min(90, max(30, (today - first).days + 1))
    months = Decimal(str(span_days / 30.44))
    by_cat = {c: q2(v / months) for c, v in spend_by_category(kept).items()}
    income_cfg = D(profile.get("monthly_income"))
    credits = [t for t in window if t["direction"] == "credit"]
    if income_cfg > 0:
        income, source = income_cfg, "profile"
    elif credits:
        credit_months = {(t["txn_date"].year, t["txn_date"].month) for t in credits}
        income, source = q2(sum((t["amount"] for t in credits), Decimal(0)) / len(credit_months)), "history"
    else:
        income, source = Decimal(0), "none"
    spend = sum(by_cat.values(), Decimal(0))
    return {"income": q2(income), "income_source": source, "by_category": by_cat, "spend": q2(spend),
            "surplus": q2(income - spend), "outliers_excluded": len(outliers), "window_days": span_days}


def goal_math(g: dict, today: date) -> dict:
    target, saved = D(g["target_amount"]), D(g["saved_amount"])
    td = date.fromisoformat(str(g["target_date"])[:10])
    remaining = max(Decimal(0), target - saved)
    days = (td - today).days
    months = max(1, math.ceil(days / 30.44)) if days > 0 else 1
    return {"id": g.get("id"), "name": g["name"], "goal_type": g.get("goal_type", "Other"), "target": target, "saved": saved,
            "target_date": td, "remaining": remaining, "months": months, "past_due": days < 0, "done": remaining == 0,
            "required_monthly": q2(remaining / months) if remaining else Decimal(0),
            "progress_pct": round(float(saved / target * 100), 1) if target else 0.0}


def plan_goals(goals: list[dict], base: dict, today: date) -> dict:
    items = [goal_math(g, today) for g in goals]
    active = [g for g in items if not g["done"]]
    required = sum((g["required_monthly"] for g in active), Decimal(0))
    remaining = sum((g["remaining"] for g in active), Decimal(0))
    free = max(Decimal(0), base["surplus"])
    gap = max(Decimal(0), required - free)
    caps = []
    for cat, pct in CUT_LIMITS.items():
        cur = base["by_category"].get(cat, Decimal(0))
        cap = q2(cur * Decimal(str(pct)))
        if cap > 0:
            caps.append({"category": cat, "current": cur, "cap": cap, "pct": pct})
    total_cap = sum((c["cap"] for c in caps), Decimal(0))
    share = Decimal(0) if (gap == 0 or total_cap == 0) else min(Decimal(1), gap / total_cap)
    cuts = []
    if gap > 0:
        for c in caps:
            cut = min(c["cap"], (c["cap"] * share / 10).quantize(Decimal(1)) * 10)  # round to nearest 10
            if cut > 0:
                cuts.append({"category": c["category"], "current": c["current"], "cut": cut, "new_limit": c["current"] - cut,
                             "cut_pct": round(float(cut / c["current"] * 100)) if c["current"] else 0})
        cuts.sort(key=lambda c: -c["cut"])
    cut_total = sum((c["cut"] for c in cuts), Decimal(0))
    shortfall = max(Decimal(0), gap - cut_total - 10)
    max_monthly = free + total_cap
    earliest = today + timedelta(days=math.ceil(float(remaining / max_monthly) * 30.44)) if remaining > 0 and max_monthly > 0 else None
    at_current = today + timedelta(days=math.ceil(float(remaining / free) * 30.44)) if remaining > 0 and free > 0 else None
    return {"goals": items, "required_monthly": q2(required), "free_surplus": q2(free), "gap": q2(gap), "on_track": gap == 0,
            "cuts": cuts, "cut_total": q2(cut_total), "shortfall": q2(shortfall), "earliest_date": earliest,
            "date_at_current_surplus": at_current,
            "note": "Estimates from your past spending, not guarantees and not investment advice."}
