"""
Batch 105: Review Receipt Execution Runner Tests

Tests that the runner executes only approved actions, ignores rejected/deferred,
creates mutation records, triggers rebuild correctly, and is backward compatible.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_receipt_execution_runner import execute_review_receipt
from football_pipeline.review_actions import build_review_actions_summary


def _make_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
        })
    return {"all_review_entries": entries}


def _make_actions(keys: list[str], config: PipelineConfig) -> dict[str, Any]:
    surface = _make_surface(keys)
    return build_review_actions_summary(surface, config=config, reviewer_id="r1", action_timestamp="2025-01-01T00:00:00.000000Z")


def _make_queue(keys: list[str]) -> dict[str, Any]:
    entries = []
    for key in keys:
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_state": "unreviewed",
            "queue_priority": "review_needed",
            "changed_since_last_run": False,
            "delta_reasons": [],
            "selected_for_export": key == "a",
            "effective_selected_for_export": key == "a",
            "confidence": 0.70,
            "rank": 1,
            "rationale": "",
        })
    return {"all_queue_entries": entries}


def _make_reviewed_export(keys: list[str]) -> dict[str, Any]:
    return {"selected_reels": [{"representative_candidate_key": k} for k in keys if k == "a"], "excluded_reels": [], "total_selected": 1, "total_excluded": len(keys) - 1}


def _make_receipt(execution_receipt_id: str, ready_ids: list[str], approved_ids: list[str], blocked_ids: list[str], receipt_status: str, planned_actions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "execution_receipt": {
            "execution_receipt_id": execution_receipt_id,
            "console_id": "console_test",
            "confirmation_session_id": "confirm_test",
            "reviewer_id": "r1",
            "target_plan_id": "plan_test",
            "target_preset_id": None,
            "receipt_status": receipt_status,
            "approved_action_ids": approved_ids,
            "rejected_action_ids": [],
            "deferred_action_ids": [],
            "ready_to_execute_action_ids": ready_ids,
            "blocked_action_ids": blocked_ids,
            "receipt_summary": "Test receipt.",
            "rollback_hook_metadata": {"rollback_hook_id": "rbhook_test", "rollback_hook_type": "execution_batch_safe_actions", "eligible_for_future_rollback": True},
            "receipt_rationale": "Test.",
            "planned_actions": planned_actions,
        },
        "summary_stats": {"approved_count": len(approved_ids), "ready_to_execute_count": len(ready_ids)},
        "blockers": [],
    }


class TestBatch105ReviewReceiptExecutionRunner:
    """Test receipt-bound execution runner."""

    def test_executes_only_approved_actions(self, tmp_path: Path):
        """Confirm only ready_to_execute_action_ids are executed."""
        cfg = PipelineConfig(review_receipt_execution_enabled=True, allow_approve_actions_in_safe_execution=True)
        actions = _make_actions(["a", "b", "c"], cfg)
        # Mark "a" as effective selected.
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["effective_selected_for_export"] = True

        receipt = _make_receipt(
            execution_receipt_id="receipt_test_123",
            ready_ids=["pa_001"],
            approved_ids=["pa_001"],
            blocked_ids=[],
            receipt_status="approved_safe_subset_ready",
            planned_actions=[{
                "planned_action_id": "pa_001", "representative_candidate_key": "a",
                "representative_candidate_label": "Player a", "action_name": "approve",
                "safe_for_execution": True, "requires_manual_confirmation": False,
                "initial_console_state": "safe_ready",
            }],
        )
        queue = _make_queue(["a", "b", "c"])
        reviewed = _make_reviewed_export(["a", "b", "c"])

        result = execute_review_receipt(
            receipt, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg,
            execution_receipt_id="receipt_test_123", reviewer_id="r1",
        )

        execution = result["receipt_execution_result"]
        assert len(execution["actions_executed"]) == 1
        assert execution["actions_executed"][0]["planned_action_id"] == "pa_001"

    def test_ignores_rejected_deferred(self, tmp_path: Path):
        """Confirm rejected/deferred actions are not executed."""
        cfg = PipelineConfig(review_receipt_execution_enabled=True)
        actions = _make_actions(["a", "b"], cfg)

        # Receipt has only "a" as ready, "b" is rejected (not in ready_ids).
        receipt = _make_receipt(
            execution_receipt_id="receipt_test_456",
            ready_ids=["pa_001"],
            approved_ids=["pa_001"],
            blocked_ids=["pa_002"],
            receipt_status="approved_safe_subset_ready",
            planned_actions=[
                {"planned_action_id": "pa_001", "representative_candidate_key": "a", "representative_candidate_label": "Player a", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "initial_console_state": "safe_ready"},
                {"planned_action_id": "pa_002", "representative_candidate_key": "b", "representative_candidate_label": "Player b", "action_name": "approve", "safe_for_execution": False, "requires_manual_confirmation": False, "initial_console_state": "blocked"},
            ],
        )
        queue = _make_queue(["a", "b"])
        reviewed = _make_reviewed_export(["a", "b"])

        result = execute_review_receipt(
            receipt, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg,
            execution_receipt_id="receipt_test_456", reviewer_id="r1",
        )

        execution = result["receipt_execution_result"]
        executed_keys = [e["planned_action_id"] for e in execution["actions_executed"]]
        blocked_keys = [b["planned_action_id"] for b in execution["actions_blocked"]]
        assert "pa_001" in executed_keys
        assert "pa_002" in blocked_keys

    def test_mutation_records_created(self, tmp_path: Path):
        """Confirm mutation records are created for each executed action."""
        cfg = PipelineConfig(review_receipt_execution_enabled=True, allow_approve_actions_in_safe_execution=True)
        actions = _make_actions(["a"], cfg)
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["effective_selected_for_export"] = False

        receipt = _make_receipt(
            execution_receipt_id="receipt_test_789",
            ready_ids=["pa_001"],
            approved_ids=["pa_001"],
            blocked_ids=[],
            receipt_status="approved_safe_subset_ready",
            planned_actions=[{
                "planned_action_id": "pa_001", "representative_candidate_key": "a",
                "representative_candidate_label": "Player a", "action_name": "approve",
                "safe_for_execution": True, "requires_manual_confirmation": False,
                "initial_console_state": "safe_ready",
            }],
        )
        queue = _make_queue(["a"])
        reviewed = _make_reviewed_export(["a"])

        result = execute_review_receipt(
            receipt, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg,
            execution_receipt_id="receipt_test_789", reviewer_id="r1",
        )

        execution = result["receipt_execution_result"]
        assert len(execution["mutation_records"]) >= 1
        mutation = execution["mutation_records"][0]
        assert "mutation_id" in mutation
        assert mutation["execution_receipt_id"] == "receipt_test_789"
        assert mutation["representative_candidate_key"] == "a"
        assert mutation["action_name"] == "approve"
        assert "previous_state" in mutation
        assert "new_state" in mutation

    def test_rebuild_triggers_correctly(self, tmp_path: Path):
        """Confirm rebuild triggers when effective export changes."""
        cfg = PipelineConfig(review_receipt_execution_enabled=True, allow_reject_actions_in_safe_execution=True)
        actions = _make_actions(["a"], cfg)
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["effective_selected_for_export"] = True

        receipt = _make_receipt(
            execution_receipt_id="receipt_test_rebuild",
            ready_ids=["pa_001"],
            approved_ids=["pa_001"],
            blocked_ids=[],
            receipt_status="approved_safe_subset_ready",
            planned_actions=[{
                "planned_action_id": "pa_001", "representative_candidate_key": "a",
                "representative_candidate_label": "Player a", "action_name": "reject",
                "safe_for_execution": True, "requires_manual_confirmation": False,
                "initial_console_state": "safe_ready",
            }],
        )
        queue = _make_queue(["a"])
        reviewed = _make_reviewed_export(["a"])

        result = execute_review_receipt(
            receipt, actions, queue, reviewed,
            job_dir=tmp_path, config=cfg,
            execution_receipt_id="receipt_test_rebuild", reviewer_id="r1",
        )

        execution = result["receipt_execution_result"]
        # Rejecting an effective-selected reel should trigger rebuild.
        assert execution["rebuild_triggered"] is True
        assert execution["reviewed_export_summary_path"] is not None

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_receipt_execution_enabled=False)
        result = execute_review_receipt(
            {}, {}, {}, {}, job_dir=Path(tempfile.mkdtemp()),
            config=cfg, execution_receipt_id="receipt_test",
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_receipt_execution_disabled"
        assert result["receipt_execution_result"] is None
