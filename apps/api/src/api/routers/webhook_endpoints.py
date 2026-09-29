"""Webhook Endpoints router — tenant-managed outbound webhook registrations.

Distinct from `api.routers.webhooks` (inbound Clerk/Stripe signature
verification). This router lets a tenant register a URL to receive
outbound pipeline notifications (job.completed, job.failed,
export.created, ...) — delivery itself is handled by
`api.services.webhook_delivery.deliver_webhook_event`.

POST   /webhook-endpoints                     register a new endpoint (secret shown once)
GET    /webhook-endpoints                     list caller's own endpoints (no secret)
DELETE /webhook-endpoints/{id}                 delete (404s for another tenant's endpoint)
GET    /webhook-endpoints/{id}/deliveries      recent delivery attempts (debugging)
"""
from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from api.deps import DbSession, TenantRow
from api.models import WebhookDelivery, WebhookEndpoint

router = APIRouter(prefix="/webhook-endpoints", tags=["webhook-endpoints"])


# --- I/O schemas -------------------------------------------------------------

class WebhookEndpointCreate(BaseModel):
    url: str = Field(..., max_length=2048)
    events: list[str] = Field(default_factory=list)
    is_active: bool = True


class WebhookEndpointOut(BaseModel):
    """List/get shape — secret is intentionally omitted."""

    id: str
    tenant_id: str
    url: str
    events: list[str]
    is_active: bool
    created_at: str


class WebhookEndpointCreateOut(WebhookEndpointOut):
    """Create-response shape — the plaintext secret, shown only this once."""

    secret: str


class WebhookDeliveryOut(BaseModel):
    id: str
    webhook_endpoint_id: str
    event_type: str
    status: str
    attempt_count: int
    response_status_code: int | None
    last_attempted_at: str | None
    created_at: str


# --- Endpoints -----------------------------------------------------------------

@router.post("", response_model=WebhookEndpointCreateOut, status_code=status.HTTP_201_CREATED)
def create_webhook_endpoint(
    body: WebhookEndpointCreate, tenant: TenantRow, db: DbSession
) -> WebhookEndpointCreateOut:
    row = WebhookEndpoint(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        url=body.url,
        secret=secrets.token_urlsafe(32),
        events=body.events,
        is_active=body.is_active,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return WebhookEndpointCreateOut(
        id=str(row.id),
        tenant_id=str(row.tenant_id),
        url=row.url,
        events=row.events or [],
        is_active=bool(row.is_active),
        created_at=row.created_at.isoformat(),
        secret=row.secret,
    )


@router.get("", response_model=list[WebhookEndpointOut])
def list_webhook_endpoints(tenant: TenantRow, db: DbSession) -> list[WebhookEndpointOut]:
    rows = db.execute(
        select(WebhookEndpoint)
        .where(WebhookEndpoint.tenant_id == tenant.id)
        .order_by(WebhookEndpoint.created_at.desc())
    ).scalars().all()
    return [_serialize(r) for r in rows]


@router.delete("/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_webhook_endpoint(
    endpoint_id: uuid.UUID, tenant: TenantRow, db: DbSession
) -> Response:
    row = _get_or_404(db, endpoint_id, tenant.id)
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{endpoint_id}/deliveries", response_model=list[WebhookDeliveryOut])
def list_webhook_deliveries(
    endpoint_id: uuid.UUID,
    tenant: TenantRow,
    db: DbSession,
    limit: int = Query(default=50, le=200),
) -> list[WebhookDeliveryOut]:
    # Confirm the endpoint exists and belongs to the caller's tenant before
    # returning its delivery log — 404s (not 403s) for another tenant's
    # endpoint so existence isn't leaked.
    _get_or_404(db, endpoint_id, tenant.id)

    rows = db.execute(
        select(WebhookDelivery)
        .where(
            WebhookDelivery.webhook_endpoint_id == endpoint_id,
            WebhookDelivery.tenant_id == tenant.id,
        )
        .order_by(WebhookDelivery.created_at.desc())
        .limit(limit)
    ).scalars().all()
    return [
        WebhookDeliveryOut(
            id=str(d.id),
            webhook_endpoint_id=str(d.webhook_endpoint_id),
            event_type=d.event_type,
            status=d.status,
            attempt_count=d.attempt_count,
            response_status_code=d.response_status_code,
            last_attempted_at=d.last_attempted_at.isoformat() if d.last_attempted_at else None,
            created_at=d.created_at.isoformat(),
        )
        for d in rows
    ]


# --- Helpers ----------------------------------------------------------------

def _get_or_404(db: DbSession, endpoint_id: uuid.UUID, tenant_id: uuid.UUID) -> WebhookEndpoint:
    row = db.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.id == endpoint_id,
            WebhookEndpoint.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhook endpoint not found")
    return row


def _serialize(row: WebhookEndpoint) -> WebhookEndpointOut:
    return WebhookEndpointOut(
        id=str(row.id),
        tenant_id=str(row.tenant_id),
        url=row.url,
        events=row.events or [],
        is_active=bool(row.is_active),
        created_at=row.created_at.isoformat(),
    )
