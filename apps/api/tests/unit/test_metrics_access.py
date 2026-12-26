"""Regression test: /metrics must not be wide open in production.

`Instrumentator().expose(app)` had no auth at all — anyone could scrape
internal latencies, error rates, and endpoint names off the public internet.
In dev/staging it stays open (convenient for local inspection); in
production it now requires a METRICS_TOKEN shared secret, since Prometheus
scrapers can't carry a Firebase ID token the way `require_admin` would expect.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


def _client() -> TestClient:
    from api.main import create_app

    return TestClient(create_app(), raise_server_exceptions=False)


class TestMetricsAccess:
    def test_open_in_development(self):
        client = _client()
        with patch("api.deps.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(env="development", metrics_token="")
            resp = client.get("/metrics")
        assert resp.status_code == 200

    def test_production_without_token_configured_is_denied(self):
        client = _client()
        with patch("api.deps.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(env="production", metrics_token="")
            resp = client.get("/metrics")
        assert resp.status_code == 503

    def test_production_without_bearer_header_is_denied(self):
        client = _client()
        with patch("api.deps.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(env="production", metrics_token="secret-token")
            resp = client.get("/metrics")
        assert resp.status_code == 401

    def test_production_with_wrong_token_is_denied(self):
        client = _client()
        with patch("api.deps.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(env="production", metrics_token="secret-token")
            resp = client.get("/metrics", headers={"Authorization": "Bearer wrong"})
        assert resp.status_code == 401

    def test_production_with_correct_token_is_permitted(self):
        client = _client()
        with patch("api.deps.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(env="production", metrics_token="secret-token")
            resp = client.get("/metrics", headers={"Authorization": "Bearer secret-token"})
        assert resp.status_code == 200
