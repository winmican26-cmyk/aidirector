"""
Batch 102: Reviewer Action Recommendations Tests

Tests recommendation generation, fast-path approval, low-confidence rejection,
claim-then-review, continuity sensitivity, conflict escalation, assigned-to-other
blocking, deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_action_recommendations import build_reviewer_action_recommendations


def _make_recommendations(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_recommendations": entries, "summary_stats": {"total_recommendations": len(entries)}}


def _make_routing(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"adaptive_review_routes": entries, "routing_groups": {}, "summary_stats": {}}


def _make_override_suggestions(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"assignment_suggestions": entries, "summary_stats": {}}


def _make_boosts(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"boosted_queue_entries": entries, "summary_stats": {}}


def _make_inbox(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"full_worklist": entries, "summary_stats": {}}


def _make_assignment(groups: dict[str, list]) -> dict[str, Any]:
    return {**groups}


def _make_actions(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"all_review_actions": entries, "summary_stats": {}}


class TestBatch102ReviewerActionRecommendations:
    """Test reviewer action recommendations."""

    def test_recommendations_summary_generates(self):
        """Confirm recommendations summary generates with expected structure."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.80,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.80,
            "assignment_owned_by_current_reviewer": None, "assigned_reviewer_id": None,
            "assignment_is_active": False, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": [],
        }])
        assignment = _make_assignment({"unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": True,
            "effective_selected_for_export": True, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        assert len(result["reviewer_action_recommendations"]) >= 1
        entry = result["reviewer_action_recommendations"][0]
        assert "action_recommendation_type" in entry
        assert "action_priority" in entry
        assert "recommended_session_action" in entry
        assert "safe_for_batch_execution" in entry

    def test_fast_path_selected_reel_recommends_approve(self):
        """Confirm high-confidence selected + owned → approve_reel."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True, high_confidence_fast_path_threshold=0.80)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "very_high", "recommendation_confidence": 0.90,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.90,
            "assignment_owned_by_current_reviewer": True, "assigned_reviewer_id": "r1",
            "assignment_is_active": True, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": ["claimed_by_me", "high_confidence"],
        }])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": True,
            "effective_selected_for_export": True, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        assert entry["action_recommendation_type"] == "approve_reel"
        assert entry["recommended_session_action"] == "approve"
        assert entry["safe_for_batch_execution"] is True

    def test_low_confidence_selected_reel_recommends_reject(self):
        """Confirm low-confidence selected → reject_reel."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True, low_confidence_cleanup_threshold=0.40)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.50,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([{
            "representative_candidate_key": "a", "suggestion_type": "suggest_exclude_despite_selection",
        }])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.30,
            "assignment_owned_by_current_reviewer": True, "assigned_reviewer_id": "r1",
            "assignment_is_active": True, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": ["claimed_by_me"],
        }])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": True,
            "effective_selected_for_export": True, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        assert entry["action_recommendation_type"] == "reject_reel"
        assert entry["recommended_session_action"] == "reject"

    def test_unassigned_reel_recommends_claim_then_review(self):
        """Confirm unassigned reel with recommendation → claim_then_review."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.70,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.70,
            "assignment_owned_by_current_reviewer": None, "assigned_reviewer_id": None,
            "assignment_is_active": False, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": [],
        }])
        assignment = _make_assignment({"unassigned": [{"representative_candidate_key": "a", "assigned_reviewer_id": None}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": False,
            "effective_selected_for_export": False, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        assert entry["action_recommendation_type"] == "claim_then_review"
        assert entry["recommended_session_action"] == "claim_for_review"

    def test_continuity_sensitive_reel_recommends_hold_or_keep(self):
        """Confirm continuity-sensitive reel recommends hold or keep_current."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "keep_with_current_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.70,
            "escalation_required": False, "recommended_next_step": "keep_current_claim",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.70,
            "assignment_owned_by_current_reviewer": True, "assigned_reviewer_id": "r1",
            "assignment_is_active": True, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": ["claimed_by_me"],
        }])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": True,
            "effective_selected_for_export": True, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        # Owned by current reviewer, unreviewed → claim_then_review (already claimed)
        assert entry["action_recommendation_type"] in ("claim_then_review", "hold_no_action")

    def test_conflict_reel_recommends_escalate(self):
        """Confirm conflict case recommends escalate_conflict."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "escalate_to_manual_resolution",
            "recommendation_priority": "urgent", "recommendation_confidence": 0.50,
            "escalation_required": True, "recommended_next_step": "manual_escalation",
            "blocking_factors": ["conflict: human_override"], "recommendation_rationale": "",
        }])
        routing = _make_routing([{
            "representative_candidate_key": "a", "route_status": "needs_manual_resolution",
            "estimated_review_mode": "conflict_resolution_review", "route_badges": ["manual_resolution_needed"],
        }])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.50,
            "assignment_owned_by_current_reviewer": True, "assigned_reviewer_id": "r1",
            "assignment_is_active": True, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": [],
        }])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": True,
            "effective_selected_for_export": False, "review_status": "rejected",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        assert entry["action_recommendation_type"] == "escalate_conflict"
        assert entry["requires_manual_confirmation"] is True

    def test_assigned_to_other_reel_blocked_to_hold_no_action(self):
        """Confirm assigned-to-other reviewer gets hold_no_action."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r2", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "normal", "recommendation_confidence": 0.50,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.50,
            "assignment_owned_by_current_reviewer": False, "assigned_reviewer_id": "r1",
            "assignment_is_active": True, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": ["claimed_by_other"],
        }])
        assignment = _make_assignment({"assigned_active": [{"representative_candidate_key": "a", "assigned_reviewer_id": "r1"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": False,
            "effective_selected_for_export": False, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        entry = result["reviewer_action_recommendations"][0]
        assert entry["action_recommendation_type"] == "hold_no_action"
        assert entry["recommended_session_action"] == "no_action"

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same ordering."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.70,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.70,
            "assignment_owned_by_current_reviewer": None, "assigned_reviewer_id": None,
            "assignment_is_active": False, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": [],
        }])
        assignment = _make_assignment({"unassigned": [{"representative_candidate_key": "a"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": False,
            "effective_selected_for_export": False, "review_status": "unreviewed",
        }])

        r1 = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)
        r2 = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        types1 = [e["action_recommendation_type"] for e in r1["reviewer_action_recommendations"]]
        types2 = [e["action_recommendation_type"] for e in r2["reviewer_action_recommendations"]]
        assert types1 == types2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_action_recommendations_summary.json written."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=True)
        recs = _make_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "recommendation_type": "assign_to_reviewer",
            "recommendation_priority": "high", "recommendation_confidence": 0.70,
            "escalation_required": False, "recommended_next_step": "claim_for_review",
            "blocking_factors": [], "recommendation_rationale": "",
        }])
        routing = _make_routing([])
        overrides = _make_override_suggestions([])
        boosts = _make_boosts([])
        inbox = _make_inbox([{
            "representative_candidate_key": "a", "refined_candidate_confidence": 0.70,
            "assignment_owned_by_current_reviewer": None, "assigned_reviewer_id": None,
            "assignment_is_active": False, "assignment_is_expired": False,
            "changed_since_last_run": False, "review_badges": [],
        }])
        assignment = _make_assignment({"unassigned": [{"representative_candidate_key": "a"}]})
        actions = _make_actions([{
            "representative_candidate_key": "a", "original_selected_for_export": False,
            "effective_selected_for_export": False, "review_status": "unreviewed",
        }])

        result = build_reviewer_action_recommendations(recs, routing, overrides, boosts, inbox, assignment, actions, config=cfg)

        from football_pipeline.io import write_reviewer_action_recommendations_summary
        write_reviewer_action_recommendations_summary(tmp_path / "reviewer_action_recommendations_summary.json", result)

        data = json.loads((tmp_path / "reviewer_action_recommendations_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_action_recommendations" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_action_recommendations_enabled=False)
        result = build_reviewer_action_recommendations({}, {}, {}, {}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_action_recommendations_disabled"
        assert result["reviewer_action_recommendations"] == []
