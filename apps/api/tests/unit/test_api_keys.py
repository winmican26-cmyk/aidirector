"""Unit tests for the public API key system.

Covers:
  - `generate_api_key` produces a raw key whose SHA-256 hash matches the
    returned `key_hash`, with a display `key_prefix` derived from it.
  - `verify_api_key` resolves the owning tenant for a valid key, stamps
    `last_used_at`, and rejects an unknown or revoked key.
  - The `/api-keys` router only lets a tenant see/revoke its own keys, and
    never returns the raw key or hash from list — mirrors the
    dependency-override pattern in test_webhook_delivery.py /
    test_dsr_admin_gate.py, with an in-memory SQLite session so the CRUD
    flow can run without a live Postgres.
  - `require_tenant_via_api_key_or_jwt` (the auth dependency public routes
    opt into) accepts a valid API key end-to-end against a real router
    (`GET /api/v1/jobs`), and rejects a revoked one — without touching the
    existing Firebase-JWT-only routes.
"""
from __future__ import annotations

import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.models import ApiKey, Tenant
from api.models.base import Base
from api.services.api_keys import generate_api_key, verify_api_key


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


def _make_api_key(
    db: Session,
    tenant: Tenant,
    *,
    name: str = "CI pipeline",
    revoked: bool = False,
) -> tuple[ApiKey, str]:
    """Creates a real ApiKey row (via generate_api_key) and returns
    (row, raw_key) so tests can verify against the actual raw key."""
    full_key, prefix, key_hash = generate_api_key()
    row = ApiKey(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=name,
        key_prefix=prefix,
        key_hash=key_hash,
        created_by="user_1",
    )
    if revoked:
        from datetime import datetime, timezone

        row.revoked_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    return row, full_key


# --- generate_api_key ---------------------------------------------------------

class TestGenerateApiKey:
    def test_key_format(self):
        full_key, prefix, key_hash = generate_api_key()
        assert full_key.startswith("aid_live_")
        assert prefix == full_key[: len("aid_live_") + 8]
        assert len(key_hash) == 64  # sha256 hex digest

    def test_hash_is_verifiable(self):
        full_key, _prefix, key_hash = generate_api_key()
        expected = hashlib.sha256(full_key.encode("utf-8")).hexdigest()
        assert key_hash == expected

    def test_keys_are_unique(self):
        k1, _, h1 = generate_api_key()
        k2, _, h2 = generate_api_key()
        assert k1 != k2
        assert h1 != h2


# --- verify_api_key ------------------------------------------------------------

class TestVerifyApiKey:
    def test_resolves_correct_tenant(self, db_session: Session):
        tenant = _make_tenant(db_session)
        row, raw_key = _make_api_key(db_session, tenant)
        db_session.commit()

        resolved = verify_api_key(db_session, raw_key)

        assert resolved is not None
        assert resolved.id == tenant.id

    def test_stamps_last_used_at(self, db_session: Session):
        tenant = _make_tenant(db_session)
        row, raw_key = _make_api_key(db_session, tenant)
        db_session.commit()
        assert row.last_used_at is None

        verify_api_key(db_session, raw_key)

        db_session.refresh(row)
        assert row.last_used_at is not None

    def test_unknown_key_returns_none(self, db_session: Session):
        assert verify_api_key(db_session, "aid_live_not-a-real-key") is None

    def test_revoked_key_returns_none(self, db_session: Session):
        tenant = _make_tenant(db_session)
        _row, raw_key = _make_api_key(db_session, tenant, revoked=True)
        db_session.commit()

        assert verify_api_key(db_session, raw_key) is None

    def test_wrong_tenant_never_resolved_by_others_key(self, db_session: Session):
        tenant_a = _make_tenant(db_session)
        tenant_b = _make_tenant(db_session)
        _row, raw_key = _make_api_key(db_session, tenant_a)
        db_session.commit()

        resolved = verify_api_key(db_session, raw_key)
        assert resolved is not None
        assert resolved.id == tenant_a.id
        assert resolved.id != tenant_b.id


# --- router: tenant scoping ------------------------------------------------------

def _build_client(engine, tenant_id: str):
    from api.auth import AuthClaims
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
    app.dependency_overrides[require_claims] = lambda: AuthClaims(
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


class TestApiKeysRouterTenantScoping:
    def test_create_returns_raw_key_once(self, shared_engine):
        client = _build_client(shared_engine, "tenant_a")

        resp = client.post("/api/v1/api-keys", json={"name": "CI pipeline"})
        assert resp.status_code == 201
        body = resp.json()
        assert body["key"].startswith("aid_live_")
        assert body["key_prefix"] == body["key"][: len("aid_live_") + 8]
        assert body["name"] == "CI pipeline"
        assert body["revoked_at"] is None

    def test_create_and_list_own_key_never_leaks_secret(self, shared_engine):
        client = _build_client(shared_engine, "tenant_b")

        create_resp = client.post("/api/v1/api-keys", json={"name": "My key"})
        assert create_resp.status_code == 201
        created = create_resp.json()

        list_resp = client.get("/api/v1/api-keys")
        assert list_resp.status_code == 200
        listed = list_resp.json()
        assert len(listed) == 1
        assert listed[0]["id"] == created["id"]
        assert "key" not in listed[0]
        assert "key_hash" not in listed[0]

    def test_other_tenant_cannot_see_key(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner")
        owner.post("/api/v1/api-keys", json={"name": "owner's key"})

        other = _build_client(shared_engine, "tenant_other")
        list_resp = other.get("/api/v1/api-keys")
        assert list_resp.status_code == 200
        assert list_resp.json() == []

    def test_other_tenant_cannot_revoke_key(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner2")
        create_resp = owner.post("/api/v1/api-keys", json={"name": "owner2's key"})
        key_id = create_resp.json()["id"]

        other = _build_client(shared_engine, "tenant_other2")
        revoke_resp = other.delete(f"/api/v1/api-keys/{key_id}")
        assert revoke_resp.status_code == 404

        # Owner's key is unaffected — still not revoked.
        still_there = owner.get("/api/v1/api-keys")
        assert still_there.json()[0]["revoked_at"] is None

    def test_owner_can_revoke_own_key(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_owner3")
        create_resp = owner.post("/api/v1/api-keys", json={"name": "to revoke"})
        key_id = create_resp.json()["id"]

        revoke_resp = owner.delete(f"/api/v1/api-keys/{key_id}")
        assert revoke_resp.status_code == 204

        listed = owner.get("/api/v1/api-keys").json()
        assert listed[0]["revoked_at"] is not None


# --- API-key-or-JWT auth on a public route (GET /api/v1/jobs) ------------------

class TestJobsRouteAcceptsApiKey:
    def test_valid_api_key_authenticates_and_scopes_to_tenant(self, shared_engine):
        # Mint a real key through the JWT-authenticated /api-keys router.
        owner = _build_client(shared_engine, "tenant_x")
        raw_key = owner.post("/api/v1/api-keys", json={"name": "external tool"}).json()["key"]

        # A fresh client with NO Firebase auth override — only the API key header —
        # must still resolve to the same tenant via require_tenant_via_api_key_or_jwt.
        from api.db import get_db
        from api.main import create_app

        SessionLocal = sessionmaker(bind=shared_engine, autoflush=False, expire_on_commit=False)

        def _override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app = create_app()
        app.dependency_overrides[get_db] = _override_get_db
        api_key_client = TestClient(app, raise_server_exceptions=False)

        resp = api_key_client.get(
            "/api/v1/jobs", headers={"Authorization": f"Bearer {raw_key}"}
        )
        assert resp.status_code == 200
        assert resp.json() == []  # tenant_x has no jobs, but auth succeeded

    def test_revoked_api_key_is_rejected(self, shared_engine):
        owner = _build_client(shared_engine, "tenant_y")
        create_resp = owner.post("/api/v1/api-keys", json={"name": "to revoke"})
        raw_key = create_resp.json()["key"]
        key_id = create_resp.json()["id"]
        owner.delete(f"/api/v1/api-keys/{key_id}")

        from api.db import get_db
        from api.main import create_app

        SessionLocal = sessionmaker(bind=shared_engine, autoflush=False, expire_on_commit=False)

        def _override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app = create_app()
        app.dependency_overrides[get_db] = _override_get_db
        api_key_client = TestClient(app, raise_server_exceptions=False)

        resp = api_key_client.get(
            "/api/v1/jobs", headers={"Authorization": f"Bearer {raw_key}"}
        )
        assert resp.status_code == 401

    def test_missing_auth_is_rejected(self, shared_engine):
        from api.db import get_db
        from api.main import create_app

        SessionLocal = sessionmaker(bind=shared_engine, autoflush=False, expire_on_commit=False)

        def _override_get_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app = create_app()
        app.dependency_overrides[get_db] = _override_get_db
        client = TestClient(app, raise_server_exceptions=False)

        resp = client.get("/api/v1/jobs")
        assert resp.status_code == 401
