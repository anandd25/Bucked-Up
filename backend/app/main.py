"""FastAPI application factory: middleware (trace id, security headers, size cap, IP rate limit), routers, error handling."""
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.container import Container, build_container
from app.core.logging import setup_logging, trace_id_var, user_id_var
from app.deps import build_services
from app.routers import core, finance

log = logging.getLogger("api")
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{8,64}$")


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    s = settings or get_settings()
    setup_logging(s.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = container or build_container(s)
        app.state.container, app.state.services = c, build_services(c)
        yield

    app = FastAPI(title="BUCKED UP API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if s.app_env == "production" else "/docs", redoc_url=None, openapi_url=None if s.app_env == "production" else "/openapi.json")
    if container:  # tests/eager callers: initialise without waiting for lifespan
        app.state.container, app.state.services = container, build_services(container)

    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=False, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Confirm", "X-Request-ID"], expose_headers=["X-Request-ID"], max_age=600)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        t0 = time.perf_counter()
        rid = request.headers.get("x-request-id", "")
        tid = rid if SAFE_ID.match(rid) else uuid.uuid4().hex
        trace_id_var.set(tid)
        user_id_var.set("-")
        max_bytes = (s.max_upload_mb + 1) * 1024 * 1024
        if int(request.headers.get("content-length") or 0) > max_bytes:
            return JSONResponse({"detail": {"code": "too_large", "message": "Request body too large."}}, status_code=413, headers={"X-Request-ID": tid})
        c: Container | None = getattr(request.app.state, "container", None)
        ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?"))
        if c and request.url.path.startswith("/api") and not c.cache.rate_limit(f"ip:{ip}", s.rate_limit_per_min * 3):
            return JSONResponse({"detail": {"code": "rate_limited", "message": "Too many requests."}}, status_code=429, headers={"X-Request-ID": tid, "Retry-After": "30"})
        try:
            resp = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error")
            resp = JSONResponse({"detail": {"code": "internal_error", "message": "Something went wrong. Please try again."}}, status_code=500)
        resp.headers.update({"X-Request-ID": tid, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                             "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'", "Cache-Control": "no-store",
                             "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        if s.app_env == "production":
            resp.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        log.info("request", extra={"extra_fields": {"method": request.method, "path": request.url.path, "status": resp.status_code,
                                                    "ms": int((time.perf_counter() - t0) * 1000)}})
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError):
        errs = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()[:5]]
        return JSONResponse({"detail": {"code": "validation_error", "message": "Invalid request.", "errors": errs}}, status_code=422)

    app.include_router(core.system)
    app.include_router(core.router)
    app.include_router(finance.router)
    return app


def app_factory() -> FastAPI:  # uvicorn --factory app.main:app_factory
    return create_app()
