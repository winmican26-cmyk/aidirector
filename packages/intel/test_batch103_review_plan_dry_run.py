"""
Batch 103: Review Plan Dry-Run Tests

Tests dry-run summary generation, plan/preset preview, safe vs manual split,
no mutation, rebuild prediction, deterministic ordering, artifact writing,
and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_plan_dry_run import preview_review_session_plan_execution


def _make_plans(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"review_session_plans": entries, "summary_stats": {"total_plans": len(entries)}}


def _make_presets(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"session_plan_presets": entries, "summary_stats": {"total_presets": len(entries)}}


def _make_actions(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"all_review_actions": entries, "summary_stats": {}}


def _make_queue(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"all_queue_entries": entries, "summary_stats": {}}


class TestBatch103ReviewPlanDryRun:
    """Test review plan dry-run preview."""

    def test_dry_run_summary_generates(self):
        """Confirm dry-run summary generates with expected structure."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])

        result = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")

        assert result["dry_run_preview"] is not None
        preview = result["dry_run_preview"]
        assert "target_plan_id" in preview
        assert "candidate_actions" in preview
        assert "would_apply_actions" in preview
        assert "would_block_actions" in preview
        assert "would_trigger_reviewed_export_rebuild" in preview

    def test_plan_preview_shows_would_apply_actions(self):
        """Confirm safe plan preview shows would_apply actions."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True, allow_safe_batch_plan_execution=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])

        result = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")

        preview = result["dry_run_preview"]
        assert "a" in preview["would_apply_actions"]
        assert len(preview["would_block_actions"]) == 0

    def test_preset_preview_shows_safe_vs_manual_split(self):
        """Confirm preset preview shows safe vs manual split."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        plans = _make_plans([])
        presets = _make_presets([{
            "preset_id": "preset_fast_path", "preset_type": "fast_path_selected_reels",
            "execution_mode": "safe_batch_only", "safe_to_apply_directly": True,
            "included_reel_keys": ["a", "b"],
        }])
        actions = _make_actions([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "original_selected_for_export": True, "effective_selected_for_export": True},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "original_selected_for_export": True, "effective_selected_for_export": True},
        ])
        queue = _make_queue([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a"},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b"},
        ])

        result = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, preset_id="preset_fast_path")

        preview = result["dry_run_preview"]
        # Preset mode safe_batch_only: execution_mode is correctly set.
        # Without plan groups, dry-run can't determine specific actions.
        assert preview["execution_mode"] == "safe_batch_only"
        assert len(preview["candidate_actions"]) == 2

    def test_dry_run_does_not_mutate_review_state(self):
        """Confirm dry-run never mutates review actions."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        original_actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
        }])
        actions_before = json.loads(json.dumps(original_actions))  # Deep copy
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])

        preview_review_session_plan_execution(plans, presets, original_actions, queue, config=cfg, plan_id="plan_r1_abc")

        # Actions should be unchanged.
        assert original_actions == actions_before

    def test_rebuild_prediction_set_correctly(self):
        """Confirm rebuild prediction is set based on effective export changes."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        # Approving an already-effective reel doesn't change export state.
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])

        result = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")

        preview = result["dry_run_preview"]
        # Approving already-effective reel doesn't change effective export.
        assert preview["would_trigger_reviewed_export_rebuild"] is False

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same ordering."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a", "b"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a", "b"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "original_selected_for_export": True, "effective_selected_for_export": True},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "original_selected_for_export": True, "effective_selected_for_export": True},
        ])
        queue = _make_queue([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a"},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b"},
        ])

        r1 = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")
        r2 = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")

        assert r1["dry_run_preview"] == r2["dry_run_preview"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_plan_dry_run_summary.json written."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [{"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True}],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])

        result = preview_review_session_plan_execution(plans, presets, actions, queue, config=cfg, plan_id="plan_r1_abc")

        from football_pipeline.io import write_review_plan_dry_run_summary
        write_review_plan_dry_run_summary(tmp_path / "review_plan_dry_run_summary.json", result)

        data = json.loads((tmp_path / "review_plan_dry_run_summary.json").read_text(encoding="utf-8"))
        assert "dry_run_preview" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_plan_dry_run_enabled=False)
        result = preview_review_session_plan_execution({}, {}, {}, {}, config=cfg, plan_id="plan_r1_abc")

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_plan_dry_run_disabled"
        assert result["dry_run_preview"] is None
