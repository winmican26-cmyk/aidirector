"""
Batch 104: Review Execution Receipts Tests

Tests receipt generation from console + confirmation, safe subset status,
approvals with nothing executable, blocked console, rollback hook metadata,
rejected/deferred/blocked inclusion, deterministic ordering, artifact writing,
and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_receipts import build_review_execution_receipt


def _make_console(planned_actions: list[dict[str, Any]], blocked_ids: list[str] | None = None) -> dict[str, Any]:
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
            "console_id": "console_test_123", "reviewer_id": "r1",
            "target_plan_id": "plan_test", "target_preset_id": None,
            "console_status": status, "execution_decision": "allow_full_safe_execution",
            "safe_to_apply_directly": True, "confirmation_required": True,
            "planned_actions": planned_actions, "confirmation_checklist": [],
            "ready_for_execution_actions": [a["planned_action_id"] for a in planned_actions if a.get("safe_for_execution")],
            "manual_confirmation_actions": [a["planned_action_id"] for a in planned_actions if a.get("requires_manual_confirmation")],
            "blocked_actions": blocked_ids or [], "deferred_actions": [],
            "console_rationale": "Test console.",
        },
        "summary_stats": {"total_planned_actions": len(planned_actions)},
        "blockers": [],
    }


def _make_confirmation(approved_ids: list[str], rejected_ids: list[str], deferred_ids: list[str], ready_ids: list[str], status: str) -> dict[str, Any]:
    return {
        "confirmation_state": {
            "confirmation_session_id": "confirm_test_456", "console_id": "console_test_123",
            "reviewer_id": "r1", "confirmation_status": status,
            "action_confirmations": [],
            "approved_action_ids": approved_ids, "rejected_action_ids": rejected_ids,
            "deferred_action_ids": deferred_ids, "ready_to_execute_action_ids": ready_ids,
            "confirmation_rationale": "Test confirmation.",
        },
        "summary_stats": {"approved_count": len(approved_ids), "rejected_count": len(rejected_ids), "deferred_count": len(deferred_ids)},
        "blockers": [],
    }


class TestBatch104ReviewExecutionReceipts:
    """Test review execution receipts."""

    def test_receipt_generates_from_console_and_confirmation(self):
        """Confirm receipt generates with expected structure."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], ["pa_001"], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        assert result["execution_receipt"] is not None
        receipt = result["execution_receipt"]
        assert "execution_receipt_id" in receipt
        assert "rollback_hook_metadata" in receipt
        assert "receipt_status" in receipt

    def test_approved_safe_subset_yields_approved_safe_subset_ready(self):
        """Confirm receipt status is approved_safe_subset_ready when safe actions are approved."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], ["pa_001"], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        receipt = result["execution_receipt"]
        assert receipt["receipt_status"] == "approved_safe_subset_ready"

    def test_approvals_with_no_executable_yields_approved_nothing_executable(self):
        """Confirm receipt status is approved_nothing_executable when approved actions are not executable."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        # Manual-only action — approved but not executable.
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "manual_review",
            "safe_for_execution": False, "requires_manual_confirmation": True,
            "initial_console_state": "manual_required", "predicted_state_change": False,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], [], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        receipt = result["execution_receipt"]
        assert receipt["receipt_status"] == "approved_nothing_executable"

    def test_blocked_console_yields_blocked_receipt(self):
        """Confirm blocked console yields blocked receipt status."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "manual_escalation",
            "safe_for_execution": False, "requires_manual_confirmation": True,
            "initial_console_state": "blocked", "predicted_state_change": False,
            "predicted_effective_export_change": False, "predicted_rebuild_impact": False,
            "blocking_reason": "conflict_detected",
        }], blocked_ids=["pa_001"])
        confirmation = _make_confirmation([], [], [], [], "blocked")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        receipt = result["execution_receipt"]
        assert receipt["receipt_status"] == "blocked"

    def test_rollback_hook_metadata_populated(self):
        """Confirm rollback hook metadata is generated for safe approved actions."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], ["pa_001"], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        receipt = result["execution_receipt"]
        hook = receipt["rollback_hook_metadata"]
        assert "rollback_hook_id" in hook
        assert hook["rollback_hook_type"] == "execution_batch_safe_actions"
        assert hook["eligible_for_future_rollback"] is True
        assert hook["expected_mutation_scope"] == "export_state_change"

    def test_receipt_includes_rejected_deferred_blocked_as_configured(self):
        """Confirm receipt includes all action categories based on config."""
        cfg = PipelineConfig(
            review_execution_receipts_enabled=True,
            execution_receipt_include_blocked_actions=True,
            execution_receipt_include_rejected_actions=True,
            execution_receipt_include_deferred_actions=True,
        )
        console = _make_console([
            {"planned_action_id": "pa_001", "representative_candidate_key": "a", "representative_candidate_label": "Player a", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "initial_console_state": "safe_ready", "predicted_state_change": True, "predicted_effective_export_change": True, "predicted_rebuild_impact": True},
            {"planned_action_id": "pa_002", "representative_candidate_key": "b", "representative_candidate_label": "Player b", "action_name": "approve", "safe_for_execution": True, "requires_manual_confirmation": False, "initial_console_state": "safe_ready", "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False},
            {"planned_action_id": "pa_003", "representative_candidate_key": "c", "representative_candidate_label": "Player c", "action_name": "manual_review", "safe_for_execution": False, "requires_manual_confirmation": True, "initial_console_state": "blocked", "predicted_state_change": False, "predicted_effective_export_change": False, "predicted_rebuild_impact": False, "blocking_reason": "conflict"},
        ], blocked_ids=["pa_003"])
        confirmation = _make_confirmation(["pa_001"], ["pa_002"], ["pa_003"], ["pa_001"], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        receipt = result["execution_receipt"]
        assert "pa_001" in receipt["approved_action_ids"]
        assert "pa_002" in receipt["rejected_action_ids"]
        assert "pa_003" in receipt["blocked_action_ids"]

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same receipt (excluding uuid fields)."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], ["pa_001"], "fully_confirmed_safe_subset")

        r1 = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")
        r2 = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        # Receipt IDs differ (uuid), but status, action lists, and hook type should match.
        assert r1["execution_receipt"]["receipt_status"] == r2["execution_receipt"]["receipt_status"]
        assert r1["execution_receipt"]["approved_action_ids"] == r2["execution_receipt"]["approved_action_ids"]
        assert r1["execution_receipt"]["rollback_hook_metadata"]["rollback_hook_type"] == r2["execution_receipt"]["rollback_hook_metadata"]["rollback_hook_type"]

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_execution_receipt_summary.json written."""
        cfg = PipelineConfig(review_execution_receipts_enabled=True)
        console = _make_console([{
            "planned_action_id": "pa_001", "representative_candidate_key": "a",
            "representative_candidate_label": "Player a", "action_name": "approve",
            "safe_for_execution": True, "requires_manual_confirmation": False,
            "initial_console_state": "safe_ready", "predicted_state_change": True,
            "predicted_effective_export_change": True, "predicted_rebuild_impact": True,
        }])
        confirmation = _make_confirmation(["pa_001"], [], [], ["pa_001"], "fully_confirmed_safe_subset")

        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        from football_pipeline.io import write_review_execution_receipt_summary
        write_review_execution_receipt_summary(tmp_path / "review_execution_receipt_summary.json", result)

        data = json.loads((tmp_path / "review_execution_receipt_summary.json").read_text(encoding="utf-8"))
        assert "execution_receipt" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_receipts_enabled=False)
        console = _make_console([])
        confirmation = _make_confirmation([], [], [], [], "awaiting_reviewer_input")
        result = build_review_execution_receipt(console, confirmation, config=cfg, reviewer_id="r1")

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_execution_receipts_disabled"
        assert result["execution_receipt"] is None
