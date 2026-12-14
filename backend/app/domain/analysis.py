"""Deterministic financial analysis (the Analysis agent's tools). All numbers come from here, never from an LLM."""
import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from app.domain.normalise import norm_key
from app.infra.db import D, Repo

TWO = Decimal("0.01")


def q2(v: Decimal) -> Decimal:
    return v.quantize(TWO, rounding=ROUND_HALF_UP)


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def load_txns(repo: Repo, user_id: str, where: dict | None = None, include_duplicates: bool = False) -> list[dict]:
    rows = repo.select("transactions", user_id, where or {}, order="txn_date", desc=False)
    out = []
    for r in rows:
        if not include_duplicates and r.get("status") == "duplicate":
            continue
        d = r["txn_date"]
        out.append({**r, "txn_date": date.fromisoformat(d[:10]) if isinstance(d, str) else d, "amount": D(r["amount"])})
    return out


def period_range(period: str, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today
    if period == "last_month":
        first = today.replace(day=1)
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if period == "last_30_days":
        return today - timedelta(days=29), today
    if period == "all":
        return date(2000, 1, 1), today
    return today.replace(day=1), today  # this_month


def in_range(txns: list[dict], start: date, end: date) -> list[dict]:
    return [t for t in txns if start <= t["txn_date"] <= end]


def spend_by_category(txns: list[dict]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for t in txns:
        if t["direction"] == "debit":
            out[t["category"]] += t["amount"]
    return {k: q2(v) for k, v in sorted(out.items(), key=lambda kv: -kv[1])}


def totals(txns: list[dict]) -> dict:
    debit = sum((t["amount"] for t in txns if t["direction"] == "debit"), Decimal(0))
    credit = sum((t["amount"] for t in txns if t["direction"] == "credit"), Decimal(0))
    return {"count": len(txns), "debit": q2(debit), "credit": q2(credit), "net": q2(credit - debit)}


def summary(txns: list[dict], start: date, end: date) -> dict:
    sel = in_range(txns, start, end)
    days = (end - start).days + 1
    t = totals(sel)
    daily: dict[str, Decimal] = defaultdict(Decimal)
    for x in sel:
        if x["direction"] == "debit":
            daily[x["txn_date"].isoformat()] += x["amount"]
    by_cat = spend_by_category(sel)
    return {"start": start, "end": end, **t, "avg_daily_spend": q2(t["debit"] / days) if days else Decimal(0),
            "by_category": by_cat, "top_category": next(iter(by_cat), None),
            "daily": [{"date": k, "spend": q2(v)} for k, v in sorted(daily.items())]}


# --------------------------------------------------------------------- duplicates / anomalies / recurring
def suspect_duplicates(txns: list[dict]) -> list[list[dict]]:
    """Same day, amount, direction and merchant, still both counted. Could be a double debit or two real purchases."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in txns:
        groups[(t["txn_date"], t["amount"], t["direction"], norm_key(t["merchant"]) or t["merchant"].lower())].append(t)
    return [g for g in groups.values() if len(g) > 1]


def anomalies(txns: list[dict]) -> list[dict]:
    """Robust (median/MAD) outliers within a category, plus large one-off payments to a merchant seen once."""
    debits = [t for t in txns if t["direction"] == "debit"]
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for t in debits:
        by_cat[t["category"]].append(t)
    merchant_count: dict[str, int] = defaultdict(int)
    for t in debits:
        merchant_count[norm_key(t["merchant"]) or t["merchant"]] += 1
    out, flagged = [], set()
    for cat, rows in by_cat.items():
        for t in rows:
            peers = [float(p["amount"]) for p in rows if p["id"] != t["id"]]
            x = float(t["amount"])
            if len(peers) >= 3:
                med = median(peers)
                mad = median(abs(p - med) for p in peers)
                z = (x - med) / (1.4826 * mad) if mad > 0 else None
                if x >= 1000 and (x > 3 * med or (z is not None and z > 3.5)):
                    out.append({"txn": t, "type": "unusual", "category_median": q2(Decimal(str(med))), "ratio": round(x / med, 1) if med else None})
                    flagged.add(t["id"])
            elif x >= 10000:
                out.append({"txn": t, "type": "unusual", "category_median": None, "ratio": None})
                flagged.add(t["id"])
    for t in debits:
        if t["id"] in flagged:
            continue
        key = norm_key(t["merchant"]) or t["merchant"]
        if t["category"] == "Other":
            out.append({"txn": t, "type": "unexpected", "reason": "uncategorised"})
        elif merchant_count[key] == 1 and t["amount"] >= 3000:
            out.append({"txn": t, "type": "unexpected", "reason": "first_payment_large"})
    return out


CADENCES = [("Weekly", 7, 2), ("Monthly", 30, 5), ("Yearly", 365, 12)]  # (name, nominal days, tolerance)


def recurring(txns: list[dict], today: date, direction: str = "debit") -> list[dict]:
    """Counterparties paid (or received from) a near-constant amount at a regular interval."""
    by_m: dict[str, list[dict]] = defaultdict(list)
    for t in txns:
        if t["direction"] == direction:
            by_m[norm_key(t["merchant"]) or t["merchant"].lower()].append(t)
    out = []
    for key, rows in by_m.items():
        rows.sort(key=lambda r: r["txn_date"])
        amts = [float(r["amount"]) for r in rows]
        med = median(amts)
        same = [r for r in rows if med and abs(float(r["amount"]) - med) <= 0.05 * med]
        if len(same) < 2:
            continue
        gaps = [(b["txn_date"] - a["txn_date"]).days for a, b in zip(same, same[1:])]
        gap = median(gaps)
        cadence = next(((n, d, tol) for n, d, tol in CADENCES if abs(gap - d) <= tol), None)
        if not cadence:
            continue
        name, nominal, tol = cadence
        regular = sum(1 for g in gaps if abs(g - nominal) <= tol + 2) / len(gaps)
        conf = round(min(1.0, (0.45 + 0.15 * (len(same) - 2)) * (0.6 + 0.4 * regular)), 2)
        last = same[-1]["txn_date"]
        nxt = last + timedelta(days=7) if name == "Weekly" else add_months(last, 1 if name == "Monthly" else 12)
        out.append({"merchant": rows[-1]["merchant"], "key": key, "category": rows[-1]["category"], "amount": q2(Decimal(str(med))),
                    "cycle": name, "occurrences": len(same), "last_date": last, "next_due": nxt, "confidence": conf,
                    "txn_ids": [r["id"] for r in same]})
    return sorted(out, key=lambda r: -r["confidence"])


# --------------------------------------------------------------------- budgets
def budget_status(txns: list[dict], budgets: dict[str, Decimal], today: date, threshold: int = 80) -> dict:
    """Month-to-date spend against each limit, with a straight-line month-end projection (an estimate, not a guarantee)."""
    start = today.replace(day=1)
    spent_by = spend_by_category(in_range(txns, start, today))
    dim = calendar.monthrange(today.year, today.month)[1]
    elapsed = max(1, today.day)
    rows = []
    for cat, limit in sorted(budgets.items()):
        spent = spent_by.get(cat, Decimal(0))
        projected = q2(spent / elapsed * dim)
        pct = float(spent / limit * 100) if limit else (100.0 if spent else 0.0)
        status = "on_track"
        if limit and spent >= limit: status = "over"
        elif limit and projected > limit and elapsed >= 5: status = "will_exceed"
        elif limit and pct >= threshold: status = "near"
        left_days = dim - elapsed
        rows.append({"category": cat, "limit": limit, "spent": spent, "pct": round(pct, 1), "projected": projected,
                     "projected_overrun": max(Decimal(0), q2(projected - limit)),
                     "safe_daily": q2(max(Decimal(0), (limit - spent) / left_days)) if left_days > 0 else Decimal(0),
                     "daily_rate": q2(spent / elapsed), "status": status})
    return {"month": today.strftime("%Y-%m"), "days_elapsed": elapsed, "days_in_month": dim, "rows": rows,
            "note": "Projection = spent so far / days elapsed x days in month. An estimate from past spending, not a guarantee."}
