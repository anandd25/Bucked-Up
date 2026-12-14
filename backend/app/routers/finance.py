"""Analytics, budgets, goals, recurring bills, alerts, copilot, proposals and audit endpoints."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Query

from app.core.errors import bad_request
from app.core.security import AuthUser, current_user, rate_limited
from app.core.serialize import api_safe
from app.deps import Services, svc
from app.domain import analysis, forecast as fc
from app.domain.models import BudgetIn, ContributionIn, CopilotIn, GoalIn, Period, RecurringIn, RecurringPatch, ScenarioIn

router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ analytics (all numbers computed in code)
@router.get("/analytics/summary")
def summary(period: Period | None = None, start: date | None = None, end: date | None = None,
            user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    today = s.c.today()
    if period:
        start, end = analysis.period_range(period, today)
    if not start or not end or start > end:
        raise bad_request("Provide a period, or start <= end.")
    key = f"summary:{start}:{end}"
    hit = s.c.cache.get(user.id, key)
    if hit is None:
        hit = api_safe(analysis.summary(s.ledger.all(user.id), start, end))
        s.c.cache.put(user.id, key, hit, s.c.settings.cache_ttl_s)
    return hit


@router.get("/analytics/unusual")
def unusual(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    found = [a for a in analysis.anomalies(s.ledger.all(user.id))]
    return api_safe([{"type": a["type"], "txn": a["txn"], "ratio": a.get("ratio"), "category_median": a.get("category_median"), "reason": a.get("reason")} for a in found])


@router.get("/analytics/duplicates")
def duplicates(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe([{"copies": len(g), "txns": g} for g in analysis.suspect_duplicates(s.ledger.all(user.id))])


@router.get("/analytics/recurring")
def recurring(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(analysis.recurring(s.ledger.all(user.id), s.c.today()))


@router.get("/analytics/forecast")
def forecast(horizon_days: int = Query(30, ge=7, le=90), user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(fc.forecast(s.ledger.all(user.id), s.ledger.profile(user.id), s.planning.recurring(user.id), s.c.today(), ScenarioIn(horizon_days=horizon_days)))


@router.post("/analytics/what-if")
def what_if(body: ScenarioIn, user: AuthUser = Depends(rate_limited("whatif", 30)), s: Services = Depends(svc)):
    return api_safe(fc.what_if(s.ledger.all(user.id), s.ledger.profile(user.id), s.planning.recurring(user.id), s.c.today(), body))


@router.get("/analytics/health")
def health(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(fc.health(s.ledger.all(user.id), s.ledger.profile(user.id), s.planning.budgets(user.id), s.planning.recurring(user.id), s.c.today()))


# ------------------------------------------------------------------ budgets & goals
@router.get("/budgets")
def budgets_status(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.budget_status(user.id, s.c.today()))


@router.put("/budgets/{category}")
def put_budget(category: str, body: BudgetIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.set_budget(user.id, category, body.limit_amount))


@router.get("/goals")
def list_goals(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.goals(user.id))


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.add_goal(user.id, body))


@router.get("/goals/plan")
def goal_plan(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.goal_plan(user.id, s.c.today()))


@router.post("/goals/plan/propose-cuts")
def propose_cuts(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """Turns the planner's suggested cuts into an approvable proposal that updates budget limits. Nothing is paid or moved."""
    plan = s.planning.goal_plan(user.id, s.c.today())
    if not plan["cuts"]:
        raise bad_request("No cuts are needed or possible for your current goals.", "no_cuts")
    cuts = [{"category": c["category"], "limit_amount": c["new_limit"]} for c in plan["cuts"]]
    return api_safe(s.proposals.create(user.id, "apply_goal_cuts", api_safe({"cuts": cuts}), "Apply suggested budget limits for your goals"))


@router.post("/goals/{goal_id}/contributions")
def contribute(goal_id: str, body: ContributionIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """Records money YOU set aside. This app never moves money."""
    return api_safe(s.planning.contribute(user.id, goal_id, body.amount))


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    s.planning.delete_goal(user.id, goal_id)


# ------------------------------------------------------------------ recurring bills, reminders and alerts
@router.get("/recurring")
def list_recurring(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.recurring(user.id))


@router.post("/recurring", status_code=201)
def add_recurring(body: RecurringIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.add_recurring(user.id, body))


@router.post("/recurring/{item_id}/paid")
def mark_paid(item_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.mark_paid(user.id, item_id))


@router.patch("/recurring/{item_id}")
def update_reminder(item_id: str, body: RecurringPatch, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.planning.update_reminder(user.id, item_id, body.model_dump()))


@router.delete("/recurring/{item_id}", status_code=204)
def delete_recurring(item_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    s.planning.delete_recurring(user.id, item_id)


@router.get("/alerts")
def alerts(include_dismissed: bool = False, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return s.planning.alerts(user.id, s.c.today(), include_dismissed)


@router.post("/alerts/{alert_id}/dismiss", status_code=204)
def dismiss(alert_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    s.planning.dismiss_alert(user.id, alert_id[:200])


@router.post("/alerts/{alert_id}/restore", status_code=204)
def restore(alert_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    s.planning.restore_alert(user.id, alert_id[:200])


# ------------------------------------------------------------------ copilot, proposals, audit
@router.post("/copilot/chat")
def chat(body: CopilotIn, user: AuthUser = Depends(rate_limited("copilot", 20)), s: Services = Depends(svc)):
    return s.copilot.chat(user.id, body.message, [t.model_dump() for t in body.history])


@router.get("/proposals")
def list_proposals(status: str | None = Query(None, pattern="^(pending|applied|rejected|failed)$"), user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.proposals.list(user.id, status))


@router.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.proposals.decide(user.id, proposal_id, True))


@router.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.proposals.decide(user.id, proposal_id, False))


@router.get("/audit")
def audit_log(limit: int = Query(50, ge=1, le=200), user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.c.repo.select("audit_logs", user.id, order="seq", desc=True, limit=limit))


@router.get("/audit/verify")
def audit_verify(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return s.audit.verify(user.id)
