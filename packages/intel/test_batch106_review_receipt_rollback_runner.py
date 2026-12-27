"""
Batch 106: Review Receipt Rollback Runner Tests

Tests rollback execution, state restoration, rebuild triggering, double rollback
blocking, unsupported inverse action blocking, no-op handling, and backward compatibility.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_receipt_rollback_runner import run_review_receipt_rollback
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


def _make_reviewed_export(keys: list[str]) -> dict[str, Any]:
    return {"selected_reels": [{"representative_candidate_key": k} for k in keys if k == "a"], "excluded_reels": [], "total_selected": 1, "total_excluded": len(keys) - 1}


def _make_rollback_link(execution_id: str, receipt_id: str, targets: list[dict[str, Any]], ready: bool, already_rolled_back: bool = False) -> dict[str, Any]:
    return {
        "rollback_link": {
            "rollback_execution_id": execution_id,
            "execution_receipt_id": receipt_id,
            "rollback_ready": ready,
            "rollback_strategy": "reverse_mutations_in_order" if targets else "no_op",
            "rollback_mutation_targets": targets,
            "rollback_rationale": "Test rollback link.",
            "rollback_already_applied": already_rolled_back,
        },
        "summary_stats": {"total_mutation_targets": len(targets), "rollback_ready": ready},
        "blockers": [],
    }


class TestBatch106ReviewReceiptRollbackRunner:
    """Test receipt rollback runner."""

    def test_rollback_executes_valid_targets(self, tmp_path: Path):
        """Confirm rollback executes valid rollback targets."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True)
        actions = _make_actions(["a"], cfg)
        # Simulate the action was approved (effective_selected=True).
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["review_status"] = "approved"
                rec["effective_selected_for_export"] = True

        # Rollback target: revert to previous unreviewed state.
        targets = [{
            "mutation_id": "mut_001",
            "candidate_key": "a",
            "inverse_action": "revert_to_previous_selection",
            "previous_state": {
                "review_status": "unreviewed",
                "effective_selected_for_export": False,
                "original_selected_for_export": True,
                "pinned": False,
                "reviewer_note": None,
                "override_selected_for_export": False,
                "override_reason": None,
            },
        }]
        rollback_link = _make_rollback_link("exec_001", "receipt_001", targets, ready=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        execution = result["rollback_execution_result"]
        assert execution["rollback_applied"] is True
        assert len(execution["rollback_targets_executed"]) == 1
        assert execution["rollback_targets_executed"][0]["outcome"] == "applied"

    def test_rollback_restores_previous_review_state_exactly(self, tmp_path: Path):
        """Confirm rollback restores the exact previous review state."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True)
        actions = _make_actions(["a"], cfg)
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["review_status"] = "approved"
                rec["effective_selected_for_export"] = True

        targets = [{
            "mutation_id": "mut_001",
            "candidate_key": "a",
            "inverse_action": "revert_to_previous_selection",
            "previous_state": {
                "review_status": "unreviewed",
                "effective_selected_for_export": False,
                "original_selected_for_export": True,
                "pinned": False,
                "reviewer_note": None,
                "override_selected_for_export": False,
                "override_reason": None,
            },
        }]
        rollback_link = _make_rollback_link("exec_001", "receipt_001", targets, ready=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        # Check the updated review actions.
        updated = result["rollback_execution_result"]["updated_review_actions_summary"]
        a_rec = [r for r in updated["all_review_actions"] if r["representative_candidate_key"] == "a"][0]
        assert a_rec["review_status"] == "unreviewed"
        assert a_rec["effective_selected_for_export"] is False

    def test_rollback_rebuild_triggers_only_when_effective_export_changes(self, tmp_path: Path):
        """Confirm rebuild triggers only when rollback changes effective export."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True, rollback_rebuild_reviewed_export_on_effective_change=True)
        actions = _make_actions(["a"], cfg)
        for rec in actions["all_review_actions"]:
            if rec["representative_candidate_key"] == "a":
                rec["review_status"] = "approved"
                rec["effective_selected_for_export"] = True

        # Rollback changes effective export from True to False.
        targets = [{
            "mutation_id": "mut_001",
            "candidate_key": "a",
            "inverse_action": "revert_to_previous_selection",
            "previous_state": {
                "review_status": "unreviewed",
                "effective_selected_for_export": False,
                "original_selected_for_export": True,
                "pinned": False,
                "reviewer_note": None,
                "override_selected_for_export": False,
                "override_reason": None,
            },
        }]
        rollback_link = _make_rollback_link("exec_001", "receipt_001", targets, ready=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        execution = result["rollback_execution_result"]
        assert execution["effective_export_changed"] is True
        assert execution["rebuild_triggered"] is True
        assert execution["reviewed_export_summary_path"] is not None

    def test_double_rollback_is_blocked(self, tmp_path: Path):
        """Confirm double rollback of the same execution is blocked."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True, prevent_double_execution_rollback=True)
        actions = _make_actions(["a"], cfg)

        # Link says already rolled back.
        targets = [{
            "mutation_id": "mut_001",
            "candidate_key": "a",
            "inverse_action": "revert_to_previous_selection",
            "previous_state": {"review_status": "unreviewed", "effective_selected_for_export": False},
        }]
        rollback_link = _make_rollback_link("exec_001", "receipt_001", targets, ready=True, already_rolled_back=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "rollback_already_applied"

    def test_unsupported_inverse_action_is_blocked_clearly(self, tmp_path: Path):
        """Confirm unsupported inverse actions are blocked explicitly."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True)
        actions = _make_actions(["a"], cfg)

        targets = [{
            "mutation_id": "mut_001",
            "candidate_key": "a",
            "inverse_action": "unsupported_magic_action",
        }]
        rollback_link = _make_rollback_link("exec_001", "receipt_001", targets, ready=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        execution = result["rollback_execution_result"]
        assert len(execution["rollback_targets_blocked"]) == 1
        assert "unsupported_inverse_action" in execution["rollback_targets_blocked"][0]["reason"]

    def test_no_op_rollback_link_handled_correctly(self, tmp_path: Path):
        """Confirm rollback link with no targets returns blocker."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True)
        actions = _make_actions(["a"], cfg)

        # Empty targets, but ready=True.
        rollback_link = _make_rollback_link("exec_001", "receipt_001", [], ready=True)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        # No targets → blocker.
        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "rollback_no_targets"

    def test_not_ready_rollback_blocked(self, tmp_path: Path):
        """Confirm rollback_not_ready is blocked."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=True)
        actions = _make_actions(["a"], cfg)
        rollback_link = _make_rollback_link("exec_001", "receipt_001", [], ready=False)
        reviewed = _make_reviewed_export(["a"])

        result = run_review_receipt_rollback(
            rollback_link, actions, reviewed,
            job_dir=tmp_path, config=cfg,
            rollback_execution_id="exec_001", rollback_requested_by="r1",
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "rollback_not_ready"

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_receipt_rollback_runner_enabled=False)
        result = run_review_receipt_rollback(
            {}, {}, {}, job_dir=tempfile.mkdtemp(),
            config=cfg, rollback_execution_id="exec_001",
        )

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "rollback_runner_disabled"
        assert result["rollback_execution_result"] is None
