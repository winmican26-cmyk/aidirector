"""
Batch 107: Review Outcome Tracking Tests

Tests material_export_change, review_state_change_only, assignment_only_change,
rollback_restoration, no_effect, export added/removed counts, artifact writing,
and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_outcome_tracking import build_review_outcome_tracking_summary


def _make_actions(keys: list[str], status_map: dict[str, str] | None = None, effective_map: dict[str, bool] | None = None, assigned_map: dict[str, str | None] = None, assignment_status_map: dict[str, str] = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": (status_map or {}).get(key, "unreviewed"),
            "effective_selected_for_export": (effective_map or {}).get(key, False),
            "original_selected_for_export": False,
            "pinned": False,
            "assigned_reviewer_id": (assigned_map or {}).get(key),
            "assignment_status": (assignment_status_map or {}).get(key, "unassigned"),
            "override_selected_for_export": False,
            "reviewer_note": None,
            "last_reviewer_id": None,
            "last_review_action_at": None,
            "annotation_tags": [],
            "annotation_flags": {},
        })
    return {"all_review_actions": records}


def _make_export(keys: list[str]) -> dict[str, Any]:
    return {"selected_reels": [{"representative_candidate_key": k} for k in keys], "excluded_reels": [], "total_selected": len(keys), "total_excluded": 0}


def _make_execution_result(receipt_id: str, updated_actions: dict[str, Any]) -> dict[str, Any]:
    return {
        "receipt_execution_result": {
            "source_execution_receipt_id": receipt_id,
            "updated_review_actions_summary": updated_actions,
            "actions_executed": [],
            "actions_blocked": [],
            "effective_export_changed": False,
            "rebuild_triggered": False,
        },
        "blockers": [],
        "summary_stats": {},
    }


def _make_rollback_result(receipt_id: str, execution_id: str, updated_actions: dict[str, Any]) -> dict[str, Any]:
    return {
        "rollback_execution_result": {
            "source_execution_receipt_id": receipt_id,
            "rollback_execution_id": execution_id,
            "updated_review_actions_summary": updated_actions,
            "rollback_applied": True,
            "effective_export_changed": False,
            "rebuild_triggered": False,
        },
        "blockers": [],
        "summary_stats": {},
    }


class TestBatch107ReviewOutcomeTracking:
    """Test review outcome tracking."""

    def test_execution_with_export_addition_classified_as_material_export_change(self):
        """Confirm execution adding reel to export → material_export_change."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        before_actions = _make_actions(["a", "b"], effective_map={"a": True, "b": False})
        after_actions = _make_actions(["a", "b"], effective_map={"a": True, "b": True})
        before_export = _make_export(["a"])
        after_export = _make_export(["a", "b"])

        result = build_review_outcome_tracking_summary(
            execution_summary=_make_execution_result("receipt_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        outcome = result["outcome_tracking"]
        assert outcome["outcome_classification"] == "material_export_change"
        assert outcome["net_effect_summary"]["effective_selected_added"] == 1

    def test_execution_with_review_only_change_classified_as_review_state_change_only(self):
        """Confirm review status change without export change → review_state_change_only."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        before_actions = _make_actions(["a"], status_map={"a": "unreviewed"}, effective_map={"a": True})
        after_actions = _make_actions(["a"], status_map={"a": "approved"}, effective_map={"a": True})
        before_export = _make_export(["a"])
        after_export = _make_export(["a"])

        result = build_review_outcome_tracking_summary(
            execution_summary=_make_execution_result("receipt_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        outcome = result["outcome_tracking"]
        assert outcome["outcome_classification"] == "review_state_change_only"
        assert outcome["net_effect_summary"]["review_status_changed"] == 1

    def test_assignment_only_change_classified_correctly(self):
        """Confirm assignment-only change → assignment_only_change."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True, include_assignment_changes_in_outcome_tracking=True)
        before_actions = _make_actions(["a"], assigned_map={"a": None}, assignment_status_map={"a": "unassigned"}, effective_map={"a": False})
        after_actions = _make_actions(["a"], assigned_map={"a": "r1"}, assignment_status_map={"a": "assigned_active"}, effective_map={"a": False})
        before_export = _make_export([])
        after_export = _make_export([])

        result = build_review_outcome_tracking_summary(
            execution_summary=_make_execution_result("receipt_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        outcome = result["outcome_tracking"]
        assert outcome["outcome_classification"] == "assignment_only_change"

    def test_rollback_restoring_prior_state_classified_as_rollback_restoration(self):
        """Confirm rollback with review status change → rollback_restoration."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        before_actions = _make_actions(["a"], status_map={"a": "approved"}, effective_map={"a": True})
        after_actions = _make_actions(["a"], status_map={"a": "unreviewed"}, effective_map={"a": False})
        before_export = _make_export(["a"])
        after_export = _make_export([])

        result = build_review_outcome_tracking_summary(
            rollback_summary=_make_rollback_result("receipt_001", "exec_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        outcome = result["outcome_tracking"]
        assert outcome["outcome_classification"] == "rollback_restoration"

    def test_no_op_operation_classified_as_no_effect(self):
        """Confirm no operation → no_effect."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        result = build_review_outcome_tracking_summary(config=cfg)

        outcome = result["outcome_tracking"]
        assert outcome["operation_type"] == "no_op"
        assert outcome["outcome_classification"] == "no_effect"

    def test_export_added_removed_counts_correct(self):
        """Confirm export additions and removals counted correctly."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        before_actions = _make_actions(["a", "b"], effective_map={"a": True, "b": True})
        after_actions = _make_actions(["a", "b", "c"], effective_map={"a": True, "b": False, "c": True})
        before_export = _make_export(["a", "b"])
        after_export = _make_export(["a", "c"])

        result = build_review_outcome_tracking_summary(
            execution_summary=_make_execution_result("receipt_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        outcome = result["outcome_tracking"]
        export_diff = outcome.get("export_state_diff", {})
        assert "c" in export_diff.get("reels_added_to_export", [])
        assert "b" in export_diff.get("reels_removed_from_export", [])
        assert "a" in export_diff.get("reels_unchanged_in_export", [])

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_outcome_tracking_summary.json written."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=True)
        before_actions = _make_actions(["a"], effective_map={"a": False})
        after_actions = _make_actions(["a"], effective_map={"a": True})
        before_export = _make_export([])
        after_export = _make_export(["a"])

        result = build_review_outcome_tracking_summary(
            execution_summary=_make_execution_result("receipt_001", after_actions),
            before_review_actions_summary=before_actions,
            after_review_actions_summary=after_actions,
            before_reviewed_export_summary=before_export,
            after_reviewed_export_summary=after_export,
            config=cfg,
        )

        from football_pipeline.io import write_review_outcome_tracking_summary
        write_review_outcome_tracking_summary(tmp_path / "review_outcome_tracking_summary.json", result)

        data = json.loads((tmp_path / "review_outcome_tracking_summary.json").read_text(encoding="utf-8"))
        assert "outcome_tracking" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_outcome_tracking_enabled=False)
        result = build_review_outcome_tracking_summary(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_outcome_tracking_disabled"
        assert result["outcome_tracking"] is None
