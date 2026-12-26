"""Firebase Authentication ID token verification."""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import HTTPException, status
from jwt import PyJWKClient

from api.config import get_settings


@dataclass
class AuthClaims:
    user_id: str
    tenant_id: str  # Firebase UID tenant identity
    email: str | None
    role: str | None = None


_jwks_client: PyJWKClient | None = None


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        settings = get_settings()
        if not settings.firebase_project_id:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Firebase auth is not configured")
        _jwks_client = PyJWKClient("https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com")
    return _jwks_client


def verify_firebase_token(token: str) -> AuthClaims:
    try:
        signing_key = _get_jwks_client().get_signing_key_from_jwt(token).key
        payload = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            issuer=f"https://securetoken.google.com/{get_settings().firebase_project_id}",
            audience=get_settings().firebase_project_id,
            options={"require": ["exp", "sub", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {exc}") from exc

    user_id = payload["sub"]
    tenant_id = f"user_{user_id}"
    metadata = payload.get("claims") or {}
    role = payload.get("role") or metadata.get("role")
    return AuthClaims(user_id=user_id, tenant_id=tenant_id, email=payload.get("email"), role=role)
