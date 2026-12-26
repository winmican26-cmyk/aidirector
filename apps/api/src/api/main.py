import os
import uuid as _uuid
from contextlib import asynccontextmanager
from typing import Callable

import logfire
import sentry_sdk
import stripe
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from api.config import get_settings
from api.deps import require_metrics_access
from api.rate_limit import limiter
from api.startup_check import check_env
from api.routers import (
    api_keys,
    billing,
    brief_templates,
    c2pa,
    director_plans,
    dsr,
    engagement,
    exports,
    health,
    analytics,
    jobs,
    renders,
    uploads,
    webhook_endpoints,
    webhooks,
    ws_jobs,
)


# ── Observability ─────────────────────────────────────────────────────────────


def _init_observability(settings) -> None:
    if settings.sentry_dsn:
        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            release=os.environ.get("GIT_SHA", "dev"),
            traces_sample_rate=0.1,
            environment=settings.env,
        )
    if settings.logfire_token:
        logfire.configure(token=settings.logfire_token, service_name="aidirector-api")
        logfire.instrument_fastapi()
    if settings.stripe_secret_key:
        stripe.api_key = settings.stripe_secret_key


# ── Lifespan ──────────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    check_env(settings)
    _init_observability(settings)
    yield


# ── Security headers middleware ───────────────────────────────────────────────


class SecurityHeadersMiddleware:
    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                # Append rather than dict()-collapse: a response can
                # legitimately carry multiple headers with the same name
                # (e.g. multiple Set-Cookie), and dict() silently drops all
                # but the last one.
                headers = list(message.get("headers", []))
                headers.append((b"x-content-type-options", b"nosniff"))
                headers.append((b"x-frame-options", b"DENY"))
                headers.append((b"referrer-policy", b"strict-origin-when-cross-origin"))
                headers.append((b"permissions-policy", b"camera=(), microphone=(), geolocation=()"))
                headers.append((b"x-xss-protection", b"1; mode=block"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


# ── Request ID middleware ─────────────────────────────────────────────────────


class RequestIDMiddleware:
    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = str(_uuid.uuid4())
        scope["state"] = getattr(scope, "state", {})

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_id)


# ── Legacy /api/ deprecation headers ──────────────────────────────────────────
# Every router is mounted twice — once at /api/v1 (canonical) and once at the
# bare /api prefix (backward-compatible until clients migrate). Flag the
# legacy path in every response so it's visible in logs/browser devtools
# rather than an undated "until all clients migrate" TODO with no signal.
# TODO(2027-01-01): remove the legacy /api/ mount once client traffic to it
# is negligible (the Deprecation/Sunset headers below make this observable
# in access logs and any client-side network inspection).

_LEGACY_API_SUNSET = "Wed, 01 Jan 2027 00:00:00 GMT"


class LegacyApiDeprecationMiddleware:
    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"].startswith("/api/v1"):
            await self.app(scope, receive, send)
            return

        is_legacy = scope["path"].startswith("/api/")

        async def send_with_deprecation(message):
            if is_legacy and message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"deprecation", b"true"))
                headers.append((b"sunset", _LEGACY_API_SUNSET.encode()))
                headers.append(
                    (b"link", b'</api/v1' + scope["path"][4:].encode() + b'>; rel="successor-version"')
                )
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_deprecation)


# ── App factory ───────────────────────────────────────────────────────────────


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AI Director Agent",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.env != "production" else None,
        redoc_url="/redoc" if settings.env != "production" else None,
    )

    # Rate limiter state
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    # Middleware — applied bottom-up (last added = outermost)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Idempotency-Key"],
        expose_headers=[
            "X-Request-ID",
            "X-Provenance-Manifest-Url",
            "X-Provenance-Key-Id",
            "X-Provenance-Public-Key",
            "X-Content-Credential",
            "X-Content-Credential-DID",
        ],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(LegacyApiDeprecationMiddleware)

    # Prometheus metrics (exposed at /metrics). Open in dev/staging; in
    # production requires METRICS_TOKEN (see api.deps.require_metrics_access
    # — Prometheus scrapers can't carry a Firebase ID token, so this is a separate
    # shared-secret check, not user auth).
    Instrumentator().instrument(app).expose(
        app, dependencies=[Depends(require_metrics_access)]
    )

    # Routers (v1 — canonical prefix)
    app.include_router(health.router)
    app.include_router(uploads.router, prefix="/api/v1")
    app.include_router(jobs.router, prefix="/api/v1")
    app.include_router(director_plans.router, prefix="/api/v1")
    app.include_router(renders.router, prefix="/api/v1")
    app.include_router(brief_templates.router, prefix="/api/v1")
    app.include_router(exports.router, prefix="/api/v1")
    app.include_router(billing.router, prefix="/api/v1")
    app.include_router(engagement.router, prefix="/api/v1")
    app.include_router(c2pa.router, prefix="/api/v1")
    app.include_router(dsr.router, prefix="/api/v1")
    app.include_router(webhooks.router, prefix="/api/v1")
    app.include_router(webhook_endpoints.router, prefix="/api/v1")
    app.include_router(api_keys.router, prefix="/api/v1")
    app.include_router(analytics.router, prefix="/api/v1")
    app.include_router(ws_jobs.router)

    # Legacy /api/ prefix (backward-compatible until all clients migrate to v1)
    app.include_router(uploads.router, prefix="/api")
    app.include_router(jobs.router, prefix="/api")
    app.include_router(director_plans.router, prefix="/api")
    app.include_router(renders.router, prefix="/api")
    app.include_router(brief_templates.router, prefix="/api")
    app.include_router(exports.router, prefix="/api")
    app.include_router(billing.router, prefix="/api")
    app.include_router(engagement.router, prefix="/api")
    app.include_router(c2pa.router, prefix="/api")
    app.include_router(dsr.router, prefix="/api")
    app.include_router(webhooks.router, prefix="/api")
    app.include_router(webhook_endpoints.router, prefix="/api")
    app.include_router(api_keys.router, prefix="/api")
    app.include_router(analytics.router, prefix="/api")

    return app


app = create_app()
