"""Tenant resolution.

Firebase UID (personal tenant identity) is the durable external
identity. We store it in `Tenant.slug` for now — when org_id semantics need to
diverge from a user-facing slug, add a dedicated column and migrate.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.auth import AuthClaims
from api.models import Tenant, User


def get_or_create_tenant(db: Session, claims: AuthClaims) -> Tenant:
    """Look up by Firebase UID (stored in `tenants.slug`); create if missing and upsert User."""
    tenant = get_or_create_tenant_by_ids(db, org_id=claims.tenant_id, org_name=claims.tenant_id)

    user = db.execute(
        select(User).where(User.firebase_uid == claims.user_id)
    ).scalar_one_or_none()

    if user is None:
        email = claims.email or f"{claims.user_id}@firebase.local"
        role = claims.role or "member"
        existing_by_email = db.execute(
            select(User).where(User.tenant_id == tenant.id, User.email == email)
        ).scalar_one_or_none()
        if existing_by_email is None:
            user = User(
                tenant_id=tenant.id,
                firebase_uid=claims.user_id,
                email=email,
                role=role,
            )
            db.add(user)
            db.flush()
    else:
        if claims.email and user.email != claims.email:
            user.email = claims.email
        if claims.role and user.role != claims.role:
            user.role = claims.role
        db.flush()

    return tenant


def get_or_create_tenant_by_ids(db: Session, org_id: str, org_name: str = "") -> Tenant:
    """Upsert tenant by external org_id — used by webhook handlers."""
    tenant = db.execute(select(Tenant).where(Tenant.slug == org_id)).scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(slug=org_id, name=org_name or org_id, plan="starter")
        db.add(tenant)
        db.flush()
    elif org_name and tenant.name != org_name:
        tenant.name = org_name
    return tenant
