"""
Batch 105: Review Execution History Tests

Tests append-only history, multiple executions preserved, deterministic ordering,
and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_execution_history import append_review_execution_history


def _make_execution_result(execution_id: str, receipt_id: str, executed_count: int, blocked_count: int, effective_changed: bool, rebuild: bool, mutation_ids: list[str]) -> dict[str, Any]:
    return {
        "receipt_execution_result": {
            "execution_id": execution_id,
            "execution_receipt_id": receipt_id,
            "reviewer_id": "r1",
            "actions_requested": executed_count,
            "actions_executed": [{"planned_action_id": f"pa_{i}"} for i in range(executed_count)],
            "actions_skipped": [],
            "actions_blocked": [{"planned_action_id": f"pb_{i}"} for i in range(blocked_count)],
            "mutation_records": [{"mutation_id": mid} for mid in mutation_ids],
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild,
            "reviewed_export_summary_path": None,
            "execution_rationale": "Test execution.",
        },
        "blockers": [],
        "summary_stats": {
            "total_requested": executed_count,
            "total_executed": executed_count,
            "total_blocked": blocked_count,
            "total_mutations": len(mutation_ids),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild,
        },
    }


class TestBatch105ReviewExecutionHistory:
    """Test review execution history."""

    def test_history_appends(self, tmp_path: Path):
        """Confirm history appends to JSONL file."""
        cfg = PipelineConfig(review_execution_history_enabled=True)
        result = _make_execution_result("exec_001", "receipt_001", 2, 0, False, False, ["mut_001", "mut_002"])

        history_result = append_review_execution_history(result, job_dir=tmp_path, config=cfg)

        assert history_result["history_record"] is not None
        history_path = tmp_path / "review_execution_history.jsonl"
        assert history_path.exists()

        lines = history_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["execution_id"] == "exec_001"
        assert record["execution_receipt_id"] == "receipt_001"
        assert record["actions_executed_count"] == 2

    def test_multiple_executions_preserved(self, tmp_path: Path):
        """Confirm multiple executions are appended, not overwritten."""
        cfg = PipelineConfig(review_execution_history_enabled=True, execution_history_append_only=True)

        result1 = _make_execution_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"])
        append_review_execution_history(result1, job_dir=tmp_path, config=cfg)

        result2 = _make_execution_result("exec_002", "receipt_002", 2, 1, True, True, ["mut_002", "mut_003"])
        append_review_execution_history(result2, job_dir=tmp_path, config=cfg)

        history_path = tmp_path / "review_execution_history.jsonl"
        lines = history_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2

        r1 = json.loads(lines[0])
        r2 = json.loads(lines[1])
        assert r1["execution_id"] == "exec_001"
        assert r2["execution_id"] == "exec_002"
        assert r2["effective_export_changed"] is True
        assert r2["rebuild_triggered"] is True

    def test_deterministic_ordering(self, tmp_path: Path):
        """Confirm append order is deterministic."""
        cfg = PipelineConfig(review_execution_history_enabled=True)

        result1 = _make_execution_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"])
        append_review_execution_history(result1, job_dir=tmp_path, config=cfg)

        result2 = _make_execution_result("exec_002", "receipt_002", 2, 1, True, True, ["mut_002", "mut_003"])
        append_review_execution_history(result2, job_dir=tmp_path, config=cfg)

        history_path = tmp_path / "review_execution_history.jsonl"
        lines = history_path.read_text(encoding="utf-8").strip().split("\n")

        # First append should be exec_001, second should be exec_002.
        ids = [json.loads(line)["execution_id"] for line in lines]
        assert ids == ["exec_001", "exec_002"]

    def test_disabled_mode_backward_compatibility(self, tmp_path: Path):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_execution_history_enabled=False)
        result = _make_execution_result("exec_001", "receipt_001", 1, 0, False, False, ["mut_001"])

        history_result = append_review_execution_history(result, job_dir=tmp_path, config=cfg)

        assert len(history_result["blockers"]) > 0
        assert history_result["blockers"][0]["reason"] == "review_execution_history_disabled"
        assert history_result["history_record"] is None
