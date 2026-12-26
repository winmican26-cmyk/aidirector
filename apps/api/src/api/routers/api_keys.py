"""API Keys router — tenant-managed public API credentials.

Lets a tenant mint API keys from the developer portal (`/developers` in the
web app) so external tooling can call read-only public API routes (see
`api.deps.TenantRowViaApiKeyOrJwt` and the routes in `api.routers.jobs`
that opt into it) without a live Firebase browser session.

This router itself is tenant-scoped via the Firebase-authenticated `TenantRow`
dependency, deliberately NOT `TenantRowViaApiKeyOrJwt` — managing your own
keys (minting new ones, revoking old ones) requires being logged into the
dashboard, not just holding another API key.

POST   /api-keys        mint a new key (raw key shown once, in this response only)
GET    /api-keys         list caller's own keys (never returns the raw key or hash)
DELETE /api-keys/{id}    revoke (404s for another tenant's key)
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.deps import Claims, DbSession, TenantRow
from api.models import ApiKey
from api.services.api_keys import generate_api_key

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


# --- I/O schemas -------------------------------------------------------------

class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=256)


class ApiKeyOut(BaseModel):
    """List shape — the raw key and its hash are intentionally omitted."""

    id: str
    tenant_id: str
    name: str
    key_prefix: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None


class ApiKeyCreateOut(ApiKeyOut):
    """Create-response shape — the plaintext key, shown only this once."""

    key: str


# --- Endpoints -----------------------------------------------------------------

@router.post("", response_model=ApiKeyCreateOut, status_code=status.HTTP_201_CREATED)
def create_api_key(
    body: ApiKeyCreate, tenant: TenantRow, claims: Claims, db: DbSession
) -> ApiKeyCreateOut:
    full_key, prefix, key_hash = generate_api_key()
    row = ApiKey(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=body.name,
        key_prefix=prefix,
        key_hash=key_hash,
        created_by=claims.user_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return ApiKeyCreateOut(
        id=str(row.id),
        tenant_id=str(row.tenant_id),
        name=row.name,
        key_prefix=row.key_prefix,
        created_at=row.created_at.isoformat(),
        last_used_at=None,
        revoked_at=None,
        key=full_key,
    )


@router.get("", response_model=list[ApiKeyOut])
def list_api_keys(tenant: TenantRow, db: DbSession) -> list[ApiKeyOut]:
    rows = db.execute(
        select(ApiKey).where(ApiKey.tenant_id == tenant.id).order_by(ApiKey.created_at.desc())
    ).scalars().all()
    return [_serialize(r) for r in rows]


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def revoke_api_key(key_id: uuid.UUID, tenant: TenantRow, db: DbSession) -> Response:
    row = _get_or_404(db, key_id, tenant.id)
    row.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Helpers ----------------------------------------------------------------

def _get_or_404(db: DbSession, key_id: uuid.UUID, tenant_id: uuid.UUID) -> ApiKey:
    row = db.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API key not found")
    return row


def _serialize(row: ApiKey) -> ApiKeyOut:
    return ApiKeyOut(
        id=str(row.id),
        tenant_id=str(row.tenant_id),
        name=row.name,
        key_prefix=row.key_prefix,
        created_at=row.created_at.isoformat(),
        last_used_at=row.last_used_at.isoformat() if row.last_used_at else None,
        revoked_at=row.revoked_at.isoformat() if row.revoked_at else None,
    )
