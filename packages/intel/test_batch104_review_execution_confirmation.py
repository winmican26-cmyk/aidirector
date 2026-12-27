"""
Batch 104: Review Execution Confirmation Tests

Tests confirmation state initialization, approval/rejection/deferral of safe
and manual actions, partial confirmation, deterministic ordering, artifact
writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_confirmation import (
    initialize_execution_confirmation_state,
    apply_execution_confirmation_decisions,
)


def _make_console(planned_actions: list[dict[str, Any]]) -> dict[str, Any]:
    safe_count = sum(1 for a in planned_actions if a.get("safe_for_execution"))
    manual_count = sum(1 for a in planned_actions if a.get("requires_manual_confirmation"))
    if safe_count > 0 and manual_count == 0:
        status = "ready_for_safe_execution"
    elif safe_count > 0 and manual_count > 0:
        status = "mixed_confirmation_required"
    else:
        status = "ready_for_confirmation"
    return {
        "execution_console": {
            "console_id": "console_test_123",
            "reviewer_id": "r1",
            "target_plan_id": "plan_test",
            "target_preset_id": None,
            "console_status": status,
            "execution_decision": "allow_full_safe_execution",
            "safe_to_apply_directly": all(a.get("safe_for_execution", False) for a in planned_actions),
            "confirmation_required": True,
            "planned_actions": planned_actions,
            "confirmation_checklist": [],
            "ready_for_execution_actions": [a["planned_action_id"] for a in planned_actions if a.get("safe_for_execution")],
            "manual_confirmation_actions": [a["planned_action_id"] for a in planned_actions if a.get("requires_manual_confirmation")],
            "blocked_actions": [],
            "deferred_actions": [],
            "console_rationale": "Test console.",
        },
        "summary_stats": {"total_planned_actions": len(planned_actions)},
        "blockers": [],
    }


class TestBatch104ReviewExecutionConfirmation:
    """Test review execution confirmation state."""

    def test_confirmation_state_initializes_pending(self):
        """Confirm all actions start as pending."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])

        result = initialize_execution_confirmation_state(console, config=cfg)

        state = result["confirmation_state"]
        assert state["confirmation_status"] == "awaiting_reviewer_input"
        assert state["approved_action_ids"] == []
        assert state["rejected_action_ids"] == []
        assert state["deferred_action_ids"] == []
        assert state["ready_to_execute_action_ids"] == []
        conf = state["action_confirmations"][0]
        assert conf["confirmation_state"] == "pending"

    def test_approve_safe_actions_moves_to_ready_to_execute(self):
        """Confirm approving safe actions moves them to ready-to-execute."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "approved", "confirmation_reason": "Looks good."}]
        result = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        state = result["confirmation_state"]
        assert "pa_001" in state["ready_to_execute_action_ids"]
        assert "pa_001" in state["approved_action_ids"]

    def test_approve_manual_only_does_not_make_executable(self):
        """Confirm approving manual-only actions does NOT make them ready-to-execute."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "manual_review",
            "safe_for_execution": False, "requires_manual_confirmation": True,
            "initial_console_state": "manual_required", "predicted_state_change": False,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "approved", "confirmation_reason": "Approved but manual."}]
        result = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        state = result["confirmation_state"]
        assert "pa_001" in state["approved_action_ids"]
        assert "pa_001" not in state["ready_to_execute_action_ids"]

    def test_reject_actions_recorded(self):
        """Confirm rejected actions are recorded."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "rejected", "confirmation_reason": "Not ready."}]
        result = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        state = result["confirmation_state"]
        assert "pa_001" in state["rejected_action_ids"]

    def test_defer_actions_recorded(self):
        """Confirm deferred actions are recorded."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True, review_execution_console_allow_deferred_actions=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "deferred", "confirmation_reason": "Wait for more context."}]
        result = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        state = result["confirmation_state"]
        assert "pa_001" in state["deferred_action_ids"]

    def test_partial_confirmation_supported(self):
        """Confirm approving only some actions is supported."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True, review_execution_console_allow_partial_confirmation=True)
        console = _make_console([
            {"planned_action_id": "pa_001", "representative_candidate_key": "a", "representative_candidate_label": "Player a", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "initial_console_state": "safe_ready", "predicted_state_change": True, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
            {"planned_action_id": "pa_002", "representative_candidate_key": "b", "representative_candidate_label": "Player b", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "initial_console_state": "safe_ready", "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
        ])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        # Approve only one.
        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "approved"}]
        result = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        state = result["confirmation_state"]
        assert "pa_001" in state["approved_action_ids"]
        assert "pa_002" not in state["approved_action_ids"]
        assert state["confirmation_status"] == "partially_confirmed"

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same confirmation state."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        decisions = [{"planned_action_id": "pa_001", "confirmation_state": "approved"}]
        r1 = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")
        r2 = apply_execution_confirmation_decisions(init_result, decisions, config=cfg, reviewer_id="r1")

        assert r1["confirmation_state"]["approved_action_ids"] == r2["confirmation_state"]["approved_action_ids"]
        assert r1["confirmation_state"]["confirmation_status"] == r2["confirmation_state"]["confirmation_status"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_execution_confirmation_summary.json written."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        init_result = initialize_execution_confirmation_state(console, config=cfg)

        from football_pipeline.io import write_review_execution_confirmation_summary
        write_review_execution_confirmation_summary(tmp_path / "review_execution_confirmation_summary.json", init_result)

        data = json.loads((tmp_path / "review_execution_confirmation_summary.json").read_text(encoding="utf-8"))
        assert "confirmation_state" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_confirmation_enabled=False)
        console = _make_console([])
        result = initialize_execution_confirmation_state(console, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_execution_confirmation_disabled"
        assert result["confirmation_state"] is None
