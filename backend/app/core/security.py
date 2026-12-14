"""Authentication: verifies the Supabase access token the frontend sends as `Authorization: Bearer <jwt>`.

The server asks Supabase Auth who the token belongs to (works for any signing-key setup) and caches the answer
for 60 s in Redis, so a revoked token stops working within a minute. The service-role key is never sent to clients.
"""
import hashlib
import logging
import re

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel

from app.config import Settings
from app.container import Container
from app.core.errors import AppError
from app.core.logging import user_id_var
from app.core.resilience import CircuitBreaker, retry

log = logging.getLogger("auth")
_http = httpx.Client(timeout=httpx.Timeout(3.0, connect=2.0), limits=httpx.Limits(max_connections=20))
_breaker = CircuitBreaker("supabase-auth", threshold=5, reset_s=15)
DEV_ID = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


class AuthUser(BaseModel):
    id: str
    email: str | None = None


def unauthorized(msg: str = "Invalid or missing credentials.") -> AppError:
    return AppError(401, "unauthorized", msg)


def verify_token(token: str, s: Settings, c: Container) -> AuthUser:
    if s.auth_mode == "dev":
        if s.app_env == "production":
            raise unauthorized()
        if token.startswith("dev:") and DEV_ID.match(token[4:]):
            return AuthUser(id=token[4:], email=f"{token[4:]}@dev.local")
        raise unauthorized("Dev auth expects 'Bearer dev:<user-id>'.")
    key = "tok:" + hashlib.sha256(token.encode()).hexdigest()
    hit = c.cache.get_raw(key)
    if hit:
        return AuthUser(**hit)
    def call():
        # A rejected token is a normal answer, not a backend failure: return None so it cannot trip the circuit breaker.
        r = _http.get(f"{s.supabase_url}/auth/v1/user", headers={"apikey": s.supabase_anon_key, "Authorization": f"Bearer {token}"})
        if r.status_code in (401, 403):
            return None
        r.raise_for_status()
        return r.json()
    try:
        body = retry(lambda: _breaker.call(call), attempts=2, base_s=0.1, retry_on=(httpx.TransportError, httpx.HTTPStatusError))
    except Exception as exc:  # noqa: BLE001
        log.warning("auth backend unavailable: %s", type(exc).__name__)
        raise AppError(503, "auth_unavailable", "Authentication service is temporarily unavailable.") from exc
    if not body:
        raise unauthorized()
    user = AuthUser(id=body["id"], email=body.get("email"))
    c.cache.put_raw(key, user.model_dump(), 60)
    return user


def current_user(request: Request) -> AuthUser:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer ") or len(auth) < 12:
        raise unauthorized()
    c: Container = request.app.state.container
    user = verify_token(auth[7:].strip(), c.settings, c)
    user_id_var.set(user.id)
    return user


def rate_limited(name: str, per_min: int | None = None):
    """Per-user limiter dependency: Depends(rate_limited('copilot', 20))."""
    def dep(request: Request, user: AuthUser = Depends(current_user)) -> AuthUser:
        c: Container = request.app.state.container
        limit = per_min or c.settings.rate_limit_per_min
        if not c.cache.rate_limit(f"{name}:{user.id}", limit):
            raise AppError(429, "rate_limited", "Too many requests. Please slow down.")
        return user
    return dep
