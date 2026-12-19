"""Health, profile, privacy (data deletion), statement import, transactions."""
import re
from datetime import date

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile

from app.config import CATEGORIES
from app.core.errors import AppError, bad_request
from app.core.security import AuthUser, current_user, rate_limited
from app.core.serialize import api_safe
from app.deps import Services, svc
from app.domain.models import CategoryCorrectionIn, MarkDuplicatesIn, ProfileIn

system = APIRouter(tags=["system"])
router = APIRouter(prefix="/api/v1")

USER_TABLES = ["agent_steps", "agent_runs", "proposals", "alert_dismissals", "goal_contributions", "goals", "recurring_items", "budgets",
               "merchant_rules", "transactions", "imports", "profiles"]  # audit_logs are retained (append-only)


@system.get("/healthz")
def healthz():
    return {"status": "ok"}


@system.get("/readyz")
def readyz(request: Request):
    s: Services = svc(request)
    checks = {"storage": s.c.repo.ping(), "cache": s.c.cache.ping(), "vectors": s.c.vectors.ping()}
    ready = checks["storage"]  # cache, vectors and the LLM degrade gracefully, storage does not
    llm = s.c.llm.status() if hasattr(s.c.llm, "status") else {"configured": bool(s.c.llm.available), "ok": True, "issue": None}
    return {"status": "ready" if ready else "degraded", "checks": checks, "backends": s.c.backends(),
            "llm": "configured" if s.c.llm.available else "not configured (copilot unavailable)", "llm_issue": llm["issue"],
            "llm_providers": llm.get("providers", [])}


@router.get("/copilot/status")
def copilot_status(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """Lets the chat say up front whether the AI model is on, and what the last Groq problem was."""
    llm = s.c.llm.status() if hasattr(s.c.llm, "status") else {"configured": bool(s.c.llm.available), "ok": True, "issue": None}
    return {"llm": llm}


# ------------------------------------------------------------------ profile / privacy
@router.get("/me")
def me(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe({"user": user.model_dump(), "profile": s.ledger.profile(user.id), "categories": CATEGORIES})


@router.put("/me")
def update_me(body: ProfileIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.ledger.save_profile(user.id, body))


@router.delete("/me/data")
def delete_my_data(x_confirm: str = Header(default=""), user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """Erase everything stored for this user (ledger, rules, goals, vector memory). The audit trail is kept, append-only."""
    if x_confirm != "delete-my-data":
        raise bad_request("Send header 'X-Confirm: delete-my-data' to confirm.", "confirmation_required")
    counts = {t: s.c.repo.delete(t, user.id, {}) for t in USER_TABLES}
    try:
        s.c.vectors.delete_namespace(user.id)
    except Exception:  # noqa: BLE001
        counts["vector_memory"] = "failed, retry later"
    s.audit.log(user.id, "user", "data.deleted", "user", user.id, {"tables": len(USER_TABLES)})
    s.c.cache.bump(user.id)
    return {"deleted": counts}


# ------------------------------------------------------------------ import: stage -> approve
def _idempotent(s: Services, user: AuthUser, scope: str, key: str | None, fn):
    if not key:
        return fn()
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,80}", key):
        raise bad_request("Idempotency-Key must be 8-80 URL-safe characters.")
    cache_key = f"idemres:{user.id}:{scope}:{key}"
    hit = s.c.cache.get_raw(cache_key)
    if hit is not None:
        return {**hit, "idempotent_replay": True}
    result = api_safe(fn())
    s.c.cache.put_raw(cache_key, result, 86400)
    return result


@router.post("/imports", status_code=201)
def upload_statement(file: UploadFile = File(...), idempotency_key: str | None = Header(default=None),
                     user: AuthUser = Depends(rate_limited("import", 10)), s: Services = Depends(svc)):
    name = re.sub(r"[^\w.\- ]", "_", file.filename or "statement.csv")[:120]
    if not name.lower().endswith((".csv", ".txt")):
        raise AppError(415, "unsupported_file", "Only CSV statements are supported right now. PDF parsing is planned.")
    limit = s.c.settings.max_upload_mb * 1024 * 1024
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise AppError(413, "file_too_large", f"File is larger than {s.c.settings.max_upload_mb} MB.")
    return _idempotent(s, user, "import", idempotency_key, lambda: s.ledger.stage_import(user.id, name, content))


@router.get("/imports")
def list_imports(user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    rows = s.c.repo.select("imports", user.id, {"status": "approved"}, order="created_at", desc=True, limit=50)
    return api_safe([{k: r.get(k) for k in ("id", "file_name", "added", "skipped", "created_at")} for r in rows])


@router.get("/imports/{import_id}")
def get_import(import_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    imp = s.c.repo.get("imports", user.id, import_id)
    if not imp:
        raise AppError(404, "not_found", "import not found")
    return api_safe({k: imp[k] for k in ("id", "file_name", "status", "insights", "quarantine", "added", "skipped") if k in imp} | {"rows": imp.get("rows", [])[:300]})


@router.post("/imports/{import_id}/approve")
def approve_import(import_id: str, body: dict | None = None, idempotency_key: str | None = Header(default=None),
                   user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    body = body or {}
    overrides = {str(k): str(v) for k, v in (body.get("category_overrides") or {}).items()}
    skip = [str(x) for x in (body.get("skip_ids") or [])][:5000]
    return _idempotent(s, user, f"approve:{import_id}", idempotency_key, lambda: s.ledger.approve_import(user.id, import_id, overrides, skip))


@router.post("/imports/{import_id}/discard", status_code=204)
def discard_import(import_id: str, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    s.ledger.discard_import(user.id, import_id)


# ------------------------------------------------------------------ transactions
@router.get("/transactions")
def list_transactions(q: str | None = Query(None, max_length=60), category: str | None = None, direction: str | None = Query(None, pattern="^(debit|credit)$"),
                      status: str | None = Query(None, pattern="^(ok|needs_review|duplicate)$"), start: date | None = None, end: date | None = None,
                      offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
                      user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    return api_safe(s.ledger.page(user.id, q=q, category=category, direction=direction, start=start, end=end, status=status, offset=offset, limit=limit))


@router.post("/transactions/ai-categorise")
def ai_categorise(user: AuthUser = Depends(rate_limited("ai_categorise", 6)), s: Services = Depends(svc)):
    """AI layer for low-confidence rows: suggests categories and returns ONE pending proposal. Nothing changes until approved."""
    groups = s.ledger.ai_suggestions(user.id)
    if not groups:
        return {"suggestions": [], "proposal": None, "llm": s.c.llm.available}
    payload, reason = s.ledger.ai_proposal(groups)
    proposal = s.proposals.create(user.id, "ai_recategorise", api_safe(payload), reason)
    shown = [{k: g[k] for k in ("merchant", "from", "to", "confidence", "source", "count", "total", "sure", "kind")} for g in groups]
    return api_safe({"suggestions": shown, "proposal": proposal, "llm": s.c.llm.available})


@router.post("/transactions/mark-duplicates")
def mark_duplicates(body: MarkDuplicatesIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """The user flags extra copies of a payment as duplicates. They stop counting in totals."""
    return {"marked": s.ledger.mark_duplicates(user.id, body.txn_ids)}


@router.patch("/transactions/{txn_id}/category")
def correct_category(txn_id: str, body: CategoryCorrectionIn, user: AuthUser = Depends(current_user), s: Services = Depends(svc)):
    """The user's correction. Saved as a merchant rule and into vector memory so the AI treats it this way from now on."""
    return s.ledger.correct_category(user.id, txn_id, body.category, body.apply_to_merchant)
