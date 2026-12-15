"""Ledger operations: profile, statement import (stage -> approve), transaction edits."""
import hashlib
import logging
import uuid
from datetime import date
from decimal import Decimal

from app.core.errors import bad_request, conflict, not_found
from app.config import CATEGORIES
from app.container import Container
from app.domain import analysis
from app.domain.categorise import rule_matches
from app.domain.models import ProfileIn
from app.domain.normalise import norm_key, parse_statement
from app.infra.db import D, _jsonable
from app.services.audit import Audit

log = logging.getLogger("ledger")


def _typed(row: dict) -> dict:
    d = row["txn_date"]
    return {**row, "txn_date": date.fromisoformat(d[:10]) if isinstance(d, str) else d, "amount": D(row["amount"])}


class Ledger:
    def __init__(self, c: Container) -> None:
        self.c, self.audit = c, Audit(c)

    # ------------------------------------------------------------ profile
    def profile(self, user_id: str) -> dict:
        rows = self.c.repo.select("profiles", user_id, limit=1)
        if rows:
            return rows[0]
        return self.c.repo.insert("profiles", [{"user_id": user_id, "name": "", "monthly_income": "0", "savings_goal": "0", "alert_threshold": 80}])[0]

    def save_profile(self, user_id: str, p: ProfileIn) -> dict:
        self.profile(user_id)
        patch = {"name": p.name, "monthly_income": p.monthly_income, "savings_goal": p.savings_goal, "alert_threshold": p.alert_threshold}
        if p.current_balance is not None:
            patch["current_balance"] = p.current_balance
        row = self.c.repo.update("profiles", user_id, {}, patch)[0]
        self.audit.log(user_id, "user", "profile.update", "profile", user_id, {k: v for k, v in patch.items() if k != "name"})
        self.c.cache.bump(user_id)
        return row

    # ------------------------------------------------------------ queries
    def all(self, user_id: str, include_duplicates: bool = False) -> list[dict]:
        cached = None if include_duplicates else self.c.cache.get(user_id, "txns_v1")
        if cached is not None:
            return [{**r, "txn_date": date.fromisoformat(r["txn_date"][:10]), "amount": D(r["amount"])} for r in cached]
        rows = analysis.load_txns(self.c.repo, user_id, include_duplicates=include_duplicates)
        if not include_duplicates:
            self.c.cache.put(user_id, "txns_v1", [{**r, "txn_date": r["txn_date"].isoformat(), "amount": str(r["amount"])} for r in rows], self.c.settings.cache_ttl_s)
        return rows

    def page(self, user_id: str, *, q: str | None, category: str | None, direction: str | None, start: date | None,
             end: date | None, status: str | None, offset: int, limit: int) -> dict:
        rows = self.all(user_id, include_duplicates=True)
        if q:
            ql = q.lower()
            rows = [r for r in rows if ql in r["merchant"].lower()]
        if category: rows = [r for r in rows if r["category"] == category]
        if direction: rows = [r for r in rows if r["direction"] == direction]
        if status: rows = [r for r in rows if r["status"] == status]
        if start: rows = [r for r in rows if r["txn_date"] >= start]
        if end: rows = [r for r in rows if r["txn_date"] <= end]
        rows.sort(key=lambda r: (r["txn_date"], r["id"]), reverse=True)
        return {"total": len(rows), "offset": offset, "limit": limit, "items": rows[offset : offset + limit]}

    # ------------------------------------------------------------ import: stage -> approve
    def stage_import(self, user_id: str, filename: str, content: bytes) -> dict:
        res = parse_statement(content, user_id, self.c.settings.max_import_rows)
        if res.errors:
            raise bad_request(" ".join(res.errors), "unparseable_statement")
        rows = res.rows
        existing = set()
        hashes = [r["dedupe_hash"] for r in rows]
        for i in range(0, len(hashes), 100):
            for e in self.c.repo.select("transactions", user_id, {"dedupe_hash__in": hashes[i : i + 100]}):
                existing.add(e["dedupe_hash"])
        for r in rows:
            r["id"] = str(uuid.uuid4())
            if r["dedupe_hash"] in existing:
                r["status"], r["flags"] = "duplicate", [*r["flags"], "already_imported"]
        self.c.categoriser.categorise(user_id, rows)

        history = self.all(user_id)
        fresh = [_typed({**r, "txn_date": r["txn_date"], "amount": r["amount"]}) for r in rows if r["status"] != "duplicate"]
        combined = history + fresh
        today = self.c.today()
        ids_new = {r["id"] for r in fresh}
        insights = {
            "rows": len(rows), "quarantined": len(res.quarantine), "already_imported": sum(1 for r in rows if "already_imported" in r["flags"]),
            "duplicate_utr": sum(1 for r in rows if "duplicate_utr" in r["flags"]),
            "needs_review": sum(1 for r in rows if r["status"] == "needs_review"),
            "debit": analysis.q2(sum((r["amount"] for r in fresh if r["direction"] == "debit"), Decimal(0))),
            "credit": analysis.q2(sum((r["amount"] for r in fresh if r["direction"] == "credit"), Decimal(0))),
            "suspect_duplicates": sum(1 for g in analysis.suspect_duplicates(fresh)),
            # only real outliers: "uncategorised" is a categorisation gap, not an unusual expense
            "unusual": sum(1 for a in analysis.anomalies(combined) if a["txn"]["id"] in ids_new and a["type"] == "unusual"),
            "uncategorised": sum(1 for r in rows if r["status"] != "duplicate" and r["category"] == "Other"),
            "recurring_merchants": len(analysis.recurring(combined, today)),
            "llm_used": any(r["category_source"] == "llm" for r in rows),
        }
        imp = self.c.repo.insert("imports", [{
            "user_id": user_id, "file_name": filename[:200], "file_hash": hashlib.sha256(content).hexdigest(), "status": "analysed",
            "rows": _jsonable(rows), "quarantine": res.quarantine, "insights": _jsonable(insights),
            "closing_balance": res.closing_balance,
        }])[0]
        self.audit.log(user_id, "agent:processing", "import.staged", "import", imp["id"], {"rows": len(rows), "quarantined": len(res.quarantine)})
        return {"import_id": imp["id"], "insights": insights, "quarantine": res.quarantine[:100], "rows": _jsonable(rows[:300]),
                "closing_balance": res.closing_balance, "needs_approval": True}

    def approve_import(self, user_id: str, import_id: str, overrides: dict[str, str], skip_ids: list[str]) -> dict:
        imp = self.c.repo.get("imports", user_id, import_id)
        if not imp:
            raise not_found("import")
        if imp["status"] != "analysed":
            raise conflict(f"Import is already {imp['status']}.", "import_not_pending")
        bad = [c for c in overrides.values() if c not in CATEGORIES]
        if bad:
            raise bad_request(f"Unknown category: {bad[0]}")
        rows = imp["rows"]
        skip = set(skip_ids)
        learned: dict[str, str] = {}
        to_insert = []
        for r in rows:
            if r["status"] == "duplicate" or r["id"] in skip:
                continue
            if r["id"] in overrides and overrides[r["id"]] != r["category"]:
                r["category"], r["category_source"], r["category_confidence"] = overrides[r["id"]], "user", 1.0
                if r["status"] == "needs_review":
                    r["status"] = "ok"
                learned[r["merchant"]] = r["category"]
            to_insert.append({**r, "user_id": user_id, "import_id": import_id})
        inserted = self.c.repo.insert("transactions", to_insert, ignore_conflicts=("user_id", "dedupe_hash"))
        for merchant, cat in learned.items():
            self.c.categoriser.learn(user_id, merchant, cat)
        # verify: what we report must equal what is now in the ledger for this import
        stored = len(self.c.repo.select("transactions", user_id, {"import_id": import_id}))
        verified = stored == len(inserted)
        self.c.repo.update("imports", user_id, {"id": import_id}, {"status": "approved", "rows": [], "added": len(inserted),
                                                                   "skipped": len(rows) - len(inserted)})
        if imp.get("closing_balance") is not None:
            prof = self.profile(user_id)
            if prof.get("current_balance") is None:
                self.c.repo.update("profiles", user_id, {}, {"current_balance": imp["closing_balance"]})
        self.audit.log(user_id, "user", "import.approved", "import", import_id, {"added": len(inserted), "learned": len(learned), "verified": verified})
        self.c.cache.bump(user_id)
        return {"import_id": import_id, "added": len(inserted), "skipped": len(rows) - len(inserted), "learned_corrections": len(learned), "verified": verified}

    def discard_import(self, user_id: str, import_id: str) -> None:
        imp = self.c.repo.get("imports", user_id, import_id)
        if not imp:
            raise not_found("import")
        if imp["status"] == "analysed":
            self.c.repo.update("imports", user_id, {"id": import_id}, {"status": "discarded", "rows": []})
            self.audit.log(user_id, "user", "import.discarded", "import", import_id)

    # ------------------------------------------------------------ edits
    def correct_category(self, user_id: str, txn_id: str, category: str, apply_to_merchant: bool) -> dict:
        if category not in CATEGORIES:
            raise bad_request(f"Unknown category: {category}")
        t = self.c.repo.get("transactions", user_id, txn_id)
        if not t:
            raise not_found("transaction")
        key = norm_key(t["merchant"]) or t["merchant"].lower()
        ids = [txn_id]
        if apply_to_merchant:  # same predicate the categoriser uses, so history and future rows stay consistent
            ids = [r["id"] for r in self.c.repo.select("transactions", user_id) if rule_matches(norm_key(r["merchant"]) or r["merchant"].lower(), key)]
        changed = 0
        for i in ids:
            row = self.c.repo.get("transactions", user_id, i)
            if row and row["category"] != category:
                status = "ok" if row["status"] == "needs_review" else row["status"]
                self.c.repo.update("transactions", user_id, {"id": i}, {"category": category, "category_source": "user", "category_confidence": 1.0, "status": status})
                changed += 1
        self.c.categoriser.learn(user_id, t["merchant"], category)
        self.audit.log(user_id, "user", "category.corrected", "transaction", txn_id, {"to": category, "rows": changed, "merchant_rule": apply_to_merchant})
        self.c.cache.bump(user_id)
        return {"changed": changed, "learned": True}

    # ------------------------------------------------------------ AI re-categorisation of stored low-confidence rows
    def ai_suggestions(self, user_id: str, max_rows: int = 2000, max_groups: int = 60) -> list[dict]:
        """Re-run the categoriser (rules, company names, hints, embeddings, then the LLM validator) on stored rows that are
        uncategorised, flagged for review or low-confidence. Returns suggested moves grouped by merchant. Nothing is written:
        the caller turns these into a proposal the user approves. The user's own choices are never second-guessed."""
        thr = self.c.settings.confidence_threshold
        rows = [r for r in self.c.repo.select("transactions", user_id, order="txn_date", desc=True)
                if r.get("status") != "duplicate" and r.get("category_source") not in ("user", "user_rule")
                and (r.get("status") == "needs_review" or r.get("category") == "Other" or float(r.get("category_confidence") or 0) < thr)][:max_rows]
        if not rows:
            return []
        copies = [{**r, "amount": D(r["amount"]), "status": "ok", "flags": [f for f in (r.get("flags") or []) if f != "low_confidence_category"]}
                  for r in rows]
        self.c.categoriser.categorise(user_id, copies)
        groups: dict[tuple[str, str], dict] = {}
        for old, new in zip(rows, copies, strict=True):
            confident_now = float(new["category_confidence"]) >= thr
            if new["category"] == old["category"] and not (old.get("status") == "needs_review" and confident_now):
                continue  # no better answer than what is stored
            key = (norm_key(old["merchant"]) or old["merchant"].lower(), new["category"])
            g = groups.setdefault(key, {"merchant": old["merchant"], "from": set(), "to": new["category"], "confidence": float(new["category_confidence"]),
                                        "source": new["category_source"], "kind": old.get("kind") or "OTHER", "txn_ids": [], "total": Decimal(0)})
            g["from"].add(old["category"])
            g["txn_ids"].append(old["id"])
            g["total"] += D(old["amount"])
            g["confidence"] = min(g["confidence"], float(new["category_confidence"]))
        out = sorted(groups.values(), key=lambda g: (-g["confidence"], -len(g["txn_ids"])))[:max_groups]
        for g in out:
            g["from"] = sorted(g["from"])
            g["count"] = len(g["txn_ids"])
            g["total"] = analysis.q2(g["total"])
            g["sure"] = g["confidence"] >= thr
            # learn a merchant rule only for shops; a rule on a person's UPI handle would mislabel future transfers
            g["learn"] = g["kind"] != "P2P" and bool(norm_key(g["merchant"]))
        return out

    @staticmethod
    def ai_proposal(groups: list[dict]) -> tuple[dict, str]:
        payload = {"groups": [{"txn_ids": g["txn_ids"][:500], "category": g["to"], "merchant": g["merchant"], "learn": g["learn"]} for g in groups]}
        n = sum(g["count"] for g in groups)
        sure = sum(1 for g in groups if g["sure"])
        return payload, f"AI categorised {n} transaction(s) across {len(groups)} merchant(s) ({sure} confident, {len(groups) - sure} best guesses)"

    def apply_ai_groups(self, user_id: str, groups: list[dict]) -> dict:
        changed = 0
        for g in groups:
            changed += self.set_categories(user_id, g["txn_ids"], g["category"])
            if g.get("learn"):
                self.c.categoriser.learn(user_id, g["merchant"], g["category"])  # the user approved it, so it becomes their rule
        return {"changed": changed, "groups": len(groups)}

    def set_categories(self, user_id: str, txn_ids: list[str], category: str) -> int:
        """Change the category of specific transactions only (no merchant rule, so future imports are unaffected)."""
        if category not in CATEGORIES:
            raise bad_request(f"Unknown category: {category}")
        n = 0
        for i in dict.fromkeys(txn_ids):
            row = self.c.repo.get("transactions", user_id, i)
            if row and row["category"] != category:
                status = "ok" if row["status"] == "needs_review" else row["status"]
                self.c.repo.update("transactions", user_id, {"id": i}, {"category": category, "category_source": "user", "category_confidence": 1.0, "status": status})
                n += 1
        if n:
            self.audit.log(user_id, "user", "category.set", "transaction", ",".join(txn_ids)[:200], {"to": category, "rows": n})
            self.c.cache.bump(user_id)
        return n

    def mark_duplicates(self, user_id: str, txn_ids: list[str]) -> int:
        n = 0
        for i in txn_ids:
            row = self.c.repo.get("transactions", user_id, i)
            if row and row["status"] != "duplicate":
                self.c.repo.update("transactions", user_id, {"id": i}, {"status": "duplicate", "flags": [*row.get("flags", []), "marked_duplicate"]})
                n += 1
        if n:
            self.audit.log(user_id, "user", "transactions.marked_duplicate", "transaction", ",".join(txn_ids)[:200], {"count": n})
            self.c.cache.bump(user_id)
        return n
