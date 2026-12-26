import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from api.auth import AuthClaims, verify_firebase_token
from api.config import get_settings
from api.db import get_db
from api.models import Tenant
from api.services.api_keys import verify_api_key
from api.services.tenancy import get_or_create_tenant

# Public API key prefixes (see api.services.api_keys.generate_api_key).
# "aid_test_" is reserved for a future test-mode key type; not issued yet.
_API_KEY_PREFIXES = ("aid_live_", "aid_test_")


def require_claims(authorization: Annotated[str | None, Header()] = None) -> AuthClaims:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1]
    return verify_firebase_token(token)


def require_tenant_id(claims: Annotated[AuthClaims, Depends(require_claims)]) -> str:
    return claims.tenant_id


def require_tenant_row(
    db: Annotated[Session, Depends(get_db)],
    claims: Annotated[AuthClaims, Depends(require_claims)],
) -> Tenant:
    return get_or_create_tenant(db, claims)


def require_admin(claims: Annotated[AuthClaims, Depends(require_claims)]):
    if claims.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return claims


def require_tenant_via_api_key_or_jwt(
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> Tenant:
    """Public-API auth: accepts EITHER a Firebase ID token (existing browser-session
    flow) OR an API key, both passed the same way
    (`Authorization: Bearer <token>`) — distinguished by prefix.

    This is intentionally a *separate* dependency from `require_tenant_row`
    rather than a change to it: only routes that opt into API-key access
    (see api.routers.jobs) use this. Every other route keeps requiring a
    Firebase ID token exactly as before, so this never weakens JWT-only routes.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1]

    if token.startswith(_API_KEY_PREFIXES):
        tenant = verify_api_key(db, token)
        if tenant is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or revoked API key")
        return tenant

    claims = verify_firebase_token(token)
    return get_or_create_tenant(db, claims)


def require_metrics_access(authorization: Annotated[str | None, Header()] = None) -> None:
    """Gate for /metrics — Prometheus scrapers don't carry a Firebase ID token, so
    this is a separate shared-secret check, not `require_admin`.

    In development/staging, metrics stay open (convenient for local
    inspection). In production, a `METRICS_TOKEN` must be configured and
    presented as `Authorization: Bearer <token>` — if the token isn't
    configured at all in production, this fails closed (denies access)
    rather than silently leaving metrics public.
    """
    settings = get_settings()
    if settings.env != "production":
        return

    if not settings.metrics_token:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "METRICS_TOKEN not configured — /metrics is disabled in production until it is",
        )

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    token = authorization.split(" ", 1)[1]
    if not secrets.compare_digest(token, settings.metrics_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid metrics token")


DbSession = Annotated[Session, Depends(get_db)]
Tenant_ = Annotated[str, Depends(require_tenant_id)]
TenantRow = Annotated[Tenant, Depends(require_tenant_row)]
Claims = Annotated[AuthClaims, Depends(require_claims)]
AdminClaims = Annotated[AuthClaims, Depends(require_admin)]
TenantRowViaApiKeyOrJwt = Annotated[Tenant, Depends(require_tenant_via_api_key_or_jwt)]
