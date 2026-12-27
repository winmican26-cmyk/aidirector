"""
Batch 106: Review Execution Rollback History Tests

Tests rollback history appending, multiple rollback runs preserved, deterministic
ordering, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_rollback_history import append_review_execution_rollback_history


def _make_rollback_result(execution_id: str, receipt_id: str, executed_count: int, blocked_count: int, effective_changed: bool, rebuild: bool, source_mutation_ids: list[str], rollback_mutation_ids: list[str], applied: bool) -> dict[str, Any]:
    return {
        "rollback_execution_result": {
            "rollback_run_id": f"rb_run_{execution_id}",
            "rollback_execution_id": execution_id,
            "source_execution_receipt_id": receipt_id,
            "rollback_requested_by": "r1",
            "rollback_applied": applied,
            "rollback_targets_requested": executed_count + blocked_count,
            "rollback_targets_executed": [{"mutation_id": mid} for mid in source_mutation_ids[:executed_count]],
            "rollback_targets_skipped": [],
            "rollback_targets_blocked": [{"mutation_id": f"blocked_{i}"} for i in range(blocked_count)],
            "rollback_mutation_records": [{"rollback_mutation_id": mid} for mid in rollback_mutation_ids],
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild,
            "reviewed_export_summary_path": None,
            "rollback_rationale": "Test rollback.",
        },
        "blockers": [],
        "summary_stats": {
            "total_requested": executed_count + blocked_count,
            "total_executed": executed_count,
            "total_blocked": blocked_count,
            "total_rollback_mutations": len(rollback_mutation_ids),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild,
        },
    }


class TestBatch106ReviewExecutionRollbackHistory:
    """Test review execution rollback history."""

    def test_rollback_history_appends(self, tmp_path: Path):
        """Confirm rollback history appends to JSONL file."""
        cfg = PipelineConfig(review_execution_rollback_history_enabled=True)
        result = _make_rollback_result("exec_001", "receipt_001", 2, 0, False, False, ["mut_001", "mut_002"], ["rb_mut_001", "rb_mut_002"], applied=True)

        history_result = append_review_execution_rollback_history(result, job_dir=tmp_path, config=cfg)

        assert history_result["history_record"] is not None
        history_path = tmp_path / "review_execution_rollback_history.jsonl"
        assert history_path.exists()

        lines = history_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["rollback_execution_id"] == "exec_001"
        assert record["source_execution_receipt_id"] == "receipt_001"
        assert record["rollback_targets_executed_count"] == 2
        assert record["rollback_applied"] is True

    def test_multiple_rollback_runs_preserved(self, tmp_path: Path):
        """Confirm multiple rollback runs are appended, not overwritten."""
        cfg = PipelineConfig(review_execution_rollback_history_enabled=True)

        result1 = _make_rollback_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"], ["rb_mut_001"], applied=True)
        append_review_execution_rollback_history(result1, job_dir=tmp_path, config=cfg)

        result2 = _make_rollback_result("exec_002", "receipt_002", 2, 1, True, True, ["mut_002", "mut_003"], ["rb_mut_002", "rb_mut_003"], applied=True)
        append_review_execution_rollback_history(result2, job_dir=tmp_path, config=cfg)

        history_path = tmp_path / "review_execution_rollback_history.jsonl"
        lines = history_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2

        r1 = json.loads(lines[0])
        r2 = json.loads(lines[1])
        assert r1["rollback_execution_id"] == "exec_001"
        assert r2["rollback_execution_id"] == "exec_002"
        assert r2["effective_export_changed"] is True
        assert r2["rebuild_triggered"] is True

    def test_deterministic_ordering(self, tmp_path: Path):
        """Confirm append order is deterministic."""
        cfg = PipelineConfig(review_execution_rollback_history_enabled=True)

        result1 = _make_rollback_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"], ["rb_mut_001"], applied=True)
        append_review_execution_rollback_history(result1, job_dir=tmp_path, config=cfg)

        result2 = _make_rollback_result("exec_002", "receipt_002", 2, 1, True, True, ["mut_002", "mut_003"], ["rb_mut_002", "rb_mut_003"], applied=True)
        append_review_execution_rollback_history(result2, job_dir=tmp_path, config=cfg)

        history_path = tmp_path / "review_execution_rollback_history.jsonl"
        lines = history_path.read_text(encoding="utf-8").strip().split("\n")

        ids = [json.loads(line)["rollback_execution_id"] for line in lines]
        assert ids == ["exec_001", "exec_002"]

    def test_disabled_mode_backward_compatibility(self, tmp_path: Path):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_rollback_history_enabled=False)
        result = _make_rollback_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"], ["rb_mut_001"], applied=True)

        history_result = append_review_execution_rollback_history(result, job_dir=tmp_path, config=cfg)

        assert len(history_result["blockers"]) > 0
        assert history_result["blockers"][0]["reason"] == "review_execution_rollback_history_disabled"
        assert history_result["history_record"] is None
