"""
Batch 102: Review Session Plan Builder Tests

Tests plan generation, reviewer grouping, safe batch groups, manual group
separation, conflict routing, deterministic priority, max actions cap,
artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_session_plan_builder import build_review_session_plans


def _make_action_recommendations(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_action_recommendations": entries, "summary_stats": {"total_recommendations": len(entries)}}


def _make_inbox(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"full_worklist": entries, "summary_stats": {}}


def _make_workload(reviewers: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_workloads": reviewers, "summary_stats": {"total_reviewers": len(reviewers)}}


class TestBatch102ReviewSessionPlanBuilder:
    """Test review session plan builder."""

    def test_session_plans_summary_generates(self):
        """Confirm session plans summary generates with expected structure."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "action_target": "batch_candidate",
            "safe_for_batch_execution": True, "requires_manual_confirmation": False,
            "recommended_session_action": "approve", "supporting_reasons": [],
            "blocking_reasons": [], "review_context": "fast_path",
            "recommendation_rationale": "High confidence.",
        }])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        assert len(result["review_session_plans"]) >= 1
        plan = result["review_session_plans"][0]
        assert "plan_id" in plan
        assert "reviewer_id" in plan
        assert "plan_type" in plan
        assert "safe_batch_action_groups" in plan
        assert "manual_review_groups" in plan

    def test_plans_grouped_by_reviewer(self):
        """Confirm plans are grouped by reviewer_id."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r2", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        reviewer_ids = [p["reviewer_id"] for p in result["review_session_plans"]]
        assert "r1" in reviewer_ids
        assert "r2" in reviewer_ids

    def test_safe_batch_groups_populated(self):
        """Confirm safe batch actions are grouped."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        plan = result["review_session_plans"][0]
        assert len(plan["safe_batch_action_groups"]) >= 1
        group = plan["safe_batch_action_groups"][0]
        assert "batch_action_name" in group
        assert group["safe_to_execute"] is True
        assert len(group["target_keys"]) == 2

    def test_manual_groups_separated_correctly(self):
        """Confirm manual-only items are separated from safe batch groups."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "request_second_review", "action_priority": "high", "action_target": "single_reel", "safe_for_batch_execution": False, "requires_manual_confirmation": True, "recommended_session_action": "request_second_review", "supporting_reasons": [], "blocking_reasons": [], "review_context": "manual_review", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        plan = result["review_session_plans"][0]
        assert plan["estimated_safe_batch_actions"] >= 1
        assert plan["estimated_manual_actions"] >= 1

    def test_conflict_items_routed_into_conflict_plan(self):
        """Confirm conflict escalations are grouped separately."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "escalate_conflict", "action_priority": "urgent", "action_target": "manual_resolution_only", "safe_for_batch_execution": False, "requires_manual_confirmation": True, "recommended_session_action": "manual_escalation", "supporting_reasons": [], "blocking_reasons": ["conflict"], "review_context": "conflict", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        plan = result["review_session_plans"][0]
        assert len(plan["escalation_groups"]) >= 1
        assert plan["plan_type"] == "conflict_resolution_session"

    def test_plan_priority_deterministic(self):
        """Confirm plan priority follows highest-priority recommendation."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "reject_reel", "action_priority": "high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "reject", "supporting_reasons": [], "blocking_reasons": [], "review_context": "low_confidence_cleanup", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        r1 = build_review_session_plans(recs, inbox, workload, config=cfg)
        r2 = build_review_session_plans(recs, inbox, workload, config=cfg)

        # Compare deterministic fields (plan_id uses uuid4).
        for p1, p2 in zip(r1["review_session_plans"], r2["review_session_plans"]):
            assert p1["reviewer_id"] == p2["reviewer_id"]
            assert p1["plan_type"] == p2["plan_type"]
            assert p1["plan_priority"] == p2["plan_priority"]
            assert p1["target_reel_keys"] == p2["target_reel_keys"]
            assert p1["estimated_total_actions"] == p2["estimated_total_actions"]

    def test_max_actions_per_plan_respected(self):
        """Confirm max_review_session_plan_actions cap is applied."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True, max_review_session_plan_actions=2)
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
            {"representative_candidate_key": "c", "representative_candidate_label": "Player c", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "action_target": "batch_candidate", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "supporting_reasons": [], "blocking_reasons": [], "review_context": "fast_path", "recommendation_rationale": ""},
        ])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        plan = result["review_session_plans"][0]
        assert plan["estimated_total_actions"] <= 2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_session_plans_summary.json written."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=True)
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "action_target": "batch_candidate",
            "safe_for_batch_execution": True, "requires_manual_confirmation": False,
            "recommended_session_action": "approve", "supporting_reasons": [],
            "blocking_reasons": [], "review_context": "fast_path",
            "recommendation_rationale": "",
        }])
        inbox = _make_inbox([])
        workload = _make_workload([])

        result = build_review_session_plans(recs, inbox, workload, config=cfg)

        from football_pipeline.io import write_review_session_plans_summary
        write_review_session_plans_summary(tmp_path / "review_session_plans_summary.json", result)

        data = json.loads((tmp_path / "review_session_plans_summary.json").read_text(encoding="utf-8"))
        assert "review_session_plans" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_session_plan_builder_enabled=False)
        result = build_review_session_plans({}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_session_plan_builder_disabled"
        assert result["review_session_plans"] == []
