"""Unit tests for outbound webhook notifications.

Covers:
  - HMAC-SHA256 signature computation is correct and independently
    verifiable (the way a tenant's receiver would verify it).
  - `deliver_webhook_event` skips endpoints that are inactive or not
    subscribed to the event (no delivery row, no HTTP call).
  - A failed HTTP delivery is recorded as a `WebhookDelivery` row with
    status="failed" and never raises out of `deliver_webhook_event`.
  - The `webhook_endpoints` router only lets a tenant see/delete its own
    endpoints — mirrors the dependency-override pattern in
    test_dsr_admin_gate.py, but also overrides `get_db` with an in-memory
    SQLite session so the CRUD flow can run without a live Postgres.
"""
from __future__ import annotations

import hashlib
import hmac
import uuid
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.models import Tenant, WebhookDelivery, WebhookEndpoint
from api.models.base import Base
from api.services.webhook_delivery import deliver_webhook_event, sign_payload


# --- shared in-memory DB fixture ---------------------------------------------

@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _make_tenant(db: Session) -> Tenant:
    tenant = Tenant(id=uuid.uuid4(), slug=f"t-{uuid.uuid4().hex[:8]}", name="Test Tenant")
    db.add(tenant)
    db.flush()
    return tenant


def _make_endpoint(
    db: Session,
    tenant: Tenant,
    *,
    url: str = "https://example.com/hook",
    events: list[str] | None = None,
    is_active: bool = True,
    secret: str = "test-secret",
) -> WebhookEndpoint:
    endpoint = WebhookEndpoint(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        url=url,
        secret=secret,
        events=events if events is not None else ["job.completed"],
        is_active=is_active,
    )
    db.add(endpoint)
    db.flush()
    return endpoint


# --- HMAC signature ------------------------------------------------------------

class TestSignPayload:
    def test_signature_is_verifiable(self):
        secret = "sup3r-secret"
        body = b'{"event":"job.completed","job_id":"abc"}'

        header = sign_payload(secret, body)

        assert header.startswith("sha256=")
        expected_digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        assert header == f"sha256={expected_digest}"

    def test_signature_changes_with_body(self):
        secret = "sup3r-secret"
        h1 = sign_payload(secret, b"body-one")
        h2 = sign_payload(secret, b"body-two")
        assert h1 != h2

    def test_signature_changes_with_secret(self):
        body = b"same-body"
        h1 = sign_payload("secret-a", body)
        h2 = sign_payload("secret-b", body)
        assert h1 != h2

    def test_tampered_body_fails_verification(self):
        secret = "sup3r-secret"
        body = b'{"amount":100}'
        header = sign_payload(secret, body)

        tampered = b'{"amount":900}'
        expected_digest = hmac.new(secret.encode(), tampered, hashlib.sha256).hexdigest()
        assert header != f"sha256={expected_digest}"


# --- deliver_webhook_event: skip logic -----------------------------------------

class TestDeliverWebhookEventSkipsUnmatchedEndpoints:
    def test_inactive_endpoint_is_skipped(self, db_session: Session):
        tenant = _make_tenant(db_session)
        _make_endpoint(db_session, tenant, events=["job.completed"], is_active=False)
        db_session.commit()

        with patch("httpx.Client") as mock_client_cls:
            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant.id,
                event_type="job.completed",
                payload={"event": "job.completed"},
            )

        assert deliveries == []
        mock_client_cls.assert_not_called()
        assert db_session.query(WebhookDelivery).count() == 0

    def test_unsubscribed_event_is_skipped(self, db_session: Session):
        tenant = _make_tenant(db_session)
        _make_endpoint(db_session, tenant, events=["export.created"], is_active=True)
        db_session.commit()

        with patch("httpx.Client") as mock_client_cls:
            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant.id,
                event_type="job.completed",
                payload={"event": "job.completed"},
            )

        assert deliveries == []
        mock_client_cls.assert_not_called()
        assert db_session.query(WebhookDelivery).count() == 0

    def test_other_tenants_endpoint_is_not_delivered(self, db_session: Session):
        tenant_a = _make_tenant(db_session)
        tenant_b = _make_tenant(db_session)
        _make_endpoint(db_session, tenant_b, events=["job.completed"], is_active=True)
        db_session.commit()

        deliveries = deliver_webhook_event(
            db_session,
            tenant_id=tenant_a.id,
            event_type="job.completed",
            payload={"event": "job.completed"},
        )

        assert deliveries == []
        assert db_session.query(WebhookDelivery).count() == 0


# --- deliver_webhook_event: successful + failed delivery -----------------------

class TestDeliverWebhookEventDelivery:
    def test_successful_delivery_records_succeeded(self, db_session: Session):
        tenant = _make_tenant(db_session)
        endpoint = _make_endpoint(db_session, tenant, events=["job.completed"])
        db_session.commit()

        mock_response = MagicMock(status_code=200)
        with patch("httpx.Client") as mock_client_cls:
            mock_client = mock_client_cls.return_value.__enter__.return_value
            mock_client.post.return_value = mock_response

            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant.id,
                event_type="job.completed",
                payload={"event": "job.completed", "job_id": "j1"},
            )

        assert len(deliveries) == 1
        delivery = deliveries[0]
        assert delivery.status == "succeeded"
        assert delivery.response_status_code == 200
        assert delivery.attempt_count == 1
        assert delivery.webhook_endpoint_id == endpoint.id

        # Signature header was computed from the actual serialized body.
        call_kwargs = mock_client.post.call_args.kwargs
        sent_body = call_kwargs["content"]
        sent_headers = call_kwargs["headers"]
        expected_sig = sign_payload(endpoint.secret, sent_body)
        assert sent_headers["X-Webhook-Signature"] == expected_sig
        assert sent_headers["X-Webhook-Event"] == "job.completed"
        assert sent_headers["X-Webhook-Delivery-Id"] == str(delivery.id)

    def test_failed_http_delivery_is_recorded_and_does_not_raise(self, db_session: Session):
        tenant = _make_tenant(db_session)
        _make_endpoint(db_session, tenant, events=["job.failed"])
        db_session.commit()

        with patch("httpx.Client") as mock_client_cls:
            mock_client = mock_client_cls.return_value.__enter__.return_value
            mock_client.post.side_effect = httpx.ConnectError("boom", request=MagicMock())

            # Must not raise even though every attempt fails.
            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant.id,
                event_type="job.failed",
                payload={"event": "job.failed", "job_id": "j2"},
            )

        assert len(deliveries) == 1
        delivery = deliveries[0]
        assert delivery.status == "failed"
        assert delivery.response_status_code is None
        # 1 original attempt + 1 retry = 2 attempts, never more.
        assert delivery.attempt_count == 2
        assert mock_client.post.call_count == 2

        # The row is actually persisted in the session (audit log, not just
        # returned in-memory).
        persisted = db_session.query(WebhookDelivery).filter_by(id=delivery.id).one()
        assert persisted.status == "failed"

    def test_non_2xx_response_is_recorded_as_failed(self, db_session: Session):
        tenant = _make_tenant(db_session)
        _make_endpoint(db_session, tenant, events=["job.completed"])
        db_session.commit()

        mock_response = MagicMock(status_code=500)
        with patch("httpx.Client") as mock_client_cls:
            mock_client = mock_client_cls.return_value.__enter__.return_value
            mock_client.post.return_value = mock_response

            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant.id,
                event_type="job.completed",
                payload={"event": "job.completed"},
            )

        assert len(deliveries) == 1
        assert deliveries[0].status == "failed"
        assert deliveries[0].response_status_code == 500

    def test_endpoint_lookup_failure_is_swallowed(self, db_session: Session):
        """A DB error while looking up endpoints must not raise — the
        pipeline operation that triggered the webhook must never be
        affected by a webhook-delivery-layer bug."""
        tenant_id = uuid.uuid4()
        with patch.object(db_session, "execute", side_effect=RuntimeError("db exploded")):
            deliveries = deliver_webhook_event(
                db_session,
                tenant_id=tenant_id,
                event_type="job.completed",
                payload={"event": "job.completed"},
            )
        assert deliveries == []


# --- router: tenant scoping ------------------------------------------------------

def _build_client(engine, tenant_id: str):
    from api.auth import ClerkClaims
    from api.deps import require_claims
    from api.db import get_db
    from api.main import create_app

    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[require_claims] = lambda: ClerkClaims(
        user_id="user_1", tenant_id=tenant_id, email="a@b.com", role="member"
    )
    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def shared_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


class TestWebhookEndpointsRouterTenantScoping:
    def test_create_and_list_own_endpoint(self, shared_engine):
        client = _build_client(shared_engine, "tenant_a")

        create_resp = client.post(
            "/api/v1/webhook-endpoints",
            json={"url": "https://a.example.com/hook", "events": ["job.completed"]},
        )
        assert create_resp.status_code == 201
        body = create_resp.json()
        assert "secret" in body and body["secret"]

        list_resp = client.get("/api/v1/webhook-endpoints")
        assert list_resp.status_code == 200
        listed = list_resp.json()
        assert len(listed) == 1
        assert listed[0]["id"] == body["id"]
        # Secret must never appear in the list response.
        assert "secret" not in listed[0]

    def test_other_tenant_cannot_see_endpoint(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner")
        create_resp = owner.post(
            "/api/v1/webhook-endpoints",
            json={"url": "https://owner.example.com/hook", "events": ["job.completed"]},
        )
        endpoint_id = create_resp.json()["id"]

        other = _build_client(shared_engine, "tenant_other")
        list_resp = other.get("/api/v1/webhook-endpoints")
        assert list_resp.status_code == 200
        assert list_resp.json() == []

        deliveries_resp = other.get(f"/api/v1/webhook-endpoints/{endpoint_id}/deliveries")
        assert deliveries_resp.status_code == 404

    def test_other_tenant_cannot_delete_endpoint(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner2")
        create_resp = owner.post(
            "/api/v1/webhook-endpoints",
            json={"url": "https://owner2.example.com/hook", "events": ["job.failed"]},
        )
        endpoint_id = create_resp.json()["id"]

        other = _build_client(shared_engine, "tenant_other2")
        delete_resp = other.delete(f"/api/v1/webhook-endpoints/{endpoint_id}")
        assert delete_resp.status_code == 404

        # Owner can still see it — the other tenant's delete attempt was a no-op.
        still_there = owner.get("/api/v1/webhook-endpoints")
        assert len(still_there.json()) == 1

    def test_owner_can_delete_own_endpoint(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner3")
        create_resp = owner.post(
            "/api/v1/webhook-endpoints",
            json={"url": "https://owner3.example.com/hook", "events": ["export.created"]},
        )
        endpoint_id = create_resp.json()["id"]

        delete_resp = owner.delete(f"/api/v1/webhook-endpoints/{endpoint_id}")
        assert delete_resp.status_code == 204

        list_resp = owner.get("/api/v1/webhook-endpoints")
        assert list_resp.json() == []
