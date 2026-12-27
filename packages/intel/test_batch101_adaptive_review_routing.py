"""
Batch 101: Adaptive Review Routing Tests

Tests routing generation, grouping, fast-path assignment, conflict resolution,
blocked routes, route badges, deterministic ordering, max routes cap, artifact
writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.adaptive_review_routing import build_adaptive_review_routing


def _make_recommendations(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_recommendations": entries, "summary_stats": {"total_recommendations": len(entries)}}


def _make_fit_matrix(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_fit_matrix": entries, "summary_stats": {"total_entries": len(entries)}}


def _make_workload(reviewers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_workloads": reviewers, "summary_stats": {"total_reviewers": len(reviewers)}}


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
            "selected_for_export": False,
            "effective_selected_for_export": False,
            "confidence": 0.70,
            "rank": 1,
            "rationale": "",
        })
    return {"all_queue_entries": entries}


class TestBatch101AdaptiveReviewRouting:
    """Test adaptive review routing."""

    def test_routing_summary_generates(self):
        """Confirm routing summary generates with expected structure."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.80, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": "fit_score=0.80"},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        assert len(result["adaptive_review_routes"]) >= 1
        entry = result["adaptive_review_routes"][0]
        assert "route_status" in entry
        assert "estimated_review_mode" in entry
        assert "route_badges" in entry

    def test_routes_grouped_correctly(self):
        """Confirm routes are grouped into correct routing groups."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.80, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommendation_type": "escalate_to_manual_resolution", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "urgent", "recommendation_confidence": 0.50, "escalation_required": True, "recommended_next_step": "manual_escalation", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a", "b"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        groups = result["routing_groups"]
        assert any(e["representative_candidate_key"] == "a" for e in groups["ready_now"])
        assert any(e["representative_candidate_key"] == "b" for e in groups["escalations"])

    def test_fast_path_route_assigned_for_clean_high_confidence_case(self):
        """Confirm high-confidence clean case gets fast_path_review mode."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "very_high", "recommendation_confidence": 0.90, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        route = result["adaptive_review_routes"][0]
        assert route["estimated_review_mode"] == "fast_path_review"

    def test_conflict_resolution_route_assigned_when_needed(self):
        """Confirm escalation case gets conflict_resolution_review mode."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "escalate_to_manual_resolution", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "urgent", "recommendation_confidence": 0.50, "escalation_required": True, "recommended_next_step": "manual_escalation", "blocking_factors": ["conflict: human_override"], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        route = result["adaptive_review_routes"][0]
        assert route["estimated_review_mode"] == "conflict_resolution_review"

    def test_blocked_route_appears_when_no_valid_reviewer(self):
        """Confirm no-valid-reviewer case produces routing_blocked status."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "no_valid_reviewer_found", "recommended_reviewer_id": None, "recommended_backup_reviewer_id": None, "recommendation_priority": "normal", "recommendation_confidence": 0.0, "escalation_required": True, "recommended_next_step": "wait_for_claim_expiry", "blocking_factors": ["hard_block: insufficient_reviewer_data"], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        route = result["adaptive_review_routes"][0]
        assert route["route_status"] == "routing_blocked"
        assert route["estimated_review_mode"] == "senior_review"

    def test_route_badges_populated(self):
        """Confirm route badges are assigned based on conditions."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.90, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommendation_type": "escalate_to_manual_resolution", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "urgent", "recommendation_confidence": 0.50, "escalation_required": True, "recommended_next_step": "manual_escalation", "blocking_factors": ["conflict: test"], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a", "b"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        routes = {r["representative_candidate_key"]: r for r in result["adaptive_review_routes"]}
        # High confidence clean case.
        assert "high_confidence_fast_path" in routes["a"]["route_badges"]
        # Escalation case.
        assert "manual_resolution_needed" in routes["b"]["route_badges"]

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same route ordering."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.80, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        r1 = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)
        r2 = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        assert r1["adaptive_review_routes"] == r2["adaptive_review_routes"]

    def test_max_routes_respected(self):
        """Confirm max_adaptive_review_routes_per_run cap is applied."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True, max_adaptive_review_routes_per_run=1)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.80, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r2", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.70, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a", "b"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        assert len(result["adaptive_review_routes"]) <= 1

    def test_artifact_written(self, tmp_path: Path):
        """Confirm adaptive_review_routing_summary.json written."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=True)
        recs = _make_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommendation_type": "assign_to_reviewer", "recommended_reviewer_id": "r1", "recommended_backup_reviewer_id": None, "recommendation_priority": "high", "recommendation_confidence": 0.80, "escalation_required": False, "recommended_next_step": "claim_for_review", "blocking_factors": [], "supporting_factors": [], "recommendation_rationale": ""},
        ])
        fit = _make_fit_matrix([])
        workload = _make_workload([])
        queue = _make_queue(["a"])

        result = build_adaptive_review_routing(recs, fit, workload, queue, config=cfg)

        from football_pipeline.io import write_adaptive_review_routing_summary
        write_adaptive_review_routing_summary(tmp_path / "adaptive_review_routing_summary.json", result)

        data = json.loads((tmp_path / "adaptive_review_routing_summary.json").read_text(encoding="utf-8"))
        assert "adaptive_review_routes" in data
        assert "routing_groups" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(adaptive_review_routing_enabled=False)
        result = build_adaptive_review_routing({}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "adaptive_review_routing_disabled"
        assert result["adaptive_review_routes"] == []
