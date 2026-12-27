"""
Batch 105: Review Execution Rollback Link Tests

Tests rollback target generation, inverse action correctness, no-op case handling,
and backward compatibility.
"""
from __future__ import annotations

from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_rollback_link import build_execution_rollback_link


def _make_execution_result(execution_id: str, receipt_id: str, mutation_records: list[dict[str, Any]], effective_changed: bool) -> dict[str, Any]:
    return {
        "receipt_execution_result": {
            "execution_id": execution_id,
            "execution_receipt_id": receipt_id,
            "reviewer_id": "r1",
            "actions_executed": [],
            "actions_blocked": [],
            "mutation_records": mutation_records,
            "effective_export_changed": effective_changed,
            "rebuild_triggered": effective_changed,
            "reviewed_export_summary_path": None,
            "execution_rationale": "Test.",
        },
        "blockers": [],
        "summary_stats": {
            "total_executed": len(mutation_records),
            "total_mutations": len(mutation_records),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": effective_changed,
        },
    }


class TestBatch105ReviewExecutionRollbackLink:
    """Test review execution rollback link."""

    def test_rollback_targets_generated_correctly(self):
        """Confirm rollback targets are generated from mutation records."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "approve", "previous_state": {"effective_selected_for_export": False, "review_status": "unreviewed"}, "new_state": {"effective_selected_for_export": True, "review_status": "approved"}, "effective_export_before": False, "effective_export_after": True},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=True)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        link = rollback_result["rollback_link"]
        assert link["rollback_ready"] is True
        assert len(link["rollback_mutation_targets"]) == 1
        target = link["rollback_mutation_targets"][0]
        assert target["mutation_id"] == "mut_001"
        assert target["candidate_key"] == "a"
        assert target["inverse_action"] == "revert_to_previous_selection"

    def test_inverse_actions_correct_for_approve(self):
        """Confirm approve → revert_to_previous_selection."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "approve", "previous_state": {"effective_selected_for_export": False}, "new_state": {"effective_selected_for_export": True}},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=True)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        target = rollback_result["rollback_link"]["rollback_mutation_targets"][0]
        assert target["inverse_action"] == "revert_to_previous_selection"

    def test_inverse_actions_correct_for_reject(self):
        """Confirm reject → revert_to_previous_selection."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "reject", "previous_state": {"effective_selected_for_export": True}, "new_state": {"effective_selected_for_export": False}},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=True)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        target = rollback_result["rollback_link"]["rollback_mutation_targets"][0]
        assert target["inverse_action"] == "revert_to_previous_selection"

    def test_inverse_actions_correct_for_claim(self):
        """Confirm claim → release_claim."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "claim_for_review", "previous_state": {}, "new_state": {}},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=False)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        target = rollback_result["rollback_link"]["rollback_mutation_targets"][0]
        assert target["inverse_action"] == "release_claim"

    def test_inverse_actions_correct_for_refresh(self):
        """Confirm refresh → restore_expiry_timestamp."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "refresh_review_claim", "previous_state": {}, "new_state": {}},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=False)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        target = rollback_result["rollback_link"]["rollback_mutation_targets"][0]
        assert target["inverse_action"] == "restore_expiry_timestamp"

    def test_no_op_case_handled(self):
        """Confirm no mutations → no_op strategy, not rollback_ready."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        result = _make_execution_result("exec_001", "receipt_001", [], effective_changed=False)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        link = rollback_result["rollback_link"]
        assert link["rollback_strategy"] == "no_op"
        assert link["rollback_ready"] is False
        assert len(link["rollback_mutation_targets"]) == 0

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same rollback link."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=True, rollback_enable_for_receipt_execution=True)
        mutations = [
            {"mutation_id": "mut_001", "representative_candidate_key": "a", "action_name": "approve", "previous_state": {"effective_selected_for_export": False}, "new_state": {"effective_selected_for_export": True}},
            {"mutation_id": "mut_002", "representative_candidate_key": "b", "action_name": "approve", "previous_state": {"effective_selected_for_export": False}, "new_state": {"effective_selected_for_export": True}},
        ]
        result = _make_execution_result("exec_001", "receipt_001", mutations, effective_changed=True)

        r1 = build_execution_rollback_link(result, config=cfg)
        r2 = build_execution_rollback_link(result, config=cfg)

        # Excluding uuid-based IDs, targets should match.
        t1 = [(t["mutation_id"], t["candidate_key"], t["inverse_action"]) for t in r1["rollback_link"]["rollback_mutation_targets"]]
        t2 = [(t["mutation_id"], t["candidate_key"], t["inverse_action"]) for t in r2["rollback_link"]["rollback_mutation_targets"]]
        assert t1 == t2

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_rollback_link_enabled=False)
        result = _make_execution_result("exec_001", "receipt_001", [], effective_changed=False)

        rollback_result = build_execution_rollback_link(result, config=cfg)

        assert len(rollback_result["blockers"]) > 0
        assert rollback_result["blockers"][0]["reason"] == "review_execution_rollback_link_disabled"
        assert rollback_result["rollback_link"] is None
