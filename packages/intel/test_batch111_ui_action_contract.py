"""
Batch 111: UI Action Contract Tests

Tests action contract building, supported payloads, response envelopes,
enum maps, field rules, sample response validation, partial config handling,
deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.ui_action_contract import build_ui_action_contract
from football_pipeline.ui_action_responses import (
    build_ui_action_success_response,
    build_ui_action_error_response,
    build_ui_action_validation_response,
    build_ui_action_preview_response,
    SUPPORTED_RESPONSE_TYPES,
)


class TestBatch111UIActionContract:
    """Test UI action contract and responses."""

    def test_action_contract_builds(self):
        """Confirm action contract builds correctly."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        contract = result["contract"]
        assert contract is not None
        assert "supported_payloads" in contract
        assert "supported_response_envelopes" in contract

    def test_supported_payloads_present(self):
        """Confirm all supported payloads are present."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        payloads = result["contract"]["supported_payloads"]
        expected_types = [
            "review_action_submit",
            "assignment_action_submit",
            "execution_confirmation_submit",
            "receipt_execution_submit",
            "receipt_rollback_submit",
            "saved_filter_upsert",
            "saved_filter_delete",
            "annotation_update",
        ]
        for pt in expected_types:
            assert pt in payloads

    def test_supported_response_envelopes_present(self):
        """Confirm all response envelope types are present."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        envelopes = result["contract"]["supported_response_envelopes"]
        for rt in SUPPORTED_RESPONSE_TYPES:
            assert rt in envelopes

    def test_enum_maps_present(self):
        """Confirm enum maps are present."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        enum_maps = result["contract"]["enum_maps"]
        assert "review_actions" in enum_maps
        assert "assignment_actions" in enum_maps
        assert "confirmation_decisions" in enum_maps
        assert "execution_modes" in enum_maps
        assert "response_types" in enum_maps

    def test_field_rules_present(self):
        """Confirm field rules are present."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        rules = result["contract"]["field_rules"]
        assert "review_action_submit.override_reason" in rules
        assert "review_action_submit.note" in rules
        assert "execution_confirmation_submit.decisions" in rules

    def test_partial_config_handling_safe(self):
        """Confirm contract handles partial/minimal config safely."""
        cfg = PipelineConfig(ui_action_contract_enabled=True, ui_action_contract_version="2.0")
        result = build_ui_action_contract(config=cfg)

        contract = result["contract"]
        assert contract["contract_version"] == "2.0"

    def test_sample_response_envelopes_valid(self):
        """Confirm sample response envelopes have correct shape."""
        cfg = PipelineConfig(ui_action_responses_enabled=True, include_payload_echo_in_ui_action_responses=True)

        success = build_ui_action_success_response("test", "OK", payload_echo={"a": 1}, result_summary={"status": "ok"}, config=cfg)
        assert success["response_type"] == "success"
        assert success["payload_echo"] == {"a": 1}
        assert success["field_errors"] == []

        error_resp = build_ui_action_error_response("test", "Error", blockers=[{"reason": "test"}], config=cfg)
        assert error_resp["response_type"] == "error"
        assert len(error_resp["blockers"]) == 1

        validation = build_ui_action_validation_response("test", [{"field": "x", "message": "required"}], config=cfg)
        assert validation["response_type"] == "validation_error"
        assert len(validation["field_errors"]) == 1

        preview = build_ui_action_preview_response("test", "Preview", result_summary={"count": 2}, config=cfg)
        assert preview["response_type"] == "preview"
        assert preview["result_summary"] == {"count": 2}

    def test_no_sources_still_builds(self):
        """Confirm contract builds even with no external sources (config-only)."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        # Contract only depends on config, not external sources.
        assert result["contract"] is not None
        assert len(result["contract"]["supported_payloads"]) == 8

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same contract."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        r1 = build_ui_action_contract(config=cfg)
        r2 = build_ui_action_contract(config=cfg)

        # Compare keys and structure (generated_at will differ).
        assert r1["contract"]["supported_payloads"].keys() == r2["contract"]["supported_payloads"].keys()
        assert r1["contract"]["enum_maps"] == r2["contract"]["enum_maps"]
        assert r1["contract"]["field_rules"] == r2["contract"]["field_rules"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm ui_action_contract_summary.json written."""
        cfg = PipelineConfig(ui_action_contract_enabled=True)
        result = build_ui_action_contract(config=cfg)

        summary = {"contract": result.get("contract"), "summary_stats": result.get("summary_stats", {}), "blockers": result.get("blockers", [])}

        from football_pipeline.io import write_ui_action_contract_summary
        write_ui_action_contract_summary(tmp_path / "ui_action_contract_summary.json", summary)

        data = json.loads((tmp_path / "ui_action_contract_summary.json").read_text(encoding="utf-8"))
        assert "contract" in data
        assert data["contract"]["contract_version"] == "1.0"

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(ui_action_contract_enabled=False)
        result = build_ui_action_contract(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "ui_action_contract_disabled"
        assert result["contract"] is None
