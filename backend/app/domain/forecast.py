"""Cash-flow forecast, financial-health score and what-if scenarios.

Method (transparent, no model training): expected daily balance = opening balance + expected income
(detected monthly credits) - scheduled recurring payments - typical day-to-day spending. The uncertainty band comes
from a seeded bootstrap of the user's own past daily spending, so results are repeatable. With under
30 days of history the forecast is labelled low-confidence. Always an estimate, never a guarantee.
"""
import random
from datetime import date, timedelta
from decimal import Decimal
from statistics import mean, pstdev

from app.domain.analysis import add_months, anomalies, budget_status, in_range, q2, recurring, spend_by_category
from app.domain.models import ScenarioIn
from app.infra.db import D

PATHS = 400
MIN_HISTORY_DAYS = 30


def _baseline_daily(txns: list[dict], today: date, exclude_ids: set[str]) -> tuple[list[float], int]:
    start = today - timedelta(days=59)
    window = in_range(txns, start, today)
    first = min((t["txn_date"] for t in window), default=today)
    span = (today - max(first, start)).days + 1
    outliers = {a["txn"]["id"] for a in anomalies(window) if a["type"] == "unusual"}
    per_day: dict[date, float] = {}
    for t in window:
        if t["direction"] == "debit" and t["id"] not in exclude_ids and t["id"] not in outliers:
            per_day[t["txn_date"]] = per_day.get(t["txn_date"], 0.0) + float(t["amount"])
    series = [per_day.get(max(first, start) + timedelta(days=i), 0.0) for i in range(span)]
    return series, span


def _occurrences(item: dict, start: date, end: date) -> list[date]:
    d, out = item["next_due"], []
    while d <= end and len(out) < 60:
        if d >= start:
            out.append(d)
        d = d + timedelta(days=7) if item["cycle"] == "Weekly" else add_months(d, 1 if item["cycle"] == "Monthly" else 12)
    return out


def forecast(txns: list[dict], profile: dict, tracked: list[dict], today: date, scenario: ScenarioIn | None = None) -> dict:
    sc = scenario or ScenarioIn()
    horizon = sc.horizon_days
    end = today + timedelta(days=horizon)
    debit_rec = [r for r in recurring(txns, today) if r["confidence"] >= 0.5]
    credit_rec = [r for r in recurring(txns, today, "credit") if r["confidence"] >= 0.5]
    rec_ids = {i for r in debit_rec for i in r["txn_ids"]}
    series, span = _baseline_daily(txns, today, rec_ids)

    # scheduled outflows: detected recurring + the user's tracked bills (tracked wins on name clash)
    sched: dict[date, Decimal] = {}
    names = set()
    for item in tracked:
        names.add(item["name"].lower())
        row = {"next_due": date.fromisoformat(str(item["next_due"])[:10]), "cycle": item["cycle"]}
        for d in _occurrences(row, today + timedelta(days=1), end):
            sched[d] = sched.get(d, Decimal(0)) + D(item["amount"])
    for r in debit_rec:
        if r["merchant"].lower() in names or any(r["merchant"].lower() in n for n in names):
            continue
        for d in _occurrences(r, today + timedelta(days=1), end):
            sched[d] = sched.get(d, Decimal(0)) + r["amount"]
    inflow: dict[date, Decimal] = {}
    factor_in = Decimal(str(1 + sc.income_change_pct / 100))
    for r in credit_rec:
        for d in _occurrences(r, today + timedelta(days=1), end):
            inflow[d] = inflow.get(d, Decimal(0)) + r["amount"] * factor_in
    if not credit_rec and D(profile.get("monthly_income")) > 0:  # no detected salary: assume income on the 1st
        d = add_months(today.replace(day=1), 1)
        while d <= end:
            inflow[d] = inflow.get(d, Decimal(0)) + D(profile["monthly_income"]) * factor_in
            d = add_months(d, 1)
    for e in sc.extra_expenses:
        try:
            d = date.fromisoformat(str(e["date"]))
            if today < d <= end:
                sched[d] = sched.get(d, Decimal(0)) + D(e["amount"])
        except (KeyError, ValueError):
            continue

    # what-if: category cuts scale the baseline daily spend by the spend-weighted share removed
    window_spend = spend_by_category([t for t in in_range(txns, today - timedelta(days=59), today) if t["id"] not in rec_ids])
    total = sum(window_spend.values(), Decimal(0))
    scale = 1.0
    if total > 0:
        scale -= sum(float(window_spend.get(c, 0) / total) * min(max(p, 0), 100) / 100 for c, p in sc.category_cuts_pct.items())

    rng = random.Random(42)
    samples = series or [0.0]
    paths = [[0.0] * horizon for _ in range(PATHS)]
    for p in paths:
        acc = 0.0
        for i in range(horizon):
            acc += rng.choice(samples) * scale
            p[i] = acc
    opening = profile.get("current_balance")
    have_balance = opening is not None
    start_bal = float(D(opening)) if have_balance else 0.0
    days, run_sched, run_in = [], 0.0, 0.0
    stress_day = expected_low = None
    for i in range(horizon):
        d = today + timedelta(days=i + 1)
        run_sched += float(sched.get(d, 0))
        run_in += float(inflow.get(d, 0))
        col = sorted(p[i] for p in paths)
        lo_spend, mid_spend, hi_spend = col[int(0.1 * PATHS)], col[PATHS // 2], col[int(0.9 * PATHS) - 1]
        base = start_bal + run_in - run_sched
        row = {"date": d.isoformat(), "expected": round(base - mid_spend, 2), "low": round(base - hi_spend, 2), "high": round(base - lo_spend, 2)}
        days.append(row)
        if have_balance and stress_day is None and row["low"] < 0:
            stress_day = d.isoformat()
    if days:
        expected_low = min(days, key=lambda r: r["expected"])
    confidence = "low" if span < MIN_HISTORY_DAYS or len(series) < MIN_HISTORY_DAYS else "medium"
    return {
        "horizon_days": horizon, "opening_balance": float(start_bal) if have_balance else None,
        "needs_opening_balance": not have_balance, "confidence": confidence,
        "daily_discretionary_mean": round(mean(samples), 2), "history_days_used": span,
        "scheduled_outflows": [{"date": d.isoformat(), "amount": q2(a)} for d, a in sorted(sched.items())],
        "expected_inflows": [{"date": d.isoformat(), "amount": q2(a)} for d, a in sorted(inflow.items())],
        "days": days,
        "lowest_expected": expected_low,
        "first_possible_shortfall": stress_day,  # first day the pessimistic (P10) path dips below zero
        "end_expected": days[-1]["expected"] if days else None,
        "assumptions": ["Typical daily spending repeats from the last 60 days (one-off large payments excluded).",
                        "Recurring bills and salary recur on their detected cadence.",
                        "Band is the 10th-90th percentile of 400 resampled spending paths. An estimate, not a guarantee."],
    }


def what_if(txns, profile, tracked, today, scenario: ScenarioIn) -> dict:
    base = forecast(txns, profile, tracked, today, ScenarioIn(horizon_days=scenario.horizon_days))
    alt = forecast(txns, profile, tracked, today, scenario)

    def lo(f): return f["lowest_expected"]["expected"] if f["lowest_expected"] else None
    delta = (alt["end_expected"] - base["end_expected"]) if base["end_expected"] is not None and alt["end_expected"] is not None else None
    return {"baseline": base, "scenario": alt,
            "delta_end_balance": round(delta, 2) if delta is not None else None,
            "baseline_lowest": lo(base), "scenario_lowest": lo(alt),
            "baseline_first_shortfall": base["first_possible_shortfall"], "scenario_first_shortfall": alt["first_possible_shortfall"]}


def health(txns: list[dict], profile: dict, budgets: dict[str, Decimal], tracked: list[dict], today: date) -> dict:
    """0-100 score from five transparent factors. Each factor reports its raw value and its points."""
    start = today - timedelta(days=89)
    window = in_range(txns, start, today)
    first = min((t["txn_date"] for t in window), default=today)
    months = max(1.0, min(3.0, ((today - first).days + 1) / 30.44))
    spend = float(sum((t["amount"] for t in window if t["direction"] == "debit"), Decimal(0))) / months
    income_cfg = float(D(profile.get("monthly_income")))
    credit = float(sum((t["amount"] for t in window if t["direction"] == "credit"), Decimal(0))) / months
    income = income_cfg or credit
    factors = []

    def add(key, label, value, points, weight, detail):
        factors.append({"key": key, "label": label, "value": value, "points": round(points, 1), "weight": weight, "detail": detail})

    if income > 0:
        rate = (income - spend) / income
        add("savings_rate", "Savings rate", round(rate * 100, 1), max(0, min(100, rate / 0.30 * 100)), 0.30, "30% saved scores 100")
    else:
        add("savings_rate", "Savings rate", None, 50, 0.30, "Set your monthly income to score this")
    bal = profile.get("current_balance")
    daily = spend / 30.44 if spend else 0
    if bal is not None and daily > 0:
        buf = float(D(bal)) / daily
        add("buffer_days", "Cash buffer (days of spending)", round(buf, 1), max(0, min(100, buf / 60 * 100)), 0.25, "60 days of cover scores 100")
    else:
        add("buffer_days", "Cash buffer (days of spending)", None, 50, 0.25, "Add your current balance to score this")
    committed = sum((D(i["amount"]) * (Decimal(4.33) if i["cycle"] == "Weekly" else Decimal(1) if i["cycle"] == "Monthly" else Decimal(1) / 12)
                     for i in tracked), Decimal(0))
    if income > 0:
        ratio = float(committed) / income
        add("commitments", "Fixed commitments / income", round(ratio * 100, 1), max(0, min(100, (0.6 - ratio) / 0.6 * 100)), 0.20, "Under 60% of income; lower is better")
    else:
        add("commitments", "Fixed commitments / income", None, 50, 0.20, "Set your monthly income to score this")
    bs = budget_status(txns, budgets, today, int(profile.get("alert_threshold") or 80))["rows"]
    if bs:
        ok = sum(1 for r in bs if r["status"] in ("on_track", "near")) / len(bs)
        add("budget_adherence", "Budgets on track", round(ok * 100), ok * 100, 0.15, "Share of budgets not over or heading over")
    else:
        add("budget_adherence", "Budgets on track", None, 50, 0.15, "Set budgets to score this")
    weekly: dict[int, float] = {}
    for t in window:
        if t["direction"] == "debit":
            weekly[(t["txn_date"] - start).days // 7] = weekly.get((t["txn_date"] - start).days // 7, 0.0) + float(t["amount"])
    vals = list(weekly.values())
    if len(vals) >= 4 and mean(vals) > 0:
        cv = pstdev(vals) / mean(vals)
        add("volatility", "Spending steadiness", round(cv, 2), max(0, min(100, (1.0 - cv) * 100)), 0.10, "Lower week-to-week swings score higher")
    else:
        add("volatility", "Spending steadiness", None, 50, 0.10, "Needs 4+ weeks of history")
    score = round(sum(f["points"] * f["weight"] for f in factors))
    band = "healthy" if score >= 70 else "watch" if score >= 45 else "stressed"
    drivers = sorted(factors, key=lambda f: (f["points"] - 50) * f["weight"])
    return {"score": score, "band": band, "factors": factors,
            "weakest": [f["label"] for f in drivers[:2]], "strongest": [f["label"] for f in drivers[-2:][::-1]],
            "note": "A transparent estimate from past activity. Not financial advice."}
