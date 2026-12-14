"""Budgets, goals, recurring bills/reminders and alerts."""
from datetime import date, timedelta
from decimal import Decimal

from app.config import CATEGORIES
from app.container import Container
from app.core.errors import bad_request, not_found
from app.domain import analysis
from app.domain.alerts import build_alerts
from app.domain.analysis import add_months
from app.domain.goals import plan_goals, typical_month
from app.domain.models import BudgetIn, GoalIn, RecurringIn
from app.infra.db import D
from app.services.audit import Audit
from app.services.ledger import Ledger


class Planning:
    def __init__(self, c: Container, ledger: Ledger) -> None:
        self.c, self.ledger, self.audit = c, ledger, Audit(c)

    # ------------------------------------------------------------ budgets
    def budgets(self, user_id: str) -> dict[str, Decimal]:
        return {r["category"]: D(r["limit_amount"]) for r in self.c.repo.select("budgets", user_id)}

    def set_budget(self, user_id: str, category: str, limit: Decimal, actor: str = "user") -> dict:
        if category not in CATEGORIES or category == "Income":
            raise bad_request(f"Cannot set a budget for '{category}'.")
        existing = self.c.repo.select("budgets", user_id, {"category": category}, limit=1)
        if existing:
            row = self.c.repo.update("budgets", user_id, {"category": category}, {"limit_amount": limit})[0]
        else:
            row = self.c.repo.insert("budgets", [{"user_id": user_id, "category": category, "limit_amount": limit}])[0]
        self.audit.log(user_id, actor, "budget.set", "budget", category, {"limit": limit})
        self.c.cache.bump(user_id)
        return row

    def budget_status(self, user_id: str, today: date) -> dict:
        prof = self.ledger.profile(user_id)
        return analysis.budget_status(self.ledger.all(user_id), self.budgets(user_id), today, int(prof.get("alert_threshold") or 80))

    # ------------------------------------------------------------ goals
    def goals(self, user_id: str) -> list[dict]:
        return self.c.repo.select("goals", user_id, order="target_date")

    def add_goal(self, user_id: str, g: GoalIn) -> dict:
        if g.saved_amount >= g.target_amount:
            raise bad_request("Saved amount must be below the target.")
        row = self.c.repo.insert("goals", [{"user_id": user_id, **g.model_dump(mode="python")}])[0]
        self.audit.log(user_id, "user", "goal.created", "goal", row["id"], {"target": g.target_amount})
        self.c.cache.bump(user_id)
        return row

    def contribute(self, user_id: str, goal_id: str, amount: Decimal) -> dict:
        g = self.c.repo.get("goals", user_id, goal_id)
        if not g:
            raise not_found("goal")
        saved = min(D(g["target_amount"]), D(g["saved_amount"]) + amount)
        patch = {"saved_amount": saved}
        reached = saved >= D(g["target_amount"]) and not g.get("reached_at")
        if reached:
            patch["reached_at"] = self.c.today().isoformat()
        row = self.c.repo.update("goals", user_id, {"id": goal_id}, patch)[0]
        self.c.repo.insert("goal_contributions", [{"user_id": user_id, "goal_id": goal_id, "amount": amount}])
        self.audit.log(user_id, "user", "goal.contribution", "goal", goal_id, {"amount": amount, "reached": reached})
        self.c.cache.bump(user_id)
        return {**row, "just_reached": reached}

    def delete_goal(self, user_id: str, goal_id: str) -> None:
        if not self.c.repo.delete("goals", user_id, {"id": goal_id}):
            raise not_found("goal")
        self.c.repo.delete("goal_contributions", user_id, {"goal_id": goal_id})
        self.audit.log(user_id, "user", "goal.deleted", "goal", goal_id)
        self.c.cache.bump(user_id)

    def goal_plan(self, user_id: str, today: date) -> dict:
        prof = self.ledger.profile(user_id)
        base = typical_month(self.ledger.all(user_id), prof, today)
        return {"base": base, **plan_goals(self.goals(user_id), base, today)}

    # ------------------------------------------------------------ recurring bills & reminders
    def recurring(self, user_id: str) -> list[dict]:
        return self.c.repo.select("recurring_items", user_id, order="next_due")

    def add_recurring(self, user_id: str, r: RecurringIn, *, auto_detected: bool = False, actor: str = "user") -> dict:
        row = self.c.repo.insert("recurring_items", [{"user_id": user_id, "auto_detected": auto_detected, **r.model_dump(mode="python")}])[0]
        self.audit.log(user_id, actor, "recurring.added", "recurring", row["id"], {"name": r.name, "amount": r.amount, "cycle": r.cycle})
        self.c.cache.bump(user_id)
        return row

    def mark_paid(self, user_id: str, item_id: str) -> dict:
        """Records that the USER paid it. Advances the due date. No money moves."""
        it = self.c.repo.get("recurring_items", user_id, item_id)
        if not it:
            raise not_found("recurring item")
        d = date.fromisoformat(str(it["next_due"])[:10])
        nxt = d + timedelta(days=7) if it["cycle"] == "Weekly" else add_months(d, 1 if it["cycle"] == "Monthly" else 12)
        row = self.c.repo.update("recurring_items", user_id, {"id": item_id}, {"next_due": nxt, "last_paid": d})[0]
        self.audit.log(user_id, "user", "recurring.marked_paid", "recurring", item_id, {"next_due": nxt})
        self.c.cache.bump(user_id)
        return row

    def update_reminder(self, user_id: str, item_id: str, patch: dict) -> dict:
        patch = {k: v for k, v in patch.items() if v is not None}
        if not self.c.repo.get("recurring_items", user_id, item_id):
            raise not_found("recurring item")
        if not patch:
            return self.c.repo.get("recurring_items", user_id, item_id)
        row = self.c.repo.update("recurring_items", user_id, {"id": item_id}, patch)[0]
        self.audit.log(user_id, "user", "recurring.reminder_changed", "recurring", item_id, patch)
        self.c.cache.bump(user_id)
        return row

    def delete_recurring(self, user_id: str, item_id: str) -> None:
        if not self.c.repo.delete("recurring_items", user_id, {"id": item_id}):
            raise not_found("recurring item")
        self.audit.log(user_id, "user", "recurring.deleted", "recurring", item_id)
        self.c.cache.bump(user_id)

    # ------------------------------------------------------------ alerts
    def alerts(self, user_id: str, today: date, include_dismissed: bool = False) -> list[dict]:
        key = f"alerts:{today.isoformat()}"
        cached = self.c.cache.get(user_id, key)
        if cached is None:
            built = build_alerts(self.ledger.all(user_id), self.budgets(user_id), self.recurring(user_id), self.ledger.profile(user_id), today)
            cached = [self._flat(a) for a in built]
            self.c.cache.put(user_id, key, cached, self.c.settings.cache_ttl_s)
        dismissed = {r["alert_id"] for r in self.c.repo.select("alert_dismissals", user_id)}
        out = [{**a, "dismissed": a["id"] in dismissed} for a in cached]
        return out if include_dismissed else [a for a in out if not a["dismissed"]]

    @staticmethod
    def _flat(a: dict) -> dict:
        from app.core.serialize import api_safe
        return api_safe(a)

    def dismiss_alert(self, user_id: str, alert_id: str) -> None:
        if not self.c.repo.select("alert_dismissals", user_id, {"alert_id": alert_id}, limit=1):
            self.c.repo.insert("alert_dismissals", [{"user_id": user_id, "alert_id": alert_id}])
            self.audit.log(user_id, "user", "alert.dismissed", "alert", alert_id)
        self.c.cache.bump(user_id)

    def restore_alert(self, user_id: str, alert_id: str) -> None:
        self.c.repo.delete("alert_dismissals", user_id, {"alert_id": alert_id})
        self.c.cache.bump(user_id)
