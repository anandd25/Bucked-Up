"""Tool registry: the only way the orchestrator can reach data or prepare changes (function calling, MCP-style).

Six agents, as in the LAGCHAIN architecture:
  1 Transaction Processing   2 Categorisation   3 Analysis & Anomaly   4 Budgeting & Goals   5 Reminder
  6 Verifier & Guardrail (not callable: it checks every tool call, result and reply inside the orchestrator).

Rules every tool follows:
* The user id is injected by the server, never taken from the model, so a tool can only see the signed-in user's rows.
* Arguments are validated with pydantic before anything runs. Unknown tools and bad arguments return an error, not an exception.
* "read" tools compute every number in Python/SQL. "propose" tools never write: they return a change that becomes a pending
  proposal, applied only after the user approves it (services.proposals). No tool can pay, transfer or move money.
"""
import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.config import CATEGORIES
from app.container import Container
from app.core.errors import AppError
from app.core.serialize import api_safe
from app.domain import analysis, forecast as fc
from app.domain.categorise import rule_matches
from app.domain.fmt import inr
from app.domain.models import Period, ScenarioIn
from app.domain.normalise import norm_key
from app.infra.db import D
from app.services.ledger import Ledger
from app.services.planning import Planning
from app.services.proposals import Proposals

log = logging.getLogger("tools")

AGENTS = {"processing": "Transaction Processing", "categorisation": "Categorisation", "analysis": "Analysis & Anomaly",
          "budgeting": "Budgeting & Goals", "reminder": "Reminder", "verifier": "Verifier & Guardrail"}
PERIOD_LABEL = {"today": "today", "this_week": "this week", "this_month": "this month", "last_month": "last month",
                "last_30_days": "in the last 30 days", "all": "in total"}
MAX_TABLE_ROWS = 25


@dataclass
class Ctx:
    c: Container
    ledger: Ledger
    planning: Planning
    proposals: Proposals
    today: date
    message: str = ""


class ToolError(Exception):
    """A user-facing problem with a tool call (bad id, nothing matched). Sent back to the model so it can adjust."""


# ====================================================================== argument models
def _category(v: str | None, allow_income: bool = True) -> str | None:
    if v is None or str(v).strip() == "":
        return None
    m = next((c for c in CATEGORIES if c.lower() == str(v).strip().lower()), None)
    if not m or (m == "Income" and not allow_income):
        raise ValueError(f"category must be one of {[c for c in CATEGORIES if allow_income or c != 'Income']}")
    return m


class Args(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @field_validator("category", check_fields=False)
    @classmethod
    def check_category(cls, v):
        return _category(v, allow_income=cls.__name__ != "SetBudgetArgs")


class RangeArgs(Args):
    period: Period | None = Field(None, description="Named period. Ignored if start_date/end_date are given.")
    start_date: date | None = Field(None, description="YYYY-MM-DD, inclusive")
    end_date: date | None = Field(None, description="YYYY-MM-DD, inclusive")


class SearchArgs(RangeArgs):
    text: str | None = Field(None, max_length=60, description="Merchant name or words to match, e.g. 'swiggy'")
    category: str | None = Field(None, description=f"One of {CATEGORIES}")
    direction: Literal["debit", "credit"] | None = Field(None, description="debit = money spent, credit = money received")
    min_amount: float | None = Field(None, ge=0)
    max_amount: float | None = Field(None, ge=0)
    status: Literal["ok", "needs_review", "duplicate"] | None = None
    sort: Literal["newest", "oldest", "largest", "smallest"] = "newest"
    limit: int = Field(10, ge=1, le=MAX_TABLE_ROWS)


class SummaryArgs(RangeArgs):
    category: str | None = Field(None, description=f"One of {CATEGORIES}")
    merchant: str | None = Field(None, max_length=60)


class TopMerchantsArgs(RangeArgs):
    direction: Literal["debit", "credit"] = "debit"
    limit: int = Field(5, ge=1, le=10)


class CompareArgs(Args):
    period_a: Period = Field("this_month", description="The period to evaluate, e.g. this_month")
    period_b: Period = Field("last_month", description="The period to compare against, e.g. last_month")
    category: str | None = None
    merchant: str | None = Field(None, max_length=60)


class DaysArgs(Args):
    days: int = Field(90, ge=7, le=365, description="Look-back window in days")


class UpcomingArgs(Args):
    days: int = Field(14, ge=1, le=60, description="Look-ahead window in days")


class HorizonArgs(Args):
    horizon_days: int = Field(30, ge=7, le=90)


class WhatIfArgs(Args):
    category_cuts_pct: dict[str, float] = Field(default_factory=dict, description="e.g. {\"Entertainment\": 50} to cut 50%")
    extra_expense_amount: float | None = Field(None, gt=0, le=1e9, description="A one-off purchase to test")
    extra_expense_label: str | None = Field(None, max_length=40)
    extra_expense_date: date | None = None
    income_change_pct: float = Field(0, ge=-100, le=100)
    horizon_days: int = Field(30, ge=7, le=90)

    @field_validator("category_cuts_pct")
    @classmethod
    def _cuts(cls, v):
        out = {}
        for k, pct in (v or {}).items():
            if not 0 <= float(pct) <= 100:
                raise ValueError("cut percentages must be between 0 and 100")
            out[_category(k, allow_income=False)] = float(pct)
        return out


class SetBudgetArgs(Args):
    category: str = Field(description=f"One of {[c for c in CATEGORIES if c != 'Income']}")
    limit_amount: float = Field(ge=0, le=1e8, description="Monthly limit in rupees")


class RecatMerchantArgs(Args):
    merchant: str = Field(min_length=2, max_length=60, description="Merchant name as it appears in transactions")
    category: str = Field(description=f"One of {CATEGORIES}")


class RecatTxnArgs(Args):
    txn_ids: list[str] = Field(min_length=1, max_length=50, description="Transaction ids from search_transactions")
    category: str = Field(description=f"One of {CATEGORIES}")


class TxnIdsArgs(Args):
    txn_ids: list[str] = Field(min_length=1, max_length=50, description="Transaction ids (the extra copies only)")


class ReminderArgs(Args):
    name: str = Field(min_length=1, max_length=80)
    amount: float = Field(ge=0, le=1e9)
    next_due: date
    cycle: Literal["Weekly", "Monthly", "Yearly"] = "Monthly"
    kind: Literal["bill", "subscription", "deadline"] = "bill"
    group: Literal["Needs", "Entertainment", "Finance", "Other"] = "Other"


class MarkPaidArgs(Args):
    name: str | None = Field(None, max_length=80, description="Bill or subscription name")
    recurring_id: str | None = None


# ====================================================================== helpers
def _range(ctx: Ctx, a: RangeArgs, default: str = "this_month") -> tuple[date, date, str]:
    if a.start_date or a.end_date:
        end = a.end_date or ctx.today
        start = a.start_date or end.replace(day=1)
        if start > end:
            start, end = end, start
        if (end - start).days > 3 * 366:
            raise ToolError("Please use a range of three years or less.")
        return start, end, f"from {start.isoformat()} to {end.isoformat()}"
    p = a.period or default
    start, end = analysis.period_range(p, ctx.today)
    return start, end, PERIOD_LABEL[p]


def _row(t: dict) -> dict:
    return {"id": t["id"], "date": t["txn_date"].isoformat(), "merchant": t["merchant"], "amount": t["amount"],
            "direction": t["direction"], "category": t["category"], "status": t.get("status", "ok")}


def _merchant_filter(rows: list[dict], text: str) -> list[dict]:
    ql, key = text.lower().strip(), norm_key(text)
    return [r for r in rows if ql in r["merchant"].lower() or (key and rule_matches(norm_key(r["merchant"]) or "", key))]


def _short_date(d: str) -> str:
    try:
        return date.fromisoformat(d[:10]).strftime("%d %b")
    except ValueError:
        return d


def _lines(rows: list[dict], n: int = 5) -> str:
    return "\n".join(f"• {_short_date(r['date'])} {r['merchant']} {'-' if r['direction'] == 'debit' else '+'}{inr(r['amount'])} ({r['category']})"
                     for r in rows[:n])


def _sum(rows: list[dict], direction: str) -> Decimal:
    return analysis.q2(sum((r["amount"] for r in rows if r["direction"] == direction), Decimal(0)))


GENERIC_WORDS = {"upi", "india", "pvt", "ltd", "limited", "the", "and", "pay", "payment", "payments", "bill", "bills", "store", "shop",
                 "online", "services", "service", "order", "bank", "corp", "for", "from", "with", "money", "unknown", "merchant",
                 "hdfc", "icici", "axis", "sbi", "yes", "rent", "salary", "transfer", "recharge"}


def find_merchant_in_text(txns: list[dict], text: str) -> str | None:
    """A merchant from the user's own ledger named in the message ("how much on swiggy?"). Used by the rule-based fallback."""
    words = set(re.findall(r"[a-z0-9]+", (text or "").lower()))
    best: tuple[int, str] | None = None
    for t in sorted(txns, key=lambda x: x["txn_date"]):
        toks = [w for w in re.findall(r"[a-z]+", t["merchant"].lower()) if len(w) >= 3 and w not in GENERIC_WORDS]
        if toks and toks[0] in words and (best is None or len(toks[0]) >= best[0]):
            best = (len(toks[0]), t["merchant"])
    return best[1] if best else None


# ====================================================================== registry
@dataclass(frozen=True)
class Tool:
    name: str
    agent: str
    kind: Literal["read", "propose"]
    description: str
    args: type[Args]
    fn: Callable[[Ctx, str, Any], dict]


TOOLS: dict[str, Tool] = {}


def tool(name: str, agent: str, kind: Literal["read", "propose"], description: str, args: type[Args] = Args):
    assert agent in AGENTS and agent != "verifier"

    def deco(fn):
        TOOLS[name] = Tool(name, agent, kind, description, args, fn)
        return fn
    return deco


# ---------------------------------------------------------------- 1. Transaction Processing
@tool("list_imports", "processing", "read", "Recent statement imports: file, status, rows added, skipped and quarantined.")
def list_imports(ctx: Ctx, uid: str, a: Args) -> dict:
    rows = ctx.c.repo.select("imports", uid, order="created_at", desc=True, limit=10)
    items = [{"file": r.get("file_name"), "status": r.get("status"), "added": r.get("added"), "skipped": r.get("skipped"),
              "quarantined": len(r.get("quarantine") or []), "at": str(r.get("created_at", ""))[:10]} for r in rows]
    text = ("Recent imports:\n" + "\n".join(f"• {i['file']} ({i['status']}): {i['added'] or 0} added, {i['skipped'] or 0} skipped, "
                                            f"{i['quarantined']} unreadable" for i in items[:5])) if items else "You haven't imported any statements yet."
    return {"data": {"imports": items}, "text": text}


@tool("review_queue", "processing", "read",
      "Transactions that need the user's attention: low-confidence categories, missing fields, and unreadable rows from imports.")
def review_queue(ctx: Ctx, uid: str, a: Args) -> dict:
    rows = [r for r in ctx.ledger.all(uid) if r.get("status") == "needs_review"]
    by_m: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_m[r["merchant"]].append(r)
    groups = sorted(({"merchant": m, "count": len(v), "total": _sum(v, "debit") + _sum(v, "credit"), "category": v[0]["category"],
                      "flags": sorted({f for x in v for f in (x.get("flags") or [])}), "txn_ids": [x["id"] for x in v][:20]}
                     for m, v in by_m.items()), key=lambda g: -g["count"])
    quarantined = sum(len(i.get("quarantine") or []) for i in ctx.c.repo.select("imports", uid, order="created_at", desc=True, limit=5))
    text = (f"{len(rows)} transaction(s) need review" + (":\n" + "\n".join(f"• {g['merchant']}: {g['count']} txn, {inr(g['total'])}, now {g['category']}"
                                                                       for g in groups[:6]) if groups else "."))
    if quarantined:
        text += f"\n{quarantined} row(s) from recent imports couldn't be read."
    return {"data": {"needs_review": len(rows), "groups": groups[:15], "quarantined_rows": quarantined}, "text": text}


@tool("propose_mark_duplicate", "processing", "propose",
      "Prepare marking transactions as duplicates so they stop counting in totals. Pass only the EXTRA copies, never the original.", TxnIdsArgs)
def propose_mark_duplicate(ctx: Ctx, uid: str, a: TxnIdsArgs) -> dict:
    found = [ctx.c.repo.get("transactions", uid, i) for i in dict.fromkeys(a.txn_ids)]
    rows = [r for r in found if r and r.get("status") != "duplicate"]
    if not rows:
        raise ToolError("None of those transaction ids exist or they are already marked as duplicates.")
    total = analysis.q2(sum((D(r["amount"]) for r in rows), Decimal(0)))
    names = ", ".join(sorted({r["merchant"] for r in rows}))
    return {"data": {"txn_count": len(rows), "total": total, "merchants": names, "needs_user_approval": True},
            "text": f"Mark {len(rows)} {names} payment(s) totalling {inr(total)} as duplicates?",
            "proposals": [{"type": "mark_duplicate", "payload": {"txn_ids": [r["id"] for r in rows]},
                           "reason": f"Mark {len(rows)} {names} payment(s) ({inr(total)}) as duplicates"}]}


# ---------------------------------------------------------------- 2. Categorisation
@tool("category_breakdown", "categorisation", "read", "Spending split by category for a period, with share of total and transaction counts.", RangeArgs)
def category_breakdown(ctx: Ctx, uid: str, a: RangeArgs) -> dict:
    start, end, label = _range(ctx, a)
    sel = [t for t in analysis.in_range(ctx.ledger.all(uid), start, end) if t["direction"] == "debit"]
    by = analysis.spend_by_category(sel)
    total = analysis.q2(sum(by.values(), Decimal(0)))
    counts = defaultdict(int)
    for t in sel:
        counts[t["category"]] += 1
    rows = [{"category": k, "spent": v, "share_pct": round(float(v / total * 100), 1) if total else 0, "count": counts[k]} for k, v in by.items()]
    check = total == _sum(sel, "debit")
    text = f"Spending {label}: {inr(total)}" + (".\n" + "\n".join(f"• {r['category']}: {inr(r['spent'])} ({r['share_pct']:.0f}%)" for r in rows[:8])
                                               if rows else ". No spending recorded.")
    return {"data": {"period": label, "total": total, "categories": rows, "check_ok": check}, "text": text}


@tool("list_category_rules", "categorisation", "read", "Merchant-to-category rules learned from the user's corrections.")
def list_category_rules(ctx: Ctx, uid: str, a: Args) -> dict:
    rules = [{"merchant_pattern": r["pattern"], "category": r["category"], "source": r.get("source", "user")}
             for r in ctx.c.repo.select("merchant_rules", uid, limit=50)]
    text = ("Rules I've learned from you:\n" + "\n".join(f"• {r['merchant_pattern']} → {r['category']}" for r in rules[:10])) if rules \
        else "I haven't learned any category rules yet. Correct a category once and I'll remember it."
    return {"data": {"rules": rules}, "text": text}


@tool("propose_recategorise_merchant", "categorisation", "propose",
      "Prepare moving ALL transactions of a merchant to a category, and remember it for future imports.", RecatMerchantArgs)
def propose_recategorise_merchant(ctx: Ctx, uid: str, a: RecatMerchantArgs) -> dict:
    rows = _merchant_filter(ctx.ledger.all(uid, include_duplicates=True), a.merchant)
    if not rows:
        raise ToolError(f"No transactions match the merchant '{a.merchant}'. Use search_transactions to find the exact name.")
    merchant = rows[-1]["merchant"]
    if all(r["category"] == a.category for r in rows):
        raise ToolError(f"All {merchant} transactions are already in {a.category}.")
    total = analysis.q2(sum((r["amount"] for r in rows), Decimal(0)))
    current = sorted({r["category"] for r in rows})
    return {"data": {"merchant": merchant, "txn_count": len(rows), "total": total, "from": current, "to": a.category, "needs_user_approval": True},
            "text": f"Move {len(rows)} {merchant} transaction(s) ({inr(total)}) from {', '.join(current)} to {a.category} and remember it?",
            "proposals": [{"type": "recategorise", "payload": {"merchant": merchant, "category": a.category, "txn_ids": [r["id"] for r in rows][:500]},
                           "reason": f"Recategorise {merchant} as {a.category} ({len(rows)} txn)"}]}


@tool("propose_recategorise_transactions", "categorisation", "propose",
      "Prepare changing the category of specific transactions only (no merchant rule). Get ids from search_transactions.", RecatTxnArgs)
def propose_recategorise_transactions(ctx: Ctx, uid: str, a: RecatTxnArgs) -> dict:
    found = [ctx.c.repo.get("transactions", uid, i) for i in dict.fromkeys(a.txn_ids)]
    rows = [r for r in found if r and r["category"] != a.category]
    if not rows:
        raise ToolError("Those transaction ids don't exist or are already in that category.")
    total = analysis.q2(sum((D(r["amount"]) for r in rows), Decimal(0)))
    desc = ", ".join(f"{r['merchant']} {str(r['txn_date'])[:10]}" for r in rows[:3]) + (" and more" if len(rows) > 3 else "")
    return {"data": {"txn_count": len(rows), "total": total, "to": a.category, "needs_user_approval": True},
            "text": f"Move {len(rows)} transaction(s) ({desc}, {inr(total)}) to {a.category}?",
            "proposals": [{"type": "recategorise_txns", "payload": {"txn_ids": [r["id"] for r in rows], "category": a.category},
                           "reason": f"Move {len(rows)} transaction(s) ({desc}) to {a.category}"}]}


@tool("propose_ai_categorise", "categorisation", "propose",
      "Run the AI categoriser on uncategorised ('Other'), low-confidence and needs-review transactions and prepare ONE change "
      "with its suggested categories. Use for 'categorise my Other transactions', 'fix my categories'.")
def propose_ai_categorise(ctx: Ctx, uid: str, a: Args) -> dict:
    groups = ctx.ledger.ai_suggestions(uid)
    if not groups:
        raise ToolError("Nothing to recategorise: no transactions are uncategorised or low-confidence, or no better category was found.")
    payload, reason = ctx.ledger.ai_proposal(groups)
    n = sum(g["count"] for g in groups)
    lines = "\n".join(f"• {g['merchant']}: {'/'.join(g['from'])} → {g['to']} ({g['count']} txn){'' if g['sure'] else ', best guess'}" for g in groups[:6])
    rows = [{"id": f"g{i}", "date": "", "merchant": g["merchant"], "amount": g["total"], "direction": "debit",
             "category": f"{'/'.join(g['from'])} → {g['to']}" + ("" if g["sure"] else " (guess)"), "status": "ok"} for i, g in enumerate(groups)]
    return {"data": {"transactions": n, "merchants": len(groups), "confident": sum(1 for g in groups if g["sure"]), "needs_user_approval": True,
                     "suggestions": [{k: g[k] for k in ("merchant", "from", "to", "count", "sure")} for g in groups[:20]]},
            "text": f"I can recategorise {n} transaction(s) from {len(groups)} merchant(s):\n{lines}",
            "proposals": [{"type": "ai_recategorise", "payload": payload, "reason": reason}],
            "table": {"title": "Suggested categories", "rows": rows}}


# ---------------------------------------------------------------- 3. Analysis & Anomaly
@tool("search_transactions", "analysis", "read",
      "Find the user's transactions by merchant text, category, direction, amount range, period or status. Returns matching rows "
      "(with ids) plus the count and totals of ALL matches. Use it for 'show/list/find', 'largest', 'above ₹X', 'my Uber rides'.", SearchArgs)
def search_transactions(ctx: Ctx, uid: str, a: SearchArgs) -> dict:
    start, end, label = _range(ctx, a, default="all")
    rows = analysis.in_range(ctx.ledger.all(uid, include_duplicates=a.status == "duplicate"), start, end)
    if a.text:
        rows = _merchant_filter(rows, a.text)
    if a.category:
        rows = [r for r in rows if r["category"] == a.category]
    if a.direction:
        rows = [r for r in rows if r["direction"] == a.direction]
    if a.status:
        rows = [r for r in rows if r.get("status") == a.status]
    if a.min_amount is not None:
        rows = [r for r in rows if r["amount"] >= Decimal(str(a.min_amount))]
    if a.max_amount is not None:
        rows = [r for r in rows if r["amount"] <= Decimal(str(a.max_amount))]
    key = {"newest": (lambda r: (r["txn_date"], r["id"]), True), "oldest": (lambda r: (r["txn_date"], r["id"]), False),
           "largest": (lambda r: r["amount"], True), "smallest": (lambda r: r["amount"], False)}[a.sort]
    rows.sort(key=key[0], reverse=key[1])
    shown = [_row(r) for r in rows[: a.limit]]
    spent, received = _sum(rows, "debit"), _sum(rows, "credit")
    what = " ".join(x for x in [a.text, a.category] if x) or "matching"
    head = f"I found {len(rows)} {what} transaction(s) {label}"
    head += (f": {inr(spent)} spent" if spent else "") + (f", {inr(received)} received" if received else "") + "."
    text = head + ("\n" + _lines(shown) if shown else "")
    return {"data": {"period": label, "match_count": len(rows), "total_spent": spent, "total_received": received, "shown": len(shown),
                     "transactions": shown},
            "text": text, "table": {"title": f"{len(rows)} transaction(s) {label}", "rows": shown}}


@tool("spending_summary", "analysis", "read",
      "Totals for a period: spent, received, net, count, average daily spend and top categories. Optional category or merchant filter.", SummaryArgs)
def spending_summary(ctx: Ctx, uid: str, a: SummaryArgs) -> dict:
    start, end, label = _range(ctx, a)
    sel = analysis.in_range(ctx.ledger.all(uid), start, end)
    if a.category:
        sel = [t for t in sel if t["category"] == a.category]
    if a.merchant:
        sel = _merchant_filter(sel, a.merchant)
    s = analysis.summary(sel, start, end)
    check = analysis.q2(sum(s["by_category"].values(), Decimal(0))) == s["debit"]
    debit_count = sum(1 for t in sel if t["direction"] == "debit")
    if a.merchant or a.category:
        name = (sel[-1]["merchant"] if a.merchant and sel else a.merchant) or a.category
        text = f"You spent {inr(s['debit'])} on {name} {label} across {debit_count} payment{'s' if debit_count != 1 else ''}."
    else:
        top = "; ".join(f"{k} {inr(v)}" for k, v in list(s["by_category"].items())[:4])
        text = (f"{label.capitalize()}: {inr(s['debit'])} spent, {inr(s['credit'])} received, net {inr(s['net'])} over {s['count']} transactions."
                + (f" Top categories: {top}." if top else ""))
    return {"data": {"period": label, "category": a.category, "merchant": a.merchant, "spent": s["debit"], "received": s["credit"], "net": s["net"],
                     "count": s["count"], "debit_count": debit_count, "avg_daily_spend": s["avg_daily_spend"],
                     "by_category": s["by_category"], "check_ok": check}, "text": text}


@tool("top_merchants", "analysis", "read", "Merchants the user pays (or receives from) the most in a period, with totals and share.", TopMerchantsArgs)
def top_merchants(ctx: Ctx, uid: str, a: TopMerchantsArgs) -> dict:
    start, end, label = _range(ctx, a)
    sel = [t for t in analysis.in_range(ctx.ledger.all(uid), start, end) if t["direction"] == a.direction]
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in sel:
        groups[norm_key(t["merchant"]) or t["merchant"].lower()].append(t)
    total = _sum(sel, a.direction)
    rows = sorted(({"merchant": v[-1]["merchant"], "total": _sum(v, a.direction), "count": len(v), "category": v[-1]["category"]}
                   for v in groups.values()), key=lambda r: -r["total"])[: a.limit]
    for r in rows:
        r["share_pct"] = round(float(r["total"] / total * 100), 1) if total else 0
    verb = "paid" if a.direction == "debit" else "received from"
    text = (f"Top merchants you {verb} {label}:\n" + "\n".join(f"• {r['merchant']}: {inr(r['total'])} ({r['count']} txn, {r['share_pct']:.0f}%)" for r in rows)) \
        if rows else f"No {'spending' if a.direction == 'debit' else 'income'} recorded {label}."
    table = [{"id": f"m{i}", "date": "", "merchant": r["merchant"], "amount": r["total"], "direction": a.direction, "category": f"{r['count']} txn",
              "status": "ok"} for i, r in enumerate(rows)]
    return {"data": {"period": label, "total": total, "merchants": rows}, "text": text, "table": {"title": f"Top merchants {label}", "rows": table}}


@tool("compare_periods", "analysis", "read",
      "Compare spending between two periods (default this month vs last month), optionally for one category or merchant. "
      "Returns both totals, the difference and the % change, so you never need to calculate.", CompareArgs)
def compare_periods(ctx: Ctx, uid: str, a: CompareArgs) -> dict:
    txns = ctx.ledger.all(uid)

    def spend(period: str) -> tuple[Decimal, dict[str, Decimal]]:
        s, e = analysis.period_range(period, ctx.today)
        sel = [t for t in analysis.in_range(txns, s, e) if t["direction"] == "debit"]
        if a.category:
            sel = [t for t in sel if t["category"] == a.category]
        if a.merchant:
            sel = _merchant_filter(sel, a.merchant)
        return _sum(sel, "debit"), analysis.spend_by_category(sel)

    ta, ca = spend(a.period_a)
    tb, cb = spend(a.period_b)
    diff = analysis.q2(ta - tb)
    pct = round(float(diff / tb * 100), 1) if tb else None
    changes = sorted(({"category": k, "a": ca.get(k, Decimal(0)), "b": cb.get(k, Decimal(0)), "change": analysis.q2(ca.get(k, Decimal(0)) - cb.get(k, Decimal(0)))}
                      for k in set(ca) | set(cb)), key=lambda r: -abs(r["change"]))[:5]
    la, lb = PERIOD_LABEL[a.period_a], PERIOD_LABEL[a.period_b]
    subject = f" on {a.merchant or a.category}" if (a.merchant or a.category) else ""
    text = f"You spent {inr(ta)}{subject} {la} vs {inr(tb)} {lb}: "
    text += (f"{inr(abs(diff))} {'more' if diff > 0 else 'less'}" + (f" ({abs(pct):.0f}%)" if pct is not None else "") + ".") if diff else "the same."
    if a.period_a == "this_month" and ctx.today.day < 28:
        text += f" This month is only {ctx.today.day} days in so far."
    if changes and not (a.category or a.merchant):
        text += "\nBiggest changes: " + "; ".join(f"{c['category']} {'+' if c['change'] > 0 else '-'}{inr(abs(c['change']))}" for c in changes[:3]) + "."
    return {"data": {"period_a": la, "period_b": lb, "spent_a": ta, "spent_b": tb, "difference": diff, "pct_change": pct,
                     "days_into_period_a": ctx.today.day if a.period_a == "this_month" else None, "category_changes": changes}, "text": text}


@tool("unusual_expenses", "analysis", "read", "Unusually large or unexpected payments, with the reason each was flagged.", DaysArgs)
def unusual_expenses(ctx: Ctx, uid: str, a: DaysArgs) -> dict:
    recent = analysis.in_range(ctx.ledger.all(uid), ctx.today - timedelta(days=a.days), ctx.today)
    found = analysis.anomalies(recent)
    items = []
    for x in sorted(found, key=lambda x: (x["type"] != "unusual", -x["txn"]["amount"]))[:8]:
        reason = (f"{x['ratio']}x your usual {x['txn']['category']} payment" if x.get("ratio") else
                  "large one-off payment" if x["type"] == "unusual" else
                  "uncategorised" if x.get("reason") == "uncategorised" else "first large payment to this merchant")
        items.append({**_row(x["txn"]), "type": x["type"], "reason": reason})
    text = (f"Unusual payments in the last {a.days} days:\n" + "\n".join(f"• {_short_date(i['date'])} {i['merchant']} {inr(i['amount'])}: {i['reason']}"
                                                                     for i in items[:5])) if items else f"I found nothing unusual in the last {a.days} days."
    return {"data": {"days": a.days, "items": items}, "text": text, "table": {"title": "Unusual payments", "rows": items} if items else None}


@tool("find_duplicates", "analysis", "read",
      "Possible double payments (same day, amount and merchant) and rows already marked duplicate. Each group lists the extra copy ids.")
def find_duplicates(ctx: Ctx, uid: str, a: Args) -> dict:
    groups = analysis.suspect_duplicates(ctx.ledger.all(uid))
    items = [{"merchant": g[0]["merchant"], "date": g[0]["txn_date"].isoformat(), "amount": g[0]["amount"], "copies": len(g),
              "extra_txn_ids": [t["id"] for t in sorted(g, key=lambda t: t["id"])[1:]]} for g in groups[:10]]
    marked = sum(1 for t in ctx.ledger.all(uid, include_duplicates=True) if t.get("status") == "duplicate")
    text = ("Possible double payments:\n" + "\n".join(f"• {_short_date(i['date'])} {i['merchant']} {inr(i['amount'])} x{i['copies']}" for i in items[:5])) \
        if items else "I found no possible double payments."
    if marked:
        text += f"\n{marked} transaction(s) are already marked as duplicates and excluded from totals."
    return {"data": {"suspect_groups": items, "already_marked": marked}, "text": text}


@tool("recurring_charges", "analysis", "read", "Subscriptions and repeat payments detected from history, and whether each is tracked as a bill.")
def recurring_charges(ctx: Ctx, uid: str, a: Args) -> dict:
    tracked = {i["name"].lower() for i in ctx.planning.recurring(uid)}
    recs = analysis.recurring(ctx.ledger.all(uid), ctx.today)[:10]
    items = [{"merchant": r["merchant"], "amount": r["amount"], "cycle": r["cycle"], "next_due": r["next_due"].isoformat(),
              "tracked": any(r["merchant"].lower() in n or n in r["merchant"].lower() for n in tracked)} for r in recs]
    text = ("Recurring payments I detected:\n" + "\n".join(f"• {i['merchant']} {inr(i['amount'])} {i['cycle'].lower()}" + ("" if i["tracked"] else " (not tracked)")
                                                         for i in items[:6])) if items else "I haven't detected any recurring payments yet."
    return {"data": {"recurring": items}, "text": text}


@tool("financial_health", "analysis", "read", "Transparent 0-100 financial health score with its weakest and strongest factors.")
def financial_health(ctx: Ctx, uid: str, a: Args) -> dict:
    h = fc.health(ctx.ledger.all(uid), ctx.ledger.profile(uid), ctx.planning.budgets(uid), ctx.planning.recurring(uid), ctx.today)
    text = (f"Your financial health score is {h['score']} out of 100 ({h['band']}). Weakest: {', '.join(h['weakest'])}. "
            f"Strongest: {', '.join(h['strongest'])}. A transparent estimate, not advice.")
    return {"data": {k: h[k] for k in h if k in ("score", "band", "weakest", "strongest", "components", "factors")}, "text": text}


# ---------------------------------------------------------------- 4. Budgeting & Goals
@tool("budget_status", "budgeting", "read", "This month's spend against each budget limit, with month-end projection and safe daily spend.")
def budget_status(ctx: Ctx, uid: str, a: Args) -> dict:
    st = ctx.planning.budget_status(uid, ctx.today)
    rows = [{k: r[k] for k in ("category", "limit", "spent", "pct", "projected", "safe_daily", "status")} for r in st["rows"]]
    if not rows:
        return {"data": {"budgets": []}, "text": "You haven't set any budgets yet."}
    bad = [r for r in rows if r["status"] != "on_track"]
    text = ("Budgets needing attention:\n" + "\n".join(f"• {r['category']}: {inr(r['spent'])} of {inr(r['limit'])} ({r['pct']:.0f}%), {r['status'].replace('_', ' ')}"
                                                     for r in bad)) if bad else "All your budgets are on track this month."
    return {"data": {"month": st["month"], "days_elapsed": st["days_elapsed"], "budgets": rows}, "text": text}


@tool("goal_plan", "budgeting", "read", "The user's savings goals, the monthly amount needed, the current surplus and suggested category cuts.")
def goal_plan(ctx: Ctx, uid: str, a: Args) -> dict:
    p = ctx.planning.goal_plan(uid, ctx.today)
    goals = [{k: g[k] for k in ("name", "target", "saved", "remaining", "required_monthly", "target_date", "done")} for g in p["goals"]]
    if not goals:
        return {"data": {"goals": []}, "text": "You have no goals yet. Add one (for example a phone or bike) and I'll show where to cut."}
    cuts = [{"category": c["category"], "cut": c["cut"], "new_limit": c["new_limit"]} for c in p["cuts"]]
    t = f"To reach your goals you need {inr(p['required_monthly'])} a month; your typical surplus is {inr(p['free_surplus'])}."
    if p["on_track"]:
        t += " You're on track."
    elif cuts:
        t += " Suggested cuts: " + "; ".join(f"{c['category']} -{inr(c['cut'])}" for c in cuts) + "."
        if p["shortfall"]:
            t += f" You'd still be {inr(p['shortfall'])} a month short."
    return {"data": {"goals": goals, "required_monthly": p["required_monthly"], "surplus": p["free_surplus"], "gap": p["gap"],
                     "on_track": p["on_track"], "suggested_cuts": cuts, "shortfall": p["shortfall"]}, "text": t + " An estimate, not a guarantee."}


@tool("forecast_balance", "budgeting", "read", "Projected account balance over the next N days from past spending (an estimate with a range).", HorizonArgs)
def forecast_balance(ctx: Ctx, uid: str, a: HorizonArgs) -> dict:
    f = fc.forecast(ctx.ledger.all(uid), ctx.ledger.profile(uid), ctx.planning.recurring(uid), ctx.today, ScenarioIn(horizon_days=a.horizon_days))
    if f["needs_opening_balance"]:
        return {"data": {"needs_opening_balance": True},
                "text": "To forecast your balance I need your current balance. Add it in your profile or import a statement that shows balances."}
    last, low = f["days"][-1], f["lowest_expected"]
    text = (f"In {f['horizon_days']} days I expect about {inr(last['expected'])} (likely range {inr(last['low'])} to {inr(last['high'])}). "
            f"The lowest expected balance is {inr(low['expected'])} on {low['date']}.")
    if f["first_possible_shortfall"]:
        text += f" In a pessimistic case you could dip below zero around {f['first_possible_shortfall']}."
    text += " This is an estimate from past spending, not a guarantee."
    return {"data": {"horizon_days": f["horizon_days"], "end": last, "lowest": low, "possible_shortfall": f["first_possible_shortfall"],
                     "confidence": f["confidence"]}, "text": text}


@tool("what_if", "budgeting", "read", "Simulate the balance with category cuts, a one-off purchase or an income change, vs the baseline.", WhatIfArgs)
def what_if(ctx: Ctx, uid: str, a: WhatIfArgs) -> dict:
    extra = [{"date": (a.extra_expense_date or ctx.today + timedelta(days=7)).isoformat(), "amount": a.extra_expense_amount,
              "label": a.extra_expense_label or "purchase"}] if a.extra_expense_amount else []
    if not (a.category_cuts_pct or extra or a.income_change_pct):
        raise ToolError("Give at least one change: category_cuts_pct, extra_expense_amount or income_change_pct.")
    sc = ScenarioIn(category_cuts_pct=a.category_cuts_pct, extra_expenses=extra, income_change_pct=a.income_change_pct, horizon_days=a.horizon_days)
    w = fc.what_if(ctx.ledger.all(uid), ctx.ledger.profile(uid), ctx.planning.recurring(uid), ctx.today, sc)
    if w["baseline"]["needs_opening_balance"]:
        return {"data": {"needs_opening_balance": True}, "text": "To run what-if scenarios I need your current balance. Add it in your profile first."}
    text = (f"After {sc.horizon_days} days: baseline {inr(w['baseline']['end_expected'])}, with this change {inr(w['scenario']['end_expected'])} "
            f"(difference {inr(w['delta_end_balance'])}).")
    if w["scenario_first_shortfall"] and not w["baseline_first_shortfall"]:
        text += f" It could push you below zero around {w['scenario_first_shortfall']}."
    return {"data": {"baseline_end": w["baseline"]["end_expected"], "scenario_end": w["scenario"]["end_expected"], "difference": w["delta_end_balance"],
                     "scenario_shortfall": w["scenario_first_shortfall"]}, "text": text + " An estimate, not a guarantee."}


@tool("propose_set_budget", "budgeting", "propose", "Prepare setting a monthly budget limit for a category.", SetBudgetArgs)
def propose_set_budget(ctx: Ctx, uid: str, a: SetBudgetArgs) -> dict:
    old = ctx.planning.budgets(uid).get(a.category)
    new = Decimal(str(a.limit_amount))
    if old is not None and old == new:
        raise ToolError(f"The {a.category} budget is already {inr(new)}.")
    return {"data": {"category": a.category, "current_limit": old, "new_limit": new, "needs_user_approval": True},
            "text": f"Set the {a.category} budget {'from ' + inr(old) + ' ' if old is not None else ''}to {inr(new)}?",
            "proposals": [{"type": "set_budget", "payload": {"category": a.category, "limit_amount": new},
                           "reason": f"Set {a.category} budget to {inr(new)}" + (f" (now {inr(old)})" if old is not None else "")}]}


@tool("propose_goal_cuts", "budgeting", "propose", "Prepare applying the goal planner's suggested cuts as new budget limits.")
def propose_goal_cuts(ctx: Ctx, uid: str, a: Args) -> dict:
    p = ctx.planning.goal_plan(uid, ctx.today)
    if not p["cuts"]:
        raise ToolError("No cuts are needed or possible for the current goals.")
    cuts = [{"category": c["category"], "limit_amount": c["new_limit"]} for c in p["cuts"]]
    desc = "; ".join(f"{c['category']} to {inr(c['new_limit'])}" for c in p["cuts"])
    return {"data": {"new_limits": cuts, "needs_user_approval": True}, "text": f"Apply these budget limits for your goals: {desc}?",
            "proposals": [{"type": "apply_goal_cuts", "payload": {"cuts": cuts}, "reason": f"Apply goal budget limits: {desc}"}]}


# ---------------------------------------------------------------- 5. Reminder
@tool("upcoming_bills", "reminder", "read", "Tracked bills and subscriptions due in the next N days (with ids).", UpcomingArgs)
def upcoming_bills(ctx: Ctx, uid: str, a: UpcomingArgs) -> dict:
    horizon = ctx.today + timedelta(days=a.days)
    items = [{"id": i["id"], "name": i["name"], "amount": D(i["amount"]), "due": str(i["next_due"])[:10], "kind": i.get("kind"), "cycle": i.get("cycle")}
             for i in ctx.planning.recurring(uid) if date.fromisoformat(str(i["next_due"])[:10]) <= horizon]
    text = (f"Due in the next {a.days} days:\n" + "\n".join(f"• {x['name']} {inr(x['amount'])} on {_short_date(x['due'])}" for x in items[:8])
            + "\nPay them in your UPI app; I only remind.") if items else f"Nothing is due in the next {a.days} days."
    return {"data": {"days": a.days, "bills": items, "total": analysis.q2(sum((x["amount"] for x in items), Decimal(0)))}, "text": text}


@tool("propose_reminder", "reminder", "propose", "Prepare tracking a bill or subscription with a reminder before its due date. Never pays it.", ReminderArgs)
def propose_reminder(ctx: Ctx, uid: str, a: ReminderArgs) -> dict:
    if a.next_due < ctx.today:
        raise ToolError("The due date is in the past. Ask the user for the next due date.")
    amount = Decimal(str(a.amount))
    return {"data": {"name": a.name, "amount": amount, "next_due": a.next_due, "cycle": a.cycle, "needs_user_approval": True},
            "text": f"Remind you about {a.name} ({inr(amount)}, {a.cycle.lower()}) before {a.next_due.isoformat()}? I won't pay it for you.",
            "proposals": [{"type": "track_recurring", "payload": {"name": a.name, "amount": amount, "next_due": a.next_due, "cycle": a.cycle,
                                                                  "kind": a.kind, "group": a.group},
                           "reason": f"Remind me about {a.name} ({inr(amount)}) due {a.next_due.isoformat()}"}]}


@tool("propose_mark_paid", "reminder", "propose",
      "Prepare recording that the USER already paid a tracked bill themselves (moves its due date forward). No money moves.", MarkPaidArgs)
def propose_mark_paid(ctx: Ctx, uid: str, a: MarkPaidArgs) -> dict:
    items = ctx.planning.recurring(uid)
    hit = next((i for i in items if a.recurring_id and i["id"] == a.recurring_id), None) or \
        next((i for i in items if a.name and a.name.lower() in i["name"].lower()), None)
    if not hit:
        raise ToolError("I couldn't find that bill. Use upcoming_bills to see tracked bills.")
    return {"data": {"name": hit["name"], "due": str(hit["next_due"])[:10], "needs_user_approval": True},
            "text": f"Record that you paid {hit['name']} (due {str(hit['next_due'])[:10]}) yourself? No money moves.",
            "proposals": [{"type": "mark_paid", "payload": {"recurring_id": hit["id"]}, "reason": f"Mark {hit['name']} as paid by me"}]}


# ====================================================================== execution
def _json_schema(model: type[BaseModel]) -> dict:
    """Pydantic schema flattened for LLM function calling: no $refs, no titles, optional fields as plain types."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def clean(node):
        if isinstance(node, list):
            return [clean(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            node = {**defs[node["$ref"].split("/")[-1]], **{k: v for k, v in node.items() if k != "$ref"}}
        if "anyOf" in node:
            opts = [o for o in node["anyOf"] if o.get("type") != "null"]
            if len(opts) == 1:
                node = {**{k: v for k, v in node.items() if k != "anyOf"}, **opts[0]}
        return {k: clean(v) for k, v in node.items() if k not in ("title",)}

    out = clean(raw)
    out["type"] = "object"
    out.setdefault("properties", {})
    return out


def specs() -> list[dict]:
    return [{"type": "function", "function": {"name": t.name, "description": f"[{AGENTS[t.agent]} agent] {t.description}",
                                              "parameters": _json_schema(t.args)}} for t in TOOLS.values()]


def run_tool(ctx: Ctx, uid: str, name: str, raw_args: str | dict | None) -> dict:
    """Validate and execute one tool call. Never raises: problems come back as {"ok": False, "error": ...} for the model to fix."""
    t = TOOLS.get(name)
    if not t:
        return {"ok": False, "tool": name, "agent": "verifier", "error": f"Unknown tool '{name}'. Use only the listed tools."}
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args or {})
        if not isinstance(args, dict):
            raise ValueError("arguments must be a JSON object")
        parsed = t.args.model_validate(args)
    except (ValueError, ValidationError) as exc:
        msg = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
        field = ".".join(str(x) for x in exc.errors()[0]["loc"]) if isinstance(exc, ValidationError) and exc.errors()[0]["loc"] else ""
        return {"ok": False, "tool": name, "agent": t.agent, "error": f"Invalid arguments{(' for ' + field) if field else ''}: {msg}"}
    try:
        out = t.fn(ctx, uid, parsed)
    except ToolError as exc:
        return {"ok": False, "tool": name, "agent": t.agent, "error": str(exc)}
    except AppError as exc:
        detail = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
        return {"ok": False, "tool": name, "agent": t.agent, "error": detail or "That didn't work."}
    except Exception:  # noqa: BLE001
        log.exception("tool %s failed", name)
        return {"ok": False, "tool": name, "agent": t.agent, "error": "The tool failed. Try a different question."}
    return {"ok": True, "tool": name, "agent": t.agent, "kind": t.kind, "args": api_safe(parsed.model_dump()), "data": api_safe(out.get("data", {})),
            "text": out.get("text", ""), "proposals": out.get("proposals", []), "table": api_safe(out["table"]) if out.get("table") else None}
