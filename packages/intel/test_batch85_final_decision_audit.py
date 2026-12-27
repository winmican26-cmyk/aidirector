"""
Batch 85: Final Decision Audit Layer Tests

Tests that the final decision audit layer properly merges downstream summaries
into one unified per-candidate decision view.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.final_decision_audit import build_final_decision_audit


def _build_minimal_confidence_summary() -> dict[str, Any]:
    return {
        "refined_candidates": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "refined_candidate_confidence": 0.85,
                "refined_quality_score": 0.80,
                "merge_confidence": 0.75,
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "refined_candidate_confidence": 0.30,
                "refined_quality_score": 0.35,
                "merge_confidence": 0.40,
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "refined_candidate_confidence": 0.65,
                "refined_quality_score": 0.60,
                "merge_confidence": 0.70,
            },
        ]
    }


def _build_minimal_ranking_summary() -> dict[str, Any]:
    return {
        "ranked_reels": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "final_reel_score": 0.78,
                "final_reel_rank": 1,
                "score_breakdown": {"underlying_candidate_rank": 0.18, "reel_clip_count": 0.15},
                "exclusion_reason": None,
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "final_reel_score": 0.55,
                "final_reel_rank": 2,
                "score_breakdown": {"underlying_candidate_rank": 0.12, "reel_clip_count": 0.10},
                "exclusion_reason": None,
            },
        ],
        "excluded_reels": [
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "final_reel_score": 0.32,
                "final_reel_rank": None,
                "score_breakdown": {"underlying_candidate_rank": 0.08, "reel_clip_count": 0.05},
                "exclusion_reason": "Score 0.320 is below minimum threshold 0.400.",
            },
        ],
    }


def _build_minimal_export_summary() -> dict[str, Any]:
    return {
        "selected_reels": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "final_export_path": "/exports/player_a_reel.mp4",
            },
        ],
        "excluded_reels": [
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "exclusion_reason": "Refined confidence 0.300 is below minimum threshold 0.500.",
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "exclusion_reason": "Ranked 2 but limited to top 1.",
            },
        ],
    }


class TestBatch85FinalDecisionAudit:
    """Test final decision audit layer generation and correctness."""

    def test_decision_summary_generation(self, tmp_path: Path):
        """Confirm final decision audit summary is generated."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        # Verify structure
        assert "total_candidates" in result
        assert "selected_for_export" in result
        assert "excluded_from_export" in result
        assert "all_decisions" in result
        assert "blockers" in result

        # Verify all candidates are represented
        assert result["total_candidates"] == 3
        assert len(result["all_decisions"]) == 3

        # Verify each decision has required fields
        for decision in result["all_decisions"]:
            assert "representative_candidate_key" in decision
            assert "representative_candidate_label" in decision
            assert "refined_candidate_confidence" in decision
            assert "status_impact" in decision
            assert "downstream_effect" in decision
            assert "final_reel_score" in decision
            assert "final_reel_rank" in decision or decision["final_reel_rank"] is None
            assert "selected_for_export" in decision
            assert "concise_decision_rationale" in decision
            assert "decision_trace" in decision

    def test_selected_and_excluded_both_present(self):
        """Confirm selected and excluded reels both appear correctly."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        # Verify selected
        assert len(result["selected_for_export"]) == 1
        selected_keys = [d["representative_candidate_key"] for d in result["selected_for_export"]]
        assert "player_a" in selected_keys

        # Verify excluded
        assert len(result["excluded_from_export"]) == 2
        excluded_keys = [d["representative_candidate_key"] for d in result["excluded_from_export"]]
        assert "player_b" in excluded_keys
        assert "player_c" in excluded_keys

    def test_deterministic_ordering(self):
        """Confirm deterministic ordering: selected first, then by rank, then by key."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        decisions = result["all_decisions"]

        # First should be selected (player_a)
        assert decisions[0]["representative_candidate_key"] == "player_a"
        assert decisions[0]["selected_for_export"] is True
        assert decisions[0]["final_reel_rank"] == 1

        # Remaining should be excluded, ordered by rank then key
        assert decisions[1]["selected_for_export"] is False
        assert decisions[2]["selected_for_export"] is False

    def test_rationale_propagation(self):
        """Confirm rationale propagation with explicit human-readable text."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        for decision in result["all_decisions"]:
            rationale = decision["concise_decision_rationale"]
            assert isinstance(rationale, str)
            assert len(rationale) > 20  # Should be meaningful text

            # Should contain key info
            assert decision["representative_candidate_label"] in rationale
            assert str(decision["refined_candidate_confidence"]) in rationale or f"{decision['refined_candidate_confidence']:.3f}" in rationale

    def test_full_path_tracing(self):
        """Confirm decision trace shows confidence -> ranking -> export sequence."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        for decision in result["all_decisions"]:
            trace = decision["decision_trace"]
            assert len(trace) >= 3  # At least 3 stages

            # Verify stage sequence
            stages = [t["stage"] for t in trace]
            assert "confidence_refinement" in stages
            assert "reel_ranking" in stages
            assert "final_export" in stages

            # Verify ordering
            assert stages.index("confidence_refinement") < stages.index("reel_ranking")
            assert stages.index("reel_ranking") < stages.index("final_export")

            # Verify confidence stage has confidence value
            confidence_stage = next(t for t in trace if t["stage"] == "confidence_refinement")
            assert "refined_candidate_confidence" in confidence_stage or "status" in confidence_stage

            # Verify ranking stage has score
            ranking_stage = next(t for t in trace if t["stage"] == "reel_ranking")
            assert "final_reel_score" in ranking_stage or "status" in ranking_stage

            # Verify export stage has selection status
            export_stage = next(t for t in trace if t["stage"] == "final_export")
            assert "selected_for_export" in export_stage or "status" in export_stage

    def test_disabled_confidence_mode_valid_audit(self):
        """Confirm disabled-confidence mode still produces a valid audit trail."""
        # Build with NO confidence refinement
        result = build_final_decision_audit(
            confidence_refinement=None,
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        # Should still generate valid audit
        assert result["total_candidates"] > 0
        assert len(result["all_decisions"]) > 0

        # All decisions should note no confidence data
        for decision in result["all_decisions"]:
            assert decision["refined_candidate_confidence"] == 0.0
            trace = decision["decision_trace"]
            confidence_stage = next(t for t in trace if t["stage"] == "confidence_refinement")
            assert confidence_stage.get("status") == "no_confidence_data"

        # Should still have selected/excluded
        assert len(result["selected_for_export"]) + len(result["excluded_from_export"]) == result["total_candidates"]

    def test_status_impact_determination(self):
        """Confirm status_impact correctly identifies why each candidate was selected/excluded."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        decisions_by_key = {d["representative_candidate_key"]: d for d in result["all_decisions"]}

        # Player A: selected
        assert decisions_by_key["player_a"]["status_impact"] == "selected_for_export"
        assert decisions_by_key["player_a"]["selected_for_export"] is True

        # Player B: excluded by confidence
        assert "confidence" in decisions_by_key["player_b"]["status_impact"]

        # Player C: excluded by ranking limit
        assert "rank" in decisions_by_key["player_c"]["status_impact"].lower() or "limit" in decisions_by_key["player_c"]["status_impact"].lower()

    def test_downstream_effect_tracking(self):
        """Confirm downstream_effect explains how confidence affected outcome."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        decisions_by_key = {d["representative_candidate_key"]: d for d in result["all_decisions"]}

        # Player A: high confidence, selected
        player_a_effect = decisions_by_key["player_a"]["downstream_effect"]
        assert "high_confidence" in player_a_effect.lower() and "supported" in player_a_effect.lower()

        # Player B: low confidence, excluded
        player_b_effect = decisions_by_key["player_b"]["downstream_effect"]
        assert "low_confidence" in player_b_effect.lower()

    def test_exclusion_reason_preserved(self):
        """Confirm exclusion_reason from export is preserved in audit."""
        result = build_final_decision_audit(
            confidence_refinement=_build_minimal_confidence_summary(),
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
        )

        decisions_by_key = {d["representative_candidate_key"]: d for d in result["all_decisions"]}

        # Player B should have confidence-based exclusion
        assert decisions_by_key["player_b"]["exclusion_reason"] is not None
        assert "confidence" in decisions_by_key["player_b"]["exclusion_reason"].lower()

        # Player C should have ranking-limit-based exclusion
        assert decisions_by_key["player_c"]["exclusion_reason"] is not None
        assert "limit" in decisions_by_key["player_c"]["exclusion_reason"].lower() or "top" in decisions_by_key["player_c"]["exclusion_reason"].lower()
