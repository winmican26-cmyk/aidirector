"""
Batch 110: UI Binding Contract Tests

Tests contract building from screen models, contract version, screen_models keys,
enum maps, field guarantees, partial input handling, no sources blocker, artifact writing,
deterministic ordering, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.ui_binding_contract import build_ui_binding_contract


def _make_screen_models() -> dict[str, Any]:
    return {
        "dashboard": {"hero_metrics": [], "alert_cards": [], "attention_cards": [], "boosted_cards": [], "capacity_cards": [], "activity_cards": [], "summary_text": "Test."},
        "review_queue": {"queue_cards": [], "queue_stats": {}},
        "reviewer_inbox": {"my_claims": [], "unclaimed": [], "expired_claims": [], "assigned_to_others": [], "filter_chips": []},
        "reel_detail_index": {"entries": {}},
        "execution_console": {"executable_cards": [], "manual_cards": [], "blocked_cards": [], "checklist": [], "ready_count": 0, "confirmation_status": None, "receipt_status": None},
        "session_plans": {"plan_cards": [], "preset_cards": []},
        "audit_timeline": {"event_cards": [], "filter_chips": [], "reviewer_counts": {}, "candidate_counts": {}, "headline_stats": {}},
    }


class TestBatch110UIBindingContract:
    """Test UI binding contract."""

    def test_contract_builds_from_screen_models(self):
        """Confirm contract builds from screen models."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        view_models = _make_screen_models()

        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            review_queue_view_model=view_models["review_queue"],
            reviewer_inbox_view_model=view_models["reviewer_inbox"],
            reel_detail_view_model=view_models["reel_detail_index"],
            execution_console_view_model=view_models["execution_console"],
            session_plan_view_model=view_models["session_plans"],
            audit_timeline_view_model=view_models["audit_timeline"],
            config=cfg,
        )

        contract = result["contract"]
        assert contract is not None
        assert "screen_models" in contract

    def test_contract_version_present(self):
        """Confirm contract_version is present."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        view_models = _make_screen_models()
        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            config=cfg,
        )

        contract = result["contract"]
        assert contract["contract_version"] == "1.0"

    def test_screen_models_keys_present(self):
        """Confirm expected screen_models keys are present."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        view_models = _make_screen_models()
        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            review_queue_view_model=view_models["review_queue"],
            config=cfg,
        )

        contract = result["contract"]
        assert "dashboard" in contract["screen_models"]
        assert "review_queue" in contract["screen_models"]

    def test_enum_maps_present(self):
        """Confirm enum maps are present in schema_notes."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True, include_schema_notes_in_ui_contract=True)
        view_models = _make_screen_models()
        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            config=cfg,
        )

        contract = result["contract"]
        assert "enum_maps" in contract["schema_notes"]
        assert "priority" in contract["schema_notes"]["enum_maps"]
        assert "review_status" in contract["schema_notes"]["enum_maps"]

    def test_field_guarantees_present(self):
        """Confirm field guarantees are present."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True, include_field_guarantees_in_ui_contract=True)
        view_models = _make_screen_models()
        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            config=cfg,
        )

        contract = result["contract"]
        assert "field_guarantees" in contract["schema_notes"]
        assert "dashboard.hero_metrics" in contract["schema_notes"]["field_guarantees"]

    def test_partial_input_handling_explicit(self):
        """Confirm partial inputs are handled safely."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        # Only dashboard model provided.
        result = build_ui_binding_contract(
            dashboard_view_model={"hero_metrics": [], "alert_cards": [], "attention_cards": [], "boosted_cards": [], "capacity_cards": [], "activity_cards": [], "summary_text": "Test."},
            config=cfg,
        )

        contract = result["contract"]
        assert "dashboard" in contract["screen_models"]
        assert "review_queue" not in contract["screen_models"]

    def test_no_sources_returns_blocker(self):
        """Confirm no screen models returns blocker."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        result = build_ui_binding_contract(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "no_screen_models_available"

    def test_artifact_written(self, tmp_path: Path):
        """Confirm ui_binding_contract_summary.json written."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        view_models = _make_screen_models()
        result = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            config=cfg,
        )

        summary = {"contract": result.get("contract"), "summary_stats": result.get("summary_stats", {}), "blockers": result.get("blockers", [])}

        from football_pipeline.io import write_ui_binding_contract_summary
        write_ui_binding_contract_summary(tmp_path / "ui_binding_contract_summary.json", summary)

        data = json.loads((tmp_path / "ui_binding_contract_summary.json").read_text(encoding="utf-8"))
        assert "contract" in data
        assert data["contract"]["contract_version"] == "1.0"

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same contract."""
        cfg = PipelineConfig(ui_binding_contract_enabled=True)
        view_models = _make_screen_models()

        r1 = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            review_queue_view_model=view_models["review_queue"],
            config=cfg,
        )
        r2 = build_ui_binding_contract(
            dashboard_view_model=view_models["dashboard"],
            review_queue_view_model=view_models["review_queue"],
            config=cfg,
        )

        # Compare screen_models keys and schema_notes.
        assert r1["contract"]["screen_models"].keys() == r2["contract"]["screen_models"].keys()
        assert r1["contract"]["schema_notes"] == r2["contract"]["schema_notes"]

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(ui_binding_contract_enabled=False)
        result = build_ui_binding_contract(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "ui_binding_contract_disabled"
        assert result["contract"] is None
