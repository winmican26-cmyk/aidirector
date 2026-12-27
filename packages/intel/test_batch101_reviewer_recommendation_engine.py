"""
Batch 101: Reviewer Recommendation Engine Tests

Tests recommendation generation, unassigned reel assignment, continuity
sensitivity, conflict escalation, backup reviewer, no-valid-reviewer case,
deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_recommendation_engine import build_reviewer_recommendations


def _make_fit_matrix(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_fit_matrix": entries, "summary_stats": {"total_entries": len(entries)}}


def _make_assignment(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return {**groups}


def _make_conflicts(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"conflict_entries": entries, "summary_stats": {}}


def _make_boosts(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"boosted_queue_entries": entries, "summary_stats": {}}


def _make_override_suggestions(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"assignment_suggestions": entries, "summary_stats": {}}


class TestBatch101ReviewerRecommendationEngine:
    """Test reviewer recommendation engine."""

    def test_recommendation_summary_generates(self):
        """Confirm recommendation summary generates with expected structure."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        assert len(result["reviewer_recommendations"]) >= 1
        entry = result["reviewer_recommendations"][0]
        assert "recommended_reviewer_id" in entry
        assert "recommendation_type" in entry
        assert "recommendation_confidence" in entry

    def test_unassigned_reel_assigned_to_best_fit_reviewer(self):
        """Confirm unassigned reel gets assigned to highest-fit reviewer."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r2", "fit_score": 0.50, "fit_band": "moderate", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        rec = result["reviewer_recommendations"][0]
        assert rec["recommended_reviewer_id"] == "r1"
        assert rec["recommendation_type"] == "assign_to_reviewer"
        assert rec["recommended_backup_reviewer_id"] == "r2"

    def test_continuity_sensitive_reel_kept_with_current_reviewer(self):
        """Confirm continuity-sensitive reel prefers current owner."""
        cfg = PipelineConfig(
            reviewer_recommendation_engine_enabled=True,
            prefer_current_reviewer_for_overridden_reels=True,
        )
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "keep_with_current_reviewer", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1", "assignment_status": "assigned_active"}], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": []})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        rec = result["reviewer_recommendations"][0]
        assert rec["recommendation_type"] == "keep_with_current_reviewer"
        assert rec["recommended_reviewer_id"] == "r1"

    def test_conflict_case_escapes(self):
        """Confirm conflict case escalates instead of assigning."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.70, "fit_band": "good", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1", "assignment_status": "assigned_active"}], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": []})
        conflicts = _make_conflicts([{"representative_candidate_key": "a", "conflict_type": "human_override_vs_machine_selection", "conflict_severity": "high"}])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        rec = result["reviewer_recommendations"][0]
        assert rec["escalation_required"] is True
        assert rec["recommendation_type"] == "escalate_to_manual_resolution"

    def test_backup_reviewer_populated_when_available(self):
        """Confirm backup reviewer is set when second-best fit exists."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r2", "fit_score": 0.60, "fit_band": "good", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        rec = result["reviewer_recommendations"][0]
        assert rec["recommended_backup_reviewer_id"] == "r2"

    def test_no_valid_reviewer_case_handled(self):
        """Confirm hard-blocked case produces no_valid_reviewer_found."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.10, "fit_band": "avoid", "recommended_action": "avoid_assignment", "hard_blocked": True, "hard_block_reason": "insufficient_reviewer_data"},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        rec = result["reviewer_recommendations"][0]
        assert rec["recommendation_type"] == "no_valid_reviewer_found"

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same recommendation ordering."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        r1 = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)
        r2 = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        keys1 = [e["representative_candidate_key"] for e in r1["reviewer_recommendations"]]
        keys2 = [e["representative_candidate_key"] for e in r2["reviewer_recommendations"]]
        assert keys1 == keys2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_recommendation_summary.json written."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=True)
        fit = _make_fit_matrix([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "reviewer_id": "r1", "fit_score": 0.80, "fit_band": "excellent", "recommended_action": "assign", "hard_blocked": False, "hard_block_reason": None},
        ])
        assignment = _make_assignment({"assigned_active": [], "assigned_released": [], "assigned_expired": [], "assigned_overridden": [], "unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None, "assignment_status": "unassigned"}]})
        conflicts = _make_conflicts([])
        boosts = _make_boosts([])
        overrides = _make_override_suggestions([])

        result = build_reviewer_recommendations(fit, assignment, conflicts, boosts, overrides, config=cfg)

        from football_pipeline.io import write_reviewer_recommendation_summary
        write_reviewer_recommendation_summary(tmp_path / "reviewer_recommendation_summary.json", result)

        data = json.loads((tmp_path / "reviewer_recommendation_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_recommendations" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_recommendation_engine_enabled=False)
        result = build_reviewer_recommendations({}, {}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_recommendation_engine_disabled"
        assert result["reviewer_recommendations"] == []
