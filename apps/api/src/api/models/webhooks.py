"""Outbound webhook models — tenant-registered delivery endpoints + audit log.

Distinct from the *inbound* webhook handling in `api.routers.webhooks`
(Clerk/Stripe signature verification). These models back the outbound
notification system: a tenant registers a URL + a set of event names, and
`api.services.webhook_delivery.deliver_webhook_event` POSTs a signed JSON
payload to it whenever a subscribed pipeline event fires.

  - `WebhookEndpoint` — one registered destination URL per tenant, with an
    HMAC signing secret generated at creation (`secrets.token_urlsafe(32)`).
  - `WebhookDelivery` — one row per delivery *attempt* (not just per event).
    This is an audit/retry log, not fire-and-forget: every attempt (success
    or failure) is recorded so tenants can debug missed notifications via
    `GET /webhook-endpoints/{id}/deliveries`.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from api.models.base import Base, TimestampMixin, uuid_pk


class WebhookEndpoint(Base, TimestampMixin):
    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        Index("ix_webhook_endpoints_tenant_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # HMAC-SHA256 signing secret. Generated once at creation and shown to the
    # caller only in the create response — never returned by list/get.
    secret: Mapped[str] = mapped_column(String(128), nullable=False)
    # Subscribed event names, e.g. ["job.completed", "job.failed", "export.created"].
    events: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class WebhookDelivery(Base, TimestampMixin):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        Index("ix_webhook_deliveries_tenant_id", "tenant_id"),
        Index("ix_webhook_deliveries_webhook_endpoint_id", "webhook_endpoint_id"),
        Index("ix_webhook_deliveries_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    webhook_endpoint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # "pending" | "succeeded" | "failed"
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
