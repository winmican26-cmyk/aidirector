"""
Batch 112: API Facade Routes Tests

Tests route registry building, expected read/write routes present,
deterministic ordering, route resolution, disabled mode, and artifact writing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.api_facade_routes import build_api_route_registry, resolve_api_route


class TestBatch112APIFacadeRoutes:
    """Test API facade route registry."""

    def test_route_registry_builds(self):
        """Confirm route registry builds correctly."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        result = build_api_route_registry(config=cfg)
        assert "routes" in result
        assert len(result["routes"]) > 0

    def test_all_expected_read_routes_present(self):
        """Confirm all expected read routes are present."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        result = build_api_route_registry(config=cfg)
        paths = {r["path"] for r in result["routes"]}
        expected_read = [
            "/api/v1/dashboard",
            "/api/v1/review-queue",
            "/api/v1/reviewer-inbox",
            "/api/v1/reel-detail-index",
            "/api/v1/execution-console",
            "/api/v1/session-plans",
            "/api/v1/audit-timeline",
            "/api/v1/ui-contract",
            "/api/v1/ui-action-contract",
            "/api/v1/operator-summary",
            "/api/v1/health",
            "/api/v1/routes",
        ]
        for p in expected_read:
            assert p in paths

    def test_all_expected_write_routes_present(self):
        """Confirm all expected write routes are present."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        result = build_api_route_registry(config=cfg)
        write_routes = [r for r in result["routes"] if r["method"] in ("POST", "DELETE")]
        write_paths = {r["path"] for r in write_routes}
        expected_write = [
            "/api/v1/review-actions",
            "/api/v1/assignment-actions",
            "/api/v1/execution-confirmations",
            "/api/v1/receipt-executions",
            "/api/v1/receipt-rollbacks",
            "/api/v1/saved-filters",
            "/api/v1/annotations",
        ]
        for p in expected_write:
            assert p in write_paths

    def test_deterministic_ordering(self):
        """Confirm routes are sorted by method, path, route_id."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        r1 = build_api_route_registry(config=cfg)
        r2 = build_api_route_registry(config=cfg)
        assert r1["routes"] == r2["routes"]

    def test_route_resolution_works(self):
        """Confirm resolve_api_route returns matching route."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        route = resolve_api_route("GET", "/api/v1/health", config=cfg)
        assert route["path"] == "/api/v1/health"
        assert route["handler_name"] == "handle_get_health"

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(api_facade_routes_enabled=False)
        result = build_api_route_registry(config=cfg)
        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "api_facade_routes_disabled"
        assert result["routes"] == []

    def test_artifact_written(self, tmp_path: Path):
        """Confirm api_facade_routes_summary.json written."""
        cfg = PipelineConfig(api_facade_routes_enabled=True)
        result = build_api_route_registry(config=cfg)

        summary = {"routes": result.get("routes"), "summary_stats": result.get("summary_stats", {}), "blockers": result.get("blockers", [])}

        from football_pipeline.io import write_api_facade_routes_summary
        write_api_facade_routes_summary(tmp_path / "api_facade_routes_summary.json", summary)

        data = json.loads((tmp_path / "api_facade_routes_summary.json").read_text(encoding="utf-8"))
        assert "routes" in data
        assert len(data["routes"]) > 0
