"""Public API key generation + verification.

Format: `aid_live_<43 url-safe chars from secrets.token_urlsafe(32)>`. The
raw key is generated exactly once (at `POST /api-keys` time), shown to the
caller in that response, and never stored — only its SHA-256 hash is
persisted (`ApiKey.key_hash`), so a leaked database can never be used to
reconstruct usable keys.

`verify_api_key` is the read path: called on every request authenticated
via `api.deps.require_tenant_via_api_key_or_jwt`, it hashes the incoming
key, looks up a non-revoked `ApiKey` row by that hash, stamps
`last_used_at`, and returns the owning `Tenant` (or `None` if the key is
unknown or has been revoked).
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import ApiKey, Tenant

_KEY_PREFIX = "aid_live_"
# Display prefix length: the literal env prefix + first 8 chars of the
# random part, e.g. "aid_live_a1b2c3d4".
_DISPLAY_PREFIX_LEN = len(_KEY_PREFIX) + 8


def generate_api_key() -> tuple[str, str, str]:
    """Returns `(full_key, display_prefix, key_hash)`.

    `full_key` is shown to the caller exactly once. `display_prefix` and
    `key_hash` are what gets persisted on the `ApiKey` row.
    """
    full_key = f"{_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    prefix = full_key[:_DISPLAY_PREFIX_LEN]
    key_hash = hashlib.sha256(full_key.encode("utf-8")).hexdigest()
    return full_key, prefix, key_hash


def verify_api_key(db: Session, raw_key: str) -> Tenant | None:
    """Resolve `raw_key` to its owning tenant, or `None` if unknown/revoked.

    Also stamps `last_used_at` on the matched key. This is best-effort
    bookkeeping — if the update fails for any reason, verification still
    succeeds (auth must never break because a usage-timestamp write did).
    """
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    row = db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.revoked_at.is_(None))
    ).scalar_one_or_none()
    if row is None:
        return None

    try:
        row.last_used_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()

    return db.execute(select(Tenant).where(Tenant.id == row.tenant_id)).scalar_one_or_none()
