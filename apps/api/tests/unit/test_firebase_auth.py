"""Unit tests for Firebase authentication and tenant/user provisioning."""
from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import api.auth as auth_mod
from api.auth import AuthClaims, _get_jwks_client, verify_firebase_token
from api.models import Tenant, User
from api.models.base import Base
from api.services.tenancy import get_or_create_tenant

PROJECT_ID = "aidirector-5ea19"
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"


@pytest.fixture(scope="module")
def rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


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


def _sign_token(private_key, payload: dict) -> str:
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-kid"})


def _mock_settings(project_id: str = PROJECT_ID):
    settings = MagicMock()
    settings.firebase_project_id = project_id
    return settings


class TestVerifyFirebaseToken:
    def test_valid_token_with_top_level_role(self, rsa_keypair):
        private_key, public_key = rsa_keypair
        now = int(time.time())
        token = _sign_token(
            private_key,
            {
                "sub": "uid_abc123",
                "iss": ISSUER,
                "aud": PROJECT_ID,
                "iat": now,
                "exp": now + 3600,
                "email": "creator@example.com",
                "role": "admin",
            },
        )

        mock_jwks = MagicMock()
        mock_jwks.get_signing_key_from_jwt.return_value = MagicMock(key=public_key)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings()),
            patch("api.auth._get_jwks_client", return_value=mock_jwks),
        ):
            claims = verify_firebase_token(token)

        assert claims == AuthClaims(
            user_id="uid_abc123",
            tenant_id="user_uid_abc123",
            email="creator@example.com",
            role="admin",
        )

    def test_valid_token_with_nested_claims_role(self, rsa_keypair):
        private_key, public_key = rsa_keypair
        now = int(time.time())
        token = _sign_token(
            private_key,
            {
                "sub": "uid_nested",
                "iss": ISSUER,
                "aud": PROJECT_ID,
                "iat": now,
                "exp": now + 3600,
                "email": "member@example.com",
                "claims": {"role": "editor"},
            },
        )

        mock_jwks = MagicMock()
        mock_jwks.get_signing_key_from_jwt.return_value = MagicMock(key=public_key)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings()),
            patch("api.auth._get_jwks_client", return_value=mock_jwks),
        ):
            claims = verify_firebase_token(token)

        assert claims.user_id == "uid_nested"
        assert claims.tenant_id == "user_uid_nested"
        assert claims.email == "member@example.com"
        assert claims.role == "editor"

    def test_expired_token_raises_401(self, rsa_keypair):
        private_key, public_key = rsa_keypair
        now = int(time.time())
        token = _sign_token(
            private_key,
            {
                "sub": "uid_expired",
                "iss": ISSUER,
                "aud": PROJECT_ID,
                "iat": now - 7200,
                "exp": now - 3600,
            },
        )

        mock_jwks = MagicMock()
        mock_jwks.get_signing_key_from_jwt.return_value = MagicMock(key=public_key)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings()),
            patch("api.auth._get_jwks_client", return_value=mock_jwks),
            pytest.raises(HTTPException) as exc_info,
        ):
            verify_firebase_token(token)

        assert exc_info.value.status_code == 401

    def test_bad_audience_raises_401(self, rsa_keypair):
        private_key, public_key = rsa_keypair
        now = int(time.time())
        token = _sign_token(
            private_key,
            {
                "sub": "uid_badaud",
                "iss": ISSUER,
                "aud": "wrong-project",
                "iat": now,
                "exp": now + 3600,
            },
        )

        mock_jwks = MagicMock()
        mock_jwks.get_signing_key_from_jwt.return_value = MagicMock(key=public_key)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings()),
            patch("api.auth._get_jwks_client", return_value=mock_jwks),
            pytest.raises(HTTPException) as exc_info,
        ):
            verify_firebase_token(token)

        assert exc_info.value.status_code == 401

    def test_invalid_signature_raises_401(self, rsa_keypair):
        private_key, _ = rsa_keypair
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
        now = int(time.time())
        token = _sign_token(
            private_key,
            {
                "sub": "uid_badsig",
                "iss": ISSUER,
                "aud": PROJECT_ID,
                "iat": now,
                "exp": now + 3600,
            },
        )

        mock_jwks = MagicMock()
        mock_jwks.get_signing_key_from_jwt.return_value = MagicMock(key=other_key)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings()),
            patch("api.auth._get_jwks_client", return_value=mock_jwks),
            pytest.raises(HTTPException) as exc_info,
        ):
            verify_firebase_token(token)

        assert exc_info.value.status_code == 401


class TestGetJwksClient:
    def test_missing_firebase_project_id_raises_500(self, monkeypatch):
        monkeypatch.setattr(auth_mod, "_jwks_client", None)

        with (
            patch("api.auth.get_settings", return_value=_mock_settings(project_id="")),
            pytest.raises(HTTPException) as exc_info,
        ):
            _get_jwks_client()

        assert exc_info.value.status_code == 500


class TestGetOrCreateTenantProvisioning:
    def test_creates_tenant_and_user_and_updates_without_duplicating(self, db_session):
        first_claims = AuthClaims(
            user_id="uid_1",
            tenant_id="user_uid_1",
            email="alice@example.com",
            role="admin",
        )
        tenant_first = get_or_create_tenant(db_session, first_claims)
        db_session.commit()

        assert tenant_first.slug == "user_uid_1"
        users = db_session.execute(select(User)).scalars().all()
        assert len(users) == 1
        assert users[0].firebase_uid == "uid_1"
        assert users[0].email == "alice@example.com"
        assert users[0].role == "admin"
        assert users[0].tenant_id == tenant_first.id

        # Second call with updated email and role updates the existing row
        updated_claims = AuthClaims(
            user_id="uid_1",
            tenant_id="user_uid_1",
            email="alice+new@example.com",
            role="member",
        )
        tenant_second = get_or_create_tenant(db_session, updated_claims)
        db_session.commit()

        assert tenant_second.id == tenant_first.id
        tenants = db_session.execute(select(Tenant)).scalars().all()
        users = db_session.execute(select(User)).scalars().all()
        assert len(tenants) == 1
        assert len(users) == 1
        assert users[0].email == "alice+new@example.com"
        assert users[0].role == "member"

        # Third call with None email/role preserves existing email/role
        minimal_claims = AuthClaims(
            user_id="uid_1",
            tenant_id="user_uid_1",
            email=None,
            role=None,
        )
        get_or_create_tenant(db_session, minimal_claims)
        db_session.commit()

        users = db_session.execute(select(User)).scalars().all()
        assert len(users) == 1
        assert users[0].email == "alice+new@example.com"
        assert users[0].role == "member"

    def test_fallback_email_and_role_when_missing(self, db_session):
        claims = AuthClaims(
            user_id="uid_anon",
            tenant_id="user_uid_anon",
            email=None,
            role=None,
        )
        tenant = get_or_create_tenant(db_session, claims)
        db_session.commit()

        user = db_session.execute(
            select(User).where(User.firebase_uid == "uid_anon")
        ).scalar_one()
        assert user.tenant_id == tenant.id
        assert user.email == "uid_anon@firebase.local"
        assert user.role == "member"

    def test_guards_against_duplicate_tenant_email(self, db_session):
        claims_a = AuthClaims(
            user_id="uid_a",
            tenant_id="shared_tenant",
            email="shared@example.com",
            role="admin",
        )
        get_or_create_tenant(db_session, claims_a)
        db_session.commit()

        claims_b = AuthClaims(
            user_id="uid_b",
            tenant_id="shared_tenant",
            email="shared@example.com",
            role="member",
        )
        get_or_create_tenant(db_session, claims_b)
        db_session.commit()

        users = db_session.execute(select(User)).scalars().all()
        assert len(users) == 1
        assert users[0].firebase_uid == "uid_a"
