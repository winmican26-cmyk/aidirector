"""Unit tests for Stripe webhook signature verification.

Tests verify that:
- Valid Stripe signatures pass
- Tampered Stripe payloads return 400
- Missing STRIPE_WEBHOOK_SECRET returns 500
"""
from __future__ import annotations

import json
import time
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_app(stripe_secret: str = "whsec_stripe123"):
    """Create a test app with controlled settings."""
    from api.main import create_app
    return create_app()


# ── Stripe webhook tests ──────────────────────────────────────────────────────

class TestStripeWebhook:
    def test_missing_secret_returns_500(self):
        """When STRIPE_WEBHOOK_SECRET is unset, reject with 500."""
        from api.main import create_app
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)

        with patch("api.routers.webhooks.get_settings") as mock_settings:
            settings = MagicMock()
            settings.stripe_webhook_secret = ""
            mock_settings.return_value = settings

            resp = client.post(
                "/api/webhooks/stripe",
                content=b'{"type":"invoice.payment_succeeded"}',
                headers={"content-type": "application/json"},
            )
        assert resp.status_code == 500

    def test_bad_signature_returns_400(self):
        """Invalid Stripe-Signature header must return 400."""
        import stripe as stripe_lib
        from api.main import create_app
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)

        with patch("api.routers.webhooks.get_settings") as mock_settings, \
             patch("api.routers.webhooks.stripe") as mock_stripe:

            settings = MagicMock()
            settings.stripe_webhook_secret = "whsec_real"
            mock_settings.return_value = settings

            mock_stripe.Webhook.construct_event.side_effect = \
                stripe_lib.SignatureVerificationError("bad sig", "sig_header")

            resp = client.post(
                "/api/webhooks/stripe",
                content=b'{"type":"invoice.payment_succeeded"}',
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "t=fake,v1=fake",
                },
            )

        assert resp.status_code == 400
        assert "stripe" in resp.json()["detail"].lower()

    def test_valid_payment_succeeded_accepted(self):
        """A valid invoice.payment_succeeded event returns 200."""
        from api.main import create_app
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)

        event = {
            "type": "invoice.payment_succeeded",
            "data": {"object": {"customer": "cus_123", "amount_paid": 4900}},
        }

        with patch("api.routers.webhooks.get_settings") as mock_settings, \
             patch("api.routers.webhooks.stripe") as mock_stripe:

            settings = MagicMock()
            settings.stripe_webhook_secret = "whsec_real"
            mock_settings.return_value = settings
            mock_stripe.Webhook.construct_event.return_value = event

            resp = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "t=1,v1=valid",
                },
            )

        assert resp.status_code == 200
        assert resp.json() == {"received": "true"}

    def test_subscription_deleted_accepted(self):
        """customer.subscription.deleted is processed without error."""
        from api.main import create_app
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)

        event = {
            "type": "customer.subscription.deleted",
            "data": {"object": {"customer": "cus_456", "status": "canceled"}},
        }

        with patch("api.routers.webhooks.get_settings") as mock_settings, \
             patch("api.routers.webhooks.stripe") as mock_stripe:

            settings = MagicMock()
            settings.stripe_webhook_secret = "whsec_real"
            mock_settings.return_value = settings
            mock_stripe.Webhook.construct_event.return_value = event

            resp = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "t=1,v1=valid",
                },
            )

        assert resp.status_code == 200

    def test_replay_attack_rejected(self):
        """Stripe rejects stale timestamps — verify our handler propagates 400."""
        import stripe as stripe_lib
        from api.main import create_app
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)

        with patch("api.routers.webhooks.get_settings") as mock_settings, \
             patch("api.routers.webhooks.stripe") as mock_stripe:

            settings = MagicMock()
            settings.stripe_webhook_secret = "whsec_real"
            mock_settings.return_value = settings

            # Stripe raises this on stale timestamp
            mock_stripe.Webhook.construct_event.side_effect = \
                stripe_lib.SignatureVerificationError("Timestamp outside tolerance", "sig")

            resp = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={
                    "content-type": "application/json",
                    "stripe-signature": f"t={int(time.time()) - 400},v1=stale",
                },
            )

        assert resp.status_code == 400
