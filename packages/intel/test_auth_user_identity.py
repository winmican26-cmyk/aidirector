from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

import server


def test_signup_login_and_billing_are_tied_to_the_signed_in_user():
    email = f"launch-proof-auth-{uuid4().hex[:8]}@example.com"
    password = "launchproof123"

    with TestClient(server.app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": email, "password": password, "display_name": "Launch Proof"},
        )
        assert signup.status_code == 200
        session = client.get("/api/auth/session")
        assert session.status_code == 200
        session_payload = session.json()
        assert session_payload["user"]["email"] == email
        assert session_payload["user"]["credits_remaining"] == 20
        assert session_payload["user"]["plan"] == "FREE"

        billing_before = client.get("/api/billing/status")
        assert billing_before.status_code == 200
        assert billing_before.json()["user_id"] == email
        assert billing_before.json()["credits_remaining"] == 20

        upgrade = client.get("/api/billing/success?mock=true&tier=CREATOR")
        assert upgrade.status_code == 200

        billing_after = client.get("/api/billing/status")
        assert billing_after.status_code == 200
        assert billing_after.json()["user_id"] == email
        assert billing_after.json()["tier"] == "CREATOR"
        assert billing_after.json()["credits_remaining"] == 140


def test_logout_clears_authenticated_session():
    email = f"launch-proof-logout-{uuid4().hex[:8]}@example.com"
    password = "launchproof123"

    with TestClient(server.app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": email, "password": password},
        )
        assert signup.status_code == 200
        assert client.get("/api/auth/session").status_code == 200

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert client.get("/api/auth/session").status_code == 401
