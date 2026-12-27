"""
Batch 112: API Facade Handlers Tests

Tests handler outputs for read routes, write validation, preview-only success,
404 for missing route, 403 for disabled feature, safe empty reads,
deterministic output ordering, and artifact writing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.api_facade_handlers import (
    handle_get_health,
    handle_get_routes,
    handle_get_dashboard,
    handle_post_review_actions,
    handle_post_receipt_executions,
    handle_delete_saved_filters,
)
from football_pipeline.api_facade_responses import (
    build_api_success_response,
    build_api_validation_error_response,
    build_api_not_found_response,
    build_api_blocked_response,
    build_api_preview_success_response,
)
from football_pipeline.api_facade_routes import build_api_route_registry


class TestBatch112APIFacadeHandlers:
    """Test API facade handlers."""

    def test_dashboard_handler_returns_success(self):
        """Confirm dashboard handler returns 200 success."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        resp = handle_get_dashboard(artifact_summary={"summary_stats": {"total_reels": 10}}, config=cfg)
        assert resp["http_status"] == 200
        assert resp["ok"] is True
        assert resp["response_type"] == "success"
        assert resp["data"] is not None

    def test_health_handler_returns_success(self):
        """Confirm health handler returns 200 success."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        registry = build_api_route_registry(config=cfg)
        resp = handle_get_health(route_registry=registry, config=cfg)
        assert resp["http_status"] == 200
        assert resp["ok"] is True
        assert resp["data"]["service"] == "football_pipeline_api_facade"
        assert resp["data"]["status"] == "ok"

    def test_routes_handler_returns_registry(self):
        """Confirm routes handler returns route registry."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        registry = build_api_route_registry(config=cfg)
        resp = handle_get_routes(route_registry=registry, config=cfg)
        assert resp["http_status"] == 200
        assert "routes" in resp["data"]

    def test_invalid_review_action_payload_returns_400(self):
        """Confirm invalid review action payload returns 400 validation error."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        resp = handle_post_review_actions(
            payload={"candidate_key": "", "action": "invalid_action"}, config=cfg,
        )
        assert resp["http_status"] == 400
        assert resp["response_type"] == "validation_error"
        assert len(resp["errors"]) > 0

    def test_valid_review_action_returns_success_or_preview(self):
        """Confirm valid review action returns success or preview-only success."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True, api_facade_allow_preview_only_write_handlers=True)
        resp = handle_post_review_actions(
            payload={"candidate_key": "a", "action": "approve", "reviewer_id": "r1"}, config=cfg,
        )
        assert resp["http_status"] == 200
        assert resp["ok"] is True
        assert resp["data"]["status"] == "accepted_preview_only"

    def test_missing_route_returns_404(self):
        """Confirm missing route returns 404."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        resp = build_api_not_found_response(message="Route not found", method="GET", path="/api/v1/unknown", config=cfg)
        assert resp["http_status"] == 404
        assert resp["ok"] is False
        assert resp["response_type"] == "not_found"

    def test_blocked_route_returns_403(self):
        """Confirm blocked/disabled feature returns 403."""
        cfg = PipelineConfig(api_facade_handlers_enabled=False)
        resp = build_api_blocked_response(message="API facade handlers disabled", method="POST", path="/api/v1/test", config=cfg)
        assert resp["http_status"] == 403
        assert resp["ok"] is False
        assert resp["response_type"] == "blocked"

    def test_safe_empty_read_behavior_works(self):
        """Confirm safe empty read returns 200 with empty data when artifact missing."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True, api_facade_return_safe_empty_reads_when_missing=True)
        resp = handle_get_dashboard(artifact_summary=None, config=cfg)
        assert resp["http_status"] == 200
        assert resp["data"] == {}

    def test_deterministic_output_ordering(self):
        """Confirm handler outputs are deterministic."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True, api_facade_allow_preview_only_write_handlers=True)
        r1 = handle_post_review_actions(
            payload={"candidate_key": "a", "action": "approve", "reviewer_id": "r1"}, config=cfg,
        )
        r2 = handle_post_review_actions(
            payload={"candidate_key": "a", "action": "approve", "reviewer_id": "r1"}, config=cfg,
        )
        # response_type, http_status, message should match.
        assert r1["response_type"] == r2["response_type"]
        assert r1["http_status"] == r2["http_status"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm api_facade_handlers_summary.json written."""
        cfg = PipelineConfig(api_facade_handlers_enabled=True)
        registry = build_api_route_registry(config=cfg)
        samples = {
            "GET /api/v1/health": handle_get_health(route_registry=registry, config=cfg),
            "POST /api/v1/review-actions valid": handle_post_review_actions(
                payload={"candidate_key": "a", "action": "approve", "reviewer_id": "r1"}, config=cfg,
            ),
        }
        summary = {"sample_outputs": samples, "summary_stats": {"total_handlers_sampled": len(samples)}, "blockers": []}

        from football_pipeline.io import write_api_facade_handlers_summary
        write_api_facade_handlers_summary(tmp_path / "api_facade_handlers_summary.json", summary)

        data = json.loads((tmp_path / "api_facade_handlers_summary.json").read_text(encoding="utf-8"))
        assert "sample_outputs" in data
        assert "GET /api/v1/health" in data["sample_outputs"]
