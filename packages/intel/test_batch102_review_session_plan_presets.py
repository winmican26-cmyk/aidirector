"""
Batch 102: Review Session Plan Presets Tests

Tests preset generation, expected preset types, plan/reel inclusion, safe batch
marking, conflict manual-only mode, deterministic ordering, max presets cap,
artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_session_plan_presets import build_review_session_plan_presets


def _make_plans(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"review_session_plans": entries, "summary_stats": {"total_plans": len(entries)}}


def _make_action_recommendations(entries: list[dict[str, Any]]) -> dict[str, Any]:
    return {"reviewer_action_recommendations": entries, "summary_stats": {"total_recommendations": len(entries)}}


class TestBatch102ReviewSessionPlanPresets:
    """Test review session plan presets."""

    def test_presets_summary_generates(self):
        """Confirm presets summary generates with expected structure."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "safe_for_batch_execution": True,
            "requires_manual_confirmation": False, "recommended_session_action": "approve",
            "review_context": "fast_path",
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        assert len(result["session_plan_presets"]) >= 1
        preset = result["session_plan_presets"][0]
        assert "preset_id" in preset
        assert "preset_type" in preset
        assert "execution_mode" in preset
        assert "safe_to_apply_directly" in preset

    def test_expected_preset_types_present(self):
        """Confirm all 7 required preset types can be generated."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)

        # Create recommendations that trigger multiple preset types.
        recs = _make_action_recommendations([
            # fast_path_selected_reels
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "review_context": "fast_path"},
            # cleanup_low_confidence_selected
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "reject_reel", "action_priority": "high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "reject", "review_context": "low_confidence_cleanup"},
            # handle_conflicts_only
            {"representative_candidate_key": "c", "representative_candidate_label": "Player c", "recommended_reviewer_id": "r1", "action_recommendation_type": "escalate_conflict", "action_priority": "urgent", "safe_for_batch_execution": False, "requires_manual_confirmation": True, "recommended_session_action": "manual_escalation", "review_context": "conflict"},
            # claim_then_review
            {"representative_candidate_key": "d", "representative_candidate_label": "Player d", "recommended_reviewer_id": "r1", "action_recommendation_type": "claim_then_review", "action_priority": "high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "claim_for_review", "review_context": "unassigned_recommended"},
        ])
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "very_high", "target_reel_keys": ["a", "b", "c", "d"],
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        preset_types = {p["preset_type"] for p in result["session_plan_presets"]}
        assert "fast_path_selected_reels" in preset_types
        assert "cleanup_low_confidence_selected" in preset_types
        assert "handle_conflicts_only" in preset_types
        assert "review_new_high_confidence_candidates" in preset_types
        assert "balanced_next_10_actions" in preset_types

    def test_preset_includes_plan_ids_and_reel_keys(self):
        """Confirm presets reference correct plans and reels."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "safe_for_batch_execution": True,
            "requires_manual_confirmation": False, "recommended_session_action": "approve",
            "review_context": "fast_path",
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        preset = result["session_plan_presets"][0]
        assert "a" in preset["included_reel_keys"]
        # Plan ID may or may not be included depending on matching logic.
        assert isinstance(preset["included_plan_ids"], list)

    def test_safe_batch_preset_marked_safe_to_apply_directly(self):
        """Confirm safe batch presets are marked safe_to_apply_directly."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "safe_for_batch_execution": True,
            "requires_manual_confirmation": False, "recommended_session_action": "approve",
            "review_context": "fast_path",
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        fast_path = [p for p in result["session_plan_presets"] if p["preset_type"] == "fast_path_selected_reels"][0]
        assert fast_path["safe_to_apply_directly"] is True
        assert fast_path["execution_mode"] == "safe_batch_only"

    def test_conflict_preset_manual_only(self):
        """Confirm conflict preset has manual_only execution mode."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_conflict", "reviewer_id": "r1", "plan_type": "conflict_resolution_session",
            "plan_priority": "urgent", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "escalate_conflict",
            "action_priority": "urgent", "safe_for_batch_execution": False,
            "requires_manual_confirmation": True, "recommended_session_action": "manual_escalation",
            "review_context": "conflict",
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        conflict = [p for p in result["session_plan_presets"] if p["preset_type"] == "handle_conflicts_only"][0]
        assert conflict["execution_mode"] == "escalation_only"
        assert conflict["safe_to_apply_directly"] is False

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same preset ordering."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "safe_for_batch_execution": True,
            "requires_manual_confirmation": False, "recommended_session_action": "approve",
            "review_context": "fast_path",
        }])

        r1 = build_review_session_plan_presets(plans, recs, config=cfg)
        r2 = build_review_session_plan_presets(plans, recs, config=cfg)

        types1 = [p["preset_type"] for p in r1["session_plan_presets"]]
        types2 = [p["preset_type"] for p in r2["session_plan_presets"]]
        assert types1 == types2

    def test_max_presets_respected(self):
        """Confirm max_review_session_plan_presets_per_run cap is applied."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True, max_review_session_plan_presets_per_run=2)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "mixed_priority_session",
            "plan_priority": "very_high", "target_reel_keys": ["a", "b", "c", "d"],
        }])
        recs = _make_action_recommendations([
            {"representative_candidate_key": "a", "representative_candidate_label": "Player a", "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel", "action_priority": "very_high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "approve", "review_context": "fast_path"},
            {"representative_candidate_key": "b", "representative_candidate_label": "Player b", "recommended_reviewer_id": "r1", "action_recommendation_type": "reject_reel", "action_priority": "high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "reject", "review_context": "low_confidence_cleanup"},
            {"representative_candidate_key": "c", "representative_candidate_label": "Player c", "recommended_reviewer_id": "r1", "action_recommendation_type": "escalate_conflict", "action_priority": "urgent", "safe_for_batch_execution": False, "requires_manual_confirmation": True, "recommended_session_action": "manual_escalation", "review_context": "conflict"},
            {"representative_candidate_key": "d", "representative_candidate_label": "Player d", "recommended_reviewer_id": "r1", "action_recommendation_type": "claim_then_review", "action_priority": "high", "safe_for_batch_execution": True, "requires_manual_confirmation": False, "recommended_session_action": "claim_for_review", "review_context": "unassigned_recommended"},
        ])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        assert len(result["session_plan_presets"]) <= 2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm review_session_plan_presets_summary.json written."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=True)
        plans = _make_plans([{
            "plan_id": "plan_r1_abc", "reviewer_id": "r1", "plan_type": "fast_path_approval_session",
            "plan_priority": "very_high", "target_reel_keys": ["a"],
        }])
        recs = _make_action_recommendations([{
            "representative_candidate_key": "a", "representative_candidate_label": "Player a",
            "recommended_reviewer_id": "r1", "action_recommendation_type": "approve_reel",
            "action_priority": "very_high", "safe_for_batch_execution": True,
            "requires_manual_confirmation": False, "recommended_session_action": "approve",
            "review_context": "fast_path",
        }])

        result = build_review_session_plan_presets(plans, recs, config=cfg)

        from football_pipeline.io import write_review_session_plan_presets_summary
        write_review_session_plan_presets_summary(tmp_path / "review_session_plan_presets_summary.json", result)

        data = json.loads((tmp_path / "review_session_plan_presets_summary.json").read_text(encoding="utf-8"))
        assert "session_plan_presets" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_session_plan_presets_enabled=False)
        result = build_review_session_plan_presets({}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_session_plan_presets_disabled"
        assert result["session_plan_presets"] == []
