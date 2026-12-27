"""
Batch 99: Review Assignment Suggestions Tests

Tests deterministic assignment suggestions for:
- unowned reel assignment to least-loaded reviewer
- expired claim reassignment
- overloaded reviewer reassignment
- continuity-sensitive keep-with-current-reviewer
- conflict escalation instead of reassignment
- deterministic ordering
- artifact writing
- disabled mode
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_assignment_suggestions import build_review_assignment_suggestions
from football_pipeline.review_actions import build_review_actions_summary
from football_pipeline.review_queue import build_review_queue
from football_pipeline.review_assignment import apply_assignment_action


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


def _make_queue(keys: list[str], config: PipelineConfig, status_map: dict[str, str] | None = None, changed_map: dict[str, bool] | None = None, priority_map: dict[str, str] | None = None, selected_map: dict[str, bool] | None = None, effective_map: dict[str, bool] | None = None, delta_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    entries = []
    for key in keys:
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_state": (status_map or {}).get(key, "unreviewed"),
            "queue_priority": (priority_map or {}).get(key, "review_needed"),
            "changed_since_last_run": (changed_map or {}).get(key, False),
            "delta_reasons": (delta_map or {}).get(key, []),
            "selected_for_export": (selected_map or {}).get(key, key == "a"),
            "effective_selected_for_export": (effective_map or {}).get(key, key == "a"),
            "confidence": 0.70,
            "rank": 1,
            "rationale": "",
        })
    return {"all_queue_entries": entries}


def _make_assignment_summary(keys: list[str], assigned_map: dict[str, str | None] = None, status_map: dict[str, str] = None, active_map: dict[str, bool] = None, expired_map: dict[str, bool] = None) -> dict[str, Any]:
    groups = {"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": []}
    for key in keys:
        assigned = (assigned_map or {}).get(key)
        status = (status_map or {}).get(key, "unassigned")
        is_active = (active_map or {}).get(key, False)
        is_expired = (expired_map or {}).get(key, False)
        rec = {
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "assigned_reviewer_id": assigned,
            "assignment_status": status,
            "assignment_is_active": is_active,
            "assignment_is_expired": is_expired,
        }
        if status == "assigned_active":
            groups["assigned_active"].append(rec)
        elif status == "assigned_released":
            groups["assigned_released"].append(rec)
        elif status == "assigned_expired":
            groups["assigned_expired"].append(rec)
        elif status == "assigned_overridden":
            groups["assigned_overridden"].append(rec)
        else:
            groups["unassigned"].append(rec)
    return groups


def _make_workload(reviewers: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "reviewer_workloads": reviewers,
        "summary_stats": {"total_reviewers": len(reviewers)},
        "blockers": [],
    }


class TestBatch99ReviewAssignmentSuggestions:
    """Test review assignment suggestion generation."""

    def test_unowned_reel_assigned_to_least_loaded_reviewer(self):
        """Confirm unassigned reel with review_needed gets assigned to least-loaded."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=True)
        queue = _make_queue(["a"], config=cfg, priority_map={"a": "review_needed"})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": None}, status_map={"a": "unassigned"})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 10, "workload_band": "high"},
            {"reviewer_id": "r2", "workload_score": 2, "workload_band": "low"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        assert len(result["assignment_suggestions"]) >= 1
        sugg = [s for s in result["assignment_suggestions"] if s["representative_candidate_key"] == "a"][0]
        assert sugg["suggestion_type"] == "assign_unowned_reel"
        assert sugg["suggested_reviewer_id"] == "r2"  # Least loaded.

    def test_expired_claim_suggests_reassignment(self):
        """Confirm expired claim triggers reassign_expired_claim suggestion."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=True)
        queue = _make_queue(["a"], config=cfg, priority_map={"a": "expired_claim_review_needed"})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": "r1"}, status_map={"a": "assigned_active"}, active_map={"a": True}, expired_map={"a": True})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 10, "workload_band": "high"},
            {"reviewer_id": "r2", "workload_score": 2, "workload_band": "low"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        sugg = [s for s in result["assignment_suggestions"] if s["representative_candidate_key"] == "a"][0]
        assert sugg["suggestion_type"] == "reassign_expired_claim"
        assert sugg["suggested_reviewer_id"] == "r2"

    def test_overloaded_reviewer_causes_reassignment_suggestion(self):
        """Confirm very_high workload band triggers reassign_from_overloaded_reviewer."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=True)
        queue = _make_queue(["a"], config=cfg, priority_map={"a": "claimed_by_me_review_needed"})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": "r1"}, status_map={"a": "assigned_active"}, active_map={"a": True})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 25, "workload_band": "very_high"},
            {"reviewer_id": "r2", "workload_score": 1, "workload_band": "low"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        sugg = [s for s in result["assignment_suggestions"] if s["representative_candidate_key"] == "a"][0]
        assert sugg["suggestion_type"] == "reassign_from_overloaded_reviewer"
        assert sugg["suggested_reviewer_id"] == "r2"

    def test_overridden_pinned_reel_prefers_continuity(self):
        """Confirm continuity-sensitive reels get keep_with_current_reviewer."""
        cfg = PipelineConfig(
            review_assignment_suggestions_enabled=True,
            prefer_reviewer_continuity_for_overridden_reels=True,
        )
        queue = _make_queue(["a"], config=cfg, status_map={"a": "overridden_for_export"}, priority_map={"a": "review_overridden"})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": "r1"}, status_map={"a": "assigned_active"}, active_map={"a": True})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 10, "workload_band": "high"},
            {"reviewer_id": "r2", "workload_score": 1, "workload_band": "low"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        sugg = [s for s in result["assignment_suggestions"] if s["representative_candidate_key"] == "a"][0]
        assert sugg["suggestion_type"] == "keep_with_current_reviewer"
        assert sugg["suggested_reviewer_id"] == "r1"

    def test_conflict_case_escapes_instead_of_reassigning(self):
        """Confirm active claim + material change + override escalates instead of reassigning."""
        cfg = PipelineConfig(
            review_assignment_suggestions_enabled=True,
            prefer_reviewer_continuity_for_overridden_reels=True,
        )
        queue = _make_queue(["a"], config=cfg, status_map={"a": "overridden_for_export"}, priority_map={"a": "material_change"}, changed_map={"a": True}, delta_map={"a": ["machine_decision_changed"]})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": "r1"}, status_map={"a": "assigned_active"}, active_map={"a": True})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 10, "workload_band": "high"},
            {"reviewer_id": "r2", "workload_score": 1, "workload_band": "low"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        sugg = [s for s in result["assignment_suggestions"] if s["representative_candidate_key"] == "a"][0]
        assert sugg["suggestion_type"] == "escalate_conflict_for_manual_resolution"
        assert sugg["suggested_reviewer_id"] is None

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same suggestion ordering."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=True)
        queue = _make_queue(["a", "b"], config=cfg, priority_map={"a": "review_needed", "b": "review_needed"})
        assignment = _make_assignment_summary(["a", "b"], assigned_map={"a": None, "b": None}, status_map={"a": "unassigned", "b": "unassigned"})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"},
            {"reviewer_id": "r2", "workload_score": 2, "workload_band": "low"},
        ])

        r1 = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)
        r2 = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        keys1 = [s["representative_candidate_key"] for s in r1["assignment_suggestions"]]
        keys2 = [s["representative_candidate_key"] for s in r2["assignment_suggestions"]]
        assert keys1 == keys2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_assignment_suggestions_summary.json written correctly."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=True)
        queue = _make_queue(["a"], config=cfg, priority_map={"a": "review_needed"})
        assignment = _make_assignment_summary(["a"], assigned_map={"a": None}, status_map={"a": "unassigned"})
        workload = _make_workload([
            {"reviewer_id": "r1", "workload_score": 5, "workload_band": "medium"},
        ])

        result = build_review_assignment_suggestions(queue, assignment, workload, config=cfg)

        from football_pipeline.io import write_review_assignment_suggestions_summary
        write_review_assignment_suggestions_summary(tmp_path / "review_assignment_suggestions_summary.json", result)

        data = json.loads((tmp_path / "review_assignment_suggestions_summary.json").read_text(encoding="utf-8"))
        assert "assignment_suggestions" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_assignment_suggestions_enabled=False)
        result = build_review_assignment_suggestions({}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_assignment_suggestions_disabled"
        assert result["assignment_suggestions"] == []
