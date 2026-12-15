"""Human-in-the-loop gate. Agents never write to the ledger; they create proposals the user approves.

approve -> apply -> verify (re-read and compare) -> audit. A failed verification marks the proposal 'failed'.
"""
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app.config import CATEGORIES
from app.container import Container
from app.core.errors import AppError, bad_request, conflict, not_found
from app.domain.categorise import rule_matches
from app.domain.models import RecurringIn
from app.domain.normalise import norm_key
from app.infra.db import D
from app.services.audit import Audit
from app.services.ledger import Ledger
from app.services.planning import Planning

log = logging.getLogger("proposals")


class SetBudgetP(BaseModel):
    category: str
    limit_amount: Decimal = Field(ge=0, le=Decimal("100000000"))


class RecategoriseP(BaseModel):
    merchant: str = Field(min_length=1, max_length=80)
    category: str
    txn_ids: list[str] = Field(default_factory=list, max_length=500)


class MarkDuplicateP(BaseModel):
    txn_ids: list[str] = Field(min_length=1, max_length=100)


class GoalCutsP(BaseModel):
    cuts: list[SetBudgetP] = Field(min_length=1, max_length=10)


class MarkPaidP(BaseModel):
    recurring_id: str


class AiGroupP(BaseModel):
    txn_ids: list[str] = Field(min_length=1, max_length=500)
    category: str
    merchant: str = Field(min_length=1, max_length=80)
    learn: bool = False


class AiRecategoriseP(BaseModel):
    """The AI layer's suggestions for low-confidence rows, applied together after one approval."""
    groups: list[AiGroupP] = Field(min_length=1, max_length=100)


class RecategoriseTxnsP(BaseModel):
    """Change specific transactions only. Unlike `recategorise`, no merchant rule is learned."""
    txn_ids: list[str] = Field(min_length=1, max_length=200)
    category: str


SCHEMAS: dict[str, type[BaseModel]] = {"set_budget": SetBudgetP, "recategorise": RecategoriseP, "mark_duplicate": MarkDuplicateP,
                                        "track_recurring": RecurringIn, "apply_goal_cuts": GoalCutsP, "mark_paid": MarkPaidP,
                                        "recategorise_txns": RecategoriseTxnsP, "ai_recategorise": AiRecategoriseP}


class Proposals:
    def __init__(self, c: Container, ledger: Ledger, planning: Planning) -> None:
        self.c, self.ledger, self.planning, self.audit = c, ledger, planning, Audit(c)

    def create(self, user_id: str, ptype: str, payload: dict, reason: str, run_id: str | None = None) -> dict:
        schema = SCHEMAS.get(ptype)
        if not schema:  # the allowlist: nothing outside it can ever be proposed, and none of it moves money
            raise bad_request(f"Unsupported proposal type: {ptype}", "unsupported_proposal")
        try:
            clean = schema.model_validate(payload).model_dump(mode="json")
        except ValidationError as exc:
            raise bad_request(f"Invalid proposal: {exc.errors()[0]['msg']}", "invalid_proposal") from exc
        if ptype in ("set_budget",) and clean["category"] not in CATEGORIES:
            raise bad_request("Unknown category")
        if ptype in ("recategorise", "recategorise_txns") and clean["category"] not in CATEGORIES:
            raise bad_request("Unknown category")
        if ptype == "ai_recategorise" and any(g["category"] not in CATEGORIES for g in clean["groups"]):
            raise bad_request("Unknown category")
        row = self.c.repo.insert("proposals", [{"user_id": user_id, "type": ptype, "payload": clean, "reason": reason[:300],
                                                "status": "pending", "run_id": run_id}])[0]
        self.audit.log(user_id, "agent", "proposal.created", "proposal", row["id"], {"type": ptype})
        return row

    def list(self, user_id: str, status: str | None = None) -> list[dict]:
        return self.c.repo.select("proposals", user_id, {"status": status} if status else None, order="created_at", desc=True, limit=100)

    def decide(self, user_id: str, proposal_id: str, approve: bool) -> dict:
        p = self.c.repo.get("proposals", user_id, proposal_id)
        if not p:
            raise not_found("proposal")
        if p["status"] != "pending":
            raise conflict(f"Proposal is already {p['status']}.", "proposal_not_pending")
        if not self.c.cache.once(f"proposal:{proposal_id}", ttl=3600):
            raise conflict("This proposal is already being processed.", "proposal_in_flight")
        now = datetime.now(timezone.utc).isoformat()
        if not approve:
            self.c.repo.update("proposals", user_id, {"id": proposal_id}, {"status": "rejected", "decided_at": now})
            self.audit.log(user_id, "user", "proposal.rejected", "proposal", proposal_id, {"type": p["type"]})
            return {**p, "status": "rejected"}
        try:
            result, verified = self._apply(user_id, p["type"], p["payload"])
        except AppError:
            self.c.cache.forget(f"proposal:{proposal_id}")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("proposal apply failed")
            self.c.repo.update("proposals", user_id, {"id": proposal_id}, {"status": "failed", "decided_at": now, "result": {"error": type(exc).__name__}})
            self.audit.log(user_id, "system", "proposal.failed", "proposal", proposal_id, {"type": p["type"], "error": type(exc).__name__})
            return {**p, "status": "failed"}
        status = "applied" if verified else "failed"
        self.c.repo.update("proposals", user_id, {"id": proposal_id}, {"status": status, "decided_at": now, "result": result})
        self.audit.log(user_id, "user", f"proposal.{status}", "proposal", proposal_id, {"type": p["type"], "verified": verified})
        self.c.cache.bump(user_id)
        return {**p, "status": status, "result": result}

    # ------------------------------------------------------------------ apply + verify
    def _apply(self, user_id: str, ptype: str, payload: dict[str, Any]) -> tuple[dict, bool]:
        if ptype == "set_budget":
            self.planning.set_budget(user_id, payload["category"], D(payload["limit_amount"]), actor="user:approved")
            ok = self.planning.budgets(user_id).get(payload["category"]) == D(payload["limit_amount"])
            return {"category": payload["category"], "limit": payload["limit_amount"]}, ok
        if ptype == "apply_goal_cuts":
            for c in payload["cuts"]:
                self.planning.set_budget(user_id, c["category"], D(c["limit_amount"]), actor="user:approved")
            b = self.planning.budgets(user_id)
            return {"updated": [c["category"] for c in payload["cuts"]]}, all(b.get(c["category"]) == D(c["limit_amount"]) for c in payload["cuts"])
        if ptype == "recategorise":
            ids = payload.get("txn_ids") or []
            key = norm_key(payload["merchant"])
            if not ids:
                ids = [r["id"] for r in self.c.repo.select("transactions", user_id) if rule_matches(norm_key(r["merchant"]) or "", key)]
            if not ids:
                raise bad_request("No transactions found for that merchant.", "no_match")
            first = self.c.repo.get("transactions", user_id, ids[0])
            if not first:
                raise not_found("transaction")
            mkey = norm_key(first["merchant"]) or first["merchant"].lower()
            out = self.ledger.correct_category(user_id, ids[0], payload["category"], apply_to_merchant=True)
            rows = [r for r in self.c.repo.select("transactions", user_id) if rule_matches(norm_key(r["merchant"]) or r["merchant"].lower(), mkey)]
            return out, all(r["category"] == payload["category"] for r in rows)
        if ptype == "ai_recategorise":
            out = self.ledger.apply_ai_groups(user_id, payload["groups"])
            ok = all((r := self.c.repo.get("transactions", user_id, i)) is None or r["category"] == g["category"]
                     for g in payload["groups"] for i in g["txn_ids"])
            return out, ok
        if ptype == "recategorise_txns":
            n = self.ledger.set_categories(user_id, payload["txn_ids"], payload["category"])
            rows = [self.c.repo.get("transactions", user_id, i) for i in payload["txn_ids"]]
            return {"changed": n}, all(r and r["category"] == payload["category"] for r in rows)
        if ptype == "mark_duplicate":
            n = self.ledger.mark_duplicates(user_id, payload["txn_ids"])
            rows = [self.c.repo.get("transactions", user_id, i) for i in payload["txn_ids"]]
            return {"marked": n}, all(r and r["status"] == "duplicate" for r in rows)
        if ptype == "track_recurring":
            row = self.planning.add_recurring(user_id, RecurringIn.model_validate(payload), auto_detected=True, actor="user:approved")
            return {"recurring_id": row["id"]}, bool(self.c.repo.get("recurring_items", user_id, row["id"]))
        if ptype == "mark_paid":
            before = self.c.repo.get("recurring_items", user_id, payload["recurring_id"])
            if not before:
                raise not_found("recurring item")
            after = self.planning.mark_paid(user_id, payload["recurring_id"])
            return {"next_due": after["next_due"]}, str(after["next_due"]) > str(before["next_due"])
        raise bad_request("Unsupported proposal type")
