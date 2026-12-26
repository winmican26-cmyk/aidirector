"""API key model — long-lived credentials for the public developer API.

Distinct from Firebase ID tokens (short-lived, browser-session auth). An `ApiKey` is
a tenant-scoped credential a customer generates from the developer portal
(`POST /api-keys`) so external tooling — a CI pipeline, a script — can call
read-only public API routes without a live Firebase session. See
`api.deps.require_tenant_via_api_key_or_jwt` for the auth dependency that
accepts either credential type, and `api.services.api_keys` for generation
and verification.

Only `key_hash` (SHA-256 of the full raw key) is persisted. The raw key
itself exists only for the instant it's generated and is returned to the
caller once, in the `POST /api-keys` response — it is never stored and can
never be retrieved again.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from api.models.base import Base, TimestampMixin, uuid_pk


class ApiKey(Base, TimestampMixin):
    __tablename__ = "api_keys"
    __table_args__ = (
        Index("ix_api_keys_tenant_id", "tenant_id"),
        Index("ix_api_keys_key_hash", "key_hash", unique=True),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # User-given label, e.g. "CI pipeline".
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    # Display prefix shown in the dashboard, e.g. "aid_live_a1b2c3d4" — the
    # literal env prefix plus the first 8 chars of the random part. Not
    # sensitive on its own; never enough to reconstruct or verify the key.
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    # SHA-256 hex digest of the full raw key. The raw key is NEVER stored.
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # Firebase UID of whoever created the key (audit trail).
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
