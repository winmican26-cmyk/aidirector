"""Outbound webhook delivery — notify tenants when pipeline events fire.

Distinct from `api.routers.webhooks` (inbound Clerk/Stripe signature
verification). This is the *outbound* half: a tenant registers a
`WebhookEndpoint` (see `api.models.webhooks`) with a URL and a list of
subscribed event names, and pipeline code calls `deliver_webhook_event(...)`
at the real state-transition points (job succeeded/failed, export created).

Design constraints (see task spec):
  - Synchronous, at most one retry (2 attempts total), 5s timeout per
    attempt. This must never become a bottleneck in the job pipeline.
  - Every attempt is recorded as a `WebhookDelivery` row — audit/retry log,
    not fire-and-forget. Callers can inspect delivery history via
    `GET /webhook-endpoints/{id}/deliveries`.
  - Never raises. A webhook delivery failure (network error, non-2xx
    response, DB error looking up endpoints) must never fail or roll back
    the pipeline operation that triggered it. Callers should still wrap
    their call in try/except as defense in depth (see
    `api.services.state_transitions` and `api.services.export_persistence`).

Payload signing: `X-Webhook-Signature: sha256=<hmac-sha256 hex digest of
the raw JSON body, keyed by the endpoint's secret>`. Tenants verify with:

    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    hmac.compare_digest(f"sha256={expected}", received_header)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import WebhookDelivery, WebhookEndpoint

log = logging.getLogger(__name__)

_TIMEOUT_S = 5.0
_MAX_ATTEMPTS = 2  # 1 original attempt + 1 retry, synchronous


def sign_payload(secret: str, body: bytes) -> str:
    """`sha256=<hex digest>` — the value sent in X-Webhook-Signature."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def deliver_webhook_event(
    db: Session,
    *,
    tenant_id: uuid.UUID | str,
    event_type: str,
    payload: dict[str, Any],
) -> list[WebhookDelivery]:
    """POST `payload` to every active endpoint of `tenant_id` subscribed to
    `event_type`. Returns the `WebhookDelivery` rows written (one per
    matching endpoint). Never raises — errors are logged and swallowed.
    """
    deliveries: list[WebhookDelivery] = []
    try:
        endpoints = (
            db.execute(
                select(WebhookEndpoint).where(
                    WebhookEndpoint.tenant_id == tenant_id,
                    WebhookEndpoint.is_active.is_(True),
                )
            )
            .scalars()
            .all()
        )
    except Exception:
        log.exception(
            "webhook_delivery: failed to look up endpoints for tenant=%s event=%s",
            tenant_id,
            event_type,
        )
        return deliveries

    for endpoint in endpoints:
        if event_type not in (endpoint.events or []):
            continue  # not subscribed — skip, no delivery row written
        try:
            deliveries.append(
                _deliver_to_endpoint(db, endpoint=endpoint, event_type=event_type, payload=payload)
            )
        except Exception:
            # _deliver_to_endpoint already swallows HTTP-level failures; this
            # guards against anything else (e.g. a DB error mid-write).
            log.exception(
                "webhook_delivery: unexpected error delivering endpoint=%s event=%s",
                endpoint.id,
                event_type,
            )

    return deliveries


def _deliver_to_endpoint(
    db: Session,
    *,
    endpoint: WebhookEndpoint,
    event_type: str,
    payload: dict[str, Any],
) -> WebhookDelivery:
    """Attempt delivery to one endpoint (up to `_MAX_ATTEMPTS` times) and
    record the outcome as a `WebhookDelivery` row, written regardless of
    success or failure."""
    delivery = WebhookDelivery(
        id=uuid.uuid4(),
        tenant_id=endpoint.tenant_id,
        webhook_endpoint_id=endpoint.id,
        event_type=event_type,
        payload=payload,
        status="pending",
        attempt_count=0,
    )
    db.add(delivery)
    db.flush()

    body = json.dumps(payload, default=str).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Signature": sign_payload(endpoint.secret, body),
        "X-Webhook-Event": event_type,
        "X-Webhook-Delivery-Id": str(delivery.id),
    }

    response_status: int | None = None
    succeeded = False
    last_error: str | None = None

    try:
        with httpx.Client(timeout=_TIMEOUT_S) as client:
            for attempt in range(1, _MAX_ATTEMPTS + 1):
                delivery.attempt_count = attempt
                delivery.last_attempted_at = datetime.now(timezone.utc)
                try:
                    resp = client.post(endpoint.url, content=body, headers=headers)
                    response_status = resp.status_code
                    if 200 <= resp.status_code < 300:
                        succeeded = True
                        break
                    last_error = f"HTTP {resp.status_code}"
                except httpx.HTTPError as exc:
                    last_error = str(exc)
                    log.warning(
                        "webhook_delivery: attempt %d/%d failed endpoint=%s event=%s error=%s",
                        attempt,
                        _MAX_ATTEMPTS,
                        endpoint.id,
                        event_type,
                        exc,
                    )
    except Exception as exc:  # pragma: no cover - defensive: httpx.Client() itself
        last_error = str(exc)
        log.exception(
            "webhook_delivery: client setup failed endpoint=%s event=%s",
            endpoint.id,
            event_type,
        )

    delivery.status = "succeeded" if succeeded else "failed"
    delivery.response_status_code = response_status
    db.flush()

    if not succeeded:
        log.warning(
            "webhook_delivery: giving up endpoint=%s event=%s after %d attempt(s) (%s)",
            endpoint.id,
            event_type,
            delivery.attempt_count,
            last_error,
        )

    return delivery
