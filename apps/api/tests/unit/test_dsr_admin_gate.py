"""Regression test for the DSR execute-pending admin-gating fix.

`POST /api/v1/dsr/execute-pending` hard-deletes tenant data for *every*
tenant whose deletion grace period has lapsed — not just the caller's own
tenant. It previously only required `TenantRow` (any authenticated tenant),
so any signed-in customer could call it with `dry_run=false` and delete
every other tenant's data. It must require an admin-role claim.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.auth import AuthClaims
from api.deps import require_claims
from api.db import get_db


def _client_as(role: str | None) -> TestClient:
    from api.main import create_app

    app = create_app()
    app.dependency_overrides[require_claims] = lambda: AuthClaims(
        user_id="user_1", tenant_id="tenant_1", email="a@b.com", role=role
    )
    # Avoid requiring a configured DATABASE_URL in unit tests; the service
    # itself is patched in the admin-permitted case.
    app.dependency_overrides[get_db] = lambda: MagicMock()
    return TestClient(app, raise_server_exceptions=False)


class TestExecutePendingDeletionsAdminGate:
    def test_non_admin_tenant_is_rejected(self):
        client = _client_as(role=None)
        resp = client.post("/api/v1/dsr/execute-pending", params={"dry_run": "true"})
        assert resp.status_code == 403

    def test_non_admin_role_is_rejected(self):
        client = _client_as(role="member")
        resp = client.post("/api/v1/dsr/execute-pending", params={"dry_run": "true"})
        assert resp.status_code == 403

    def test_admin_role_is_permitted(self):
        client = _client_as(role="admin")
        with patch("api.services.dsr.execute_pending_deletions", return_value=[]):
            resp = client.post("/api/v1/dsr/execute-pending", params={"dry_run": "true"})
        assert resp.status_code == 200
        assert resp.json() == {"deleted": [], "total": 0}
