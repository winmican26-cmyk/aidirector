"""
Batch 112: API Facade Spec Tests

Tests facade spec building, routes included, status code map, request type map,
response envelope schema, handler notes, partial config handling,
deterministic ordering, artifact writing, and disabled mode.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.api_facade_spec import build_api_facade_spec


class TestBatch112APIFacadeSpec:
    """Test API facade spec."""

    def test_facade_spec_builds(self):
        """Confirm facade spec builds correctly."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        spec = result["spec"]
        assert spec is not None
        assert "api_version" in spec
        assert "routes" in spec

    def test_routes_included(self):
        """Confirm routes are included in spec."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        assert len(result["spec"]["routes"]) > 0

    def test_status_code_map_included(self):
        """Confirm status code map is included."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        assert "200" in result["spec"]["status_code_map"]
        assert "400" in result["spec"]["status_code_map"]
        assert "403" in result["spec"]["status_code_map"]
        assert "404" in result["spec"]["status_code_map"]

    def test_request_type_map_included(self):
        """Confirm request type map is included."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        req_types = result["spec"]["request_type_map"]
        # Should have write routes mapped.
        assert any("review_action_submit" in v for v in req_types.values())

    def test_response_envelope_schema_included(self):
        """Confirm response envelope schema is included."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        schema = result["spec"]["response_envelope_schema"]
        assert "always_includes" in schema
        assert "conditional" in schema

    def test_handler_notes_included_when_enabled(self):
        """Confirm handler notes are present when enabled."""
        cfg = PipelineConfig(api_facade_spec_enabled=True, api_facade_include_handler_notes_in_spec=True)
        result = build_api_facade_spec(config=cfg)
        assert len(result["spec"]["handler_notes"]) > 0

    def test_no_sources_still_builds(self):
        """Confirm spec builds without external sources because it's config-backed."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)
        assert result["spec"] is not None
        assert len(result["spec"]["routes"]) > 0

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same spec."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        r1 = build_api_facade_spec(config=cfg)
        r2 = build_api_facade_spec(config=cfg)
        assert r1["spec"]["api_version"] == r2["spec"]["api_version"]
        assert len(r1["spec"]["routes"]) == len(r2["spec"]["routes"])
        assert r1["spec"]["status_code_map"] == r2["spec"]["status_code_map"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm api_facade_spec_summary.json written."""
        cfg = PipelineConfig(api_facade_spec_enabled=True)
        result = build_api_facade_spec(config=cfg)

        summary = {"spec": result.get("spec"), "summary_stats": result.get("summary_stats", {}), "blockers": result.get("blockers", [])}

        from football_pipeline.io import write_api_facade_spec_summary
        write_api_facade_spec_summary(tmp_path / "api_facade_spec_summary.json", summary)

        data = json.loads((tmp_path / "api_facade_spec_summary.json").read_text(encoding="utf-8"))
        assert "spec" in data
        assert data["spec"]["api_version"] == "v1"

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(api_facade_spec_enabled=False)
        result = build_api_facade_spec(config=cfg)
        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "api_facade_spec_disabled"
        assert result["spec"] is None
