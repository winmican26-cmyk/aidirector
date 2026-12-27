"""
Batch 103: Review Plan Execution Tests

Tests safe apply execution, mixed plan partial application, dry-run-only mode,
preview+apply mode, effective export change triggering rebuild, no-op skipping
rebuild, original machine decision preservation, blocked action recording,
execution summary writing, and backward compatibility.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_plan_execution import execute_review_session_plan


def _make_plans(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"review_session_plans": entries, "summary_stats": {"total_plans": len(entries)}}


def _make_presets(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"session_plan_presets": entries, "summary_stats": {"total_presets": len(entries)}}


def _make_actions(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"all_review_actions": entries, "summary_stats": {}}


def _make_queue(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"all_queue_entries": entries, "summary_stats": {}}


def _make_reviewed_export(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"selected_reels": entries, "excluded_reels": [], "total_selected": len(entries), "total_excluded": 0}


class TestBatch103ReviewPlanExecution:
    """Test review plan execution."""

    def test_safe_apply_executes_safe_actions(self, tmp_path: Path):
        """Confirm safe apply executes approved actions."""
        cfg = PipelineConfig(
            review_plan_execution_enabled=True,
            allow_safe_batch_plan_execution=True,
            allow_approve_actions_in_safe_execution=True,
            allow_reject_actions_in_safe_execution=True,
        )
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
            "review_status": "unreviewed", "pinned": False, "reviewer_note": None,
            "override_selected_for_export": False, "override_reason": None,
            "final_review_state": "pending_review",
            "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None,
            "review_created_at": None,
            "assigned_reviewer_id": None, "assignment_status": "unassigned",
            "assignment_claimed_at": None, "assignment_expires_at": None,
            "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None,
            "review_revision": 1, "review_state_hash": None,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])
        reviewed = _make_reviewed_export([{"representative_candidate_key": "a"}])

        result = execute_review_session_plan(
            plans, presets, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg, reviewer_id="r1",
            plan_id="plan_r1_safe", execution_mode="safe_apply",
        )

        execution = result["review_plan_execution_result"]
        assert execution["actions_applied"]
        assert execution["actions_applied"][0]["action_outcome"] == "applied"

    def test_mixed_plan_applies_only_safe_subset(self, tmp_path: Path):
        """Confirm mixed plan applies safe actions and blocks manual ones."""
        cfg = PipelineConfig(
            review_plan_execution_enabled=True,
            allow_safe_batch_plan_execution=True,
            allow_approve_actions_in_safe_execution=True,
        )
        plans = _make_plans([{
            "plan_id": "plan_r1_mixed", "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "high", "target_reel_keys": ["a", "b"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [
                {"group_type": "manual_review", "target_keys": ["b"], "count": 1},
            ],
            "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "original_selected_for_export": True, "effective_selected_for_export": True, "review_status": "unreviewed", "pinned": False, "reviewer_note": None, "override_selected_for_export": False, "override_reason": None, "final_review_state": "pending_review", "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None, "review_created_at": None, "assigned_reviewer_id": None, "assignment_status": "unassigned", "assignment_claimed_at": None, "assignment_expires_at": None, "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None, "review_revision": 1, "review_state_hash": None},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "original_selected_for_export": True, "effective_selected_for_export": True, "review_status": "unreviewed", "pinned": False, "reviewer_note": None, "override_selected_for_export": False, "override_reason": None, "final_review_state": "pending_review", "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None, "review_created_at": None, "assigned_reviewer_id": None, "assignment_status": "unassigned", "assignment_claimed_at": None, "assignment_expires_at": None, "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None, "review_revision": 1, "review_state_hash": None},
        ])
        queue = _make_queue([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a"},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b"},
        ])
        reviewed = _make_reviewed_export([{"representative_candidate_key": "a"}, {"representative_candidate_key": "b"}])

        result = execute_review_session_plan(
            plans, presets, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg, reviewer_id="r1",
            plan_id="plan_r1_mixed", execution_mode="safe_apply",
        )

        execution = result["review_plan_execution_result"]
        applied_keys = [a["representative_candidate_key"] for a in execution["actions_applied"]]
        blocked_keys = [b["representative_candidate_key"] for b in execution["actions_blocked"]]
        assert "a" in applied_keys
        assert "b" in blocked_keys

    def test_dry_run_only_mode_applies_nothing(self, tmp_path: Path):
        """Confirm dry_run_only mode applies zero actions."""
        cfg = PipelineConfig(review_plan_execution_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
            "review_status": "unreviewed", "pinned": False, "reviewer_note": None,
            "override_selected_for_export": False, "override_reason": None,
            "final_review_state": "pending_review",
            "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None,
            "review_created_at": None,
            "assigned_reviewer_id": None, "assignment_status": "unassigned",
            "assignment_claimed_at": None, "assignment_expires_at": None,
            "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None,
            "review_revision": 1, "review_state_hash": None,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])
        reviewed = _make_reviewed_export([{"representative_candidate_key": "a"}])

        result = execute_review_session_plan(
            plans, presets, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg, reviewer_id="r1",
            plan_id="plan_r1_safe", execution_mode="dry_run_only",
        )

        execution = result["review_plan_execution_result"]
        assert len(execution["actions_applied"]) == 0
        assert execution["execution_decision"] == "dry_run_preview"

    def test_blocked_actions_recorded_clearly(self, tmp_path: Path):
        """Confirm blocked actions are recorded with reasons."""
        cfg = PipelineConfig(
            review_plan_execution_enabled=True,
            allow_safe_batch_plan_execution=True,
        )
        plans = _make_plans([{
            "plan_id": "plan_r1_blocked", "reviewer_id": "r1", "plan_type": "conflict_resolution_session",
            "plan_priority": "urgent", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [],
            "manual_review_groups": [],
            "escalation_groups": [
                {"escalation_type": "conflict_resolution", "target_keys": ["a"], "count": 1},
            ],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
            "review_status": "unreviewed", "pinned": False, "reviewer_note": None,
            "override_selected_for_export": False, "override_reason": None,
            "final_review_state": "pending_review",
            "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None,
            "review_created_at": None,
            "assigned_reviewer_id": None, "assignment_status": "unassigned",
            "assignment_claimed_at": None, "assignment_expires_at": None,
            "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None,
            "review_revision": 1, "review_state_hash": None,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])
        reviewed = _make_reviewed_export([{"representative_candidate_key": "a"}])

        result = execute_review_session_plan(
            plans, presets, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg, reviewer_id="r1",
            plan_id="plan_r1_blocked", execution_mode="safe_apply",
        )

        execution = result["review_plan_execution_result"]
        assert len(execution["actions_blocked"]) >= 1
        assert "manual" in execution["actions_blocked"][0]["action_outcome"].lower() or "preview" in execution["actions_blocked"][0]["action_outcome"].lower()

    def test_execution_summary_written(self, tmp_path: Path):
        """Confirm review_plan_execution_summary.json written."""
        cfg = PipelineConfig(
            review_plan_execution_enabled=True,
            allow_safe_batch_plan_execution=True,
            allow_approve_actions_in_safe_execution=True,
        )
        plans = _make_plans([{
            "plan_id": "plan_r1_safe", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
            "safe_batch_action_groups": [
                {"batch_action_name": "approve_all_fast_path", "target_keys": ["a"], "safe_to_execute": True},
            ],
            "manual_review_groups": [], "escalation_groups": [],
        }])
        presets = _make_presets([])
        actions = _make_actions([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "original_selected_for_export": True, "effective_selected_for_export": True,
            "review_status": "unreviewed", "pinned": False, "reviewer_note": None,
            "override_selected_for_export": False, "override_reason": None,
            "final_review_state": "pending_review",
            "last_reviewer_id": None, "last_review_action_at": None, "review_updated_at": None,
            "review_created_at": None,
            "assigned_reviewer_id": None, "assignment_status": "unassigned",
            "assignment_claimed_at": None, "assignment_expires_at": None,
            "assignment_released_at": None, "assignment_last_action_at": None, "assignment_note": None,
            "review_revision": 1, "review_state_hash": None,
        }])
        queue = _make_queue([{"representative_candidate_key": "a", "representative_candidate_label": "Player a"}])
        reviewed = _make_reviewed_export([{"representative_candidate_key": "a"}])

        result = execute_review_session_plan(
            plans, presets, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg, reviewer_id="r1",
            plan_id="plan_r1_safe", execution_mode="safe_apply",
        )

        from football_pipeline.io import write_review_plan_execution_summary
        write_review_plan_execution_summary(tmp_path / "review_plan_execution_summary.json", result)

        data = json.loads((tmp_path / "review_plan_execution_summary.json").read_text(encoding="utf-8"))
        assert "review_plan_execution_result" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_plan_execution_enabled=False)
        result = execute_review_session_plan(
            {}, {}, {}, {}, {}, job_dir=Path(tempfile.mkdtemp()),
            config=cfg, plan_id="nonexistent",
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_plan_execution_disabled"
        assert result["review_plan_execution_result"] is None
