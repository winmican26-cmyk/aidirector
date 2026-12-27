"""
Batch 86: Final Review Surface Data Layer Tests

Tests that the final review surface layer properly merges final artifacts
into one compact UI-ready review summary.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.final_review_surface import build_final_review_surface


def _build_minimal_ranking_summary() -> dict[str, Any]:
    return {
        "ranked_reels": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "final_reel_score": 0.78,
                "final_reel_rank": 1,
                "presented_reel_path": "/reels/player_a_presented.mp4",
                "raw_reel_path": "/reels/player_a_raw.mp4",
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "final_reel_score": 0.55,
                "final_reel_rank": 2,
                "presented_reel_path": "/reels/player_c_presented.mp4",
                "raw_reel_path": "/reels/player_c_raw.mp4",
            },
        ],
        "excluded_reels": [
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "final_reel_score": 0.32,
                "final_reel_rank": None,
                "presented_reel_path": "/reels/player_b_presented.mp4",
                "raw_reel_path": "/reels/player_b_raw.mp4",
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


def _build_minimal_decision_audit() -> dict[str, Any]:
    return {
        "all_decisions": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "refined_candidate_confidence": 0.85,
                "status_impact": "selected_for_export",
                "downstream_effect": "high_confidence_supported_export",
                "final_reel_score": 0.78,
                "final_reel_rank": 1,
                "selected_for_export": True,
                "final_export_path": "/exports/player_a_reel.mp4",
                "exclusion_reason": None,
                "concise_decision_rationale": "Player A (rank #1, score 0.780, confidence 0.850): Selected for export.",
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "refined_candidate_confidence": 0.30,
                "status_impact": "excluded_by_confidence",
                "downstream_effect": "low_confidence_contributed_to_exclusion",
                "final_reel_score": 0.32,
                "final_reel_rank": None,
                "selected_for_export": False,
                "final_export_path": None,
                "exclusion_reason": "Refined confidence 0.300 is below minimum threshold 0.500.",
                "concise_decision_rationale": "Player B (unranked, score 0.320, confidence 0.300): Excluded by confidence.",
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "refined_candidate_confidence": 0.65,
                "status_impact": "excluded_by_ranking_limit",
                "downstream_effect": "moderate_confidence_insufficient_for_export",
                "final_reel_score": 0.55,
                "final_reel_rank": 2,
                "selected_for_export": False,
                "final_export_path": None,
                "exclusion_reason": "Ranked 2 but limited to top 1.",
                "concise_decision_rationale": "Player C (rank #2, score 0.550, confidence 0.650): Excluded by ranking limit.",
            },
        ]
    }


class TestBatch86FinalReviewSurface:
    """Test final review surface summary generation and correctness."""

    def test_summary_generation(self):
        """Confirm final review surface summary is generated."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        # Verify structure
        assert "total_reels" in result
        assert "selected_for_export" in result
        assert "excluded_from_export" in result
        assert "all_review_entries" in result
        assert "blockers" in result

        # Verify all reels are represented
        assert result["total_reels"] == 3
        assert len(result["all_review_entries"]) == 3

        # Verify each entry has required fields
        for entry in result["all_review_entries"]:
            assert "representative_candidate_key" in entry
            assert "representative_candidate_label" in entry
            assert "selected_for_export" in entry
            assert "final_reel_rank" in entry
            assert "final_reel_score" in entry
            assert "refined_candidate_confidence" in entry
            assert "status_impact" in entry
            assert "downstream_effect" in entry
            assert "concise_decision_rationale" in entry
            assert "review_priority" in entry
            assert "review_badges" in entry
            assert isinstance(entry["review_badges"], list)

    def test_selected_and_excluded_both_present(self):
        """Confirm selected and excluded reels both appear."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        # Verify selected
        assert len(result["selected_for_export"]) == 1
        selected_keys = [e["representative_candidate_key"] for e in result["selected_for_export"]]
        assert "player_a" in selected_keys

        # Verify excluded
        assert len(result["excluded_from_export"]) == 2
        excluded_keys = [e["representative_candidate_key"] for e in result["excluded_from_export"]]
        assert "player_b" in excluded_keys
        assert "player_c" in excluded_keys

    def test_deterministic_ordering(self):
        """Confirm deterministic ordering by priority, then rank, then key."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        entries = result["all_review_entries"]

        # First should be highest priority (player_a: selected + rank 1)
        assert entries[0]["representative_candidate_key"] == "player_a"
        assert entries[0]["review_priority"] == "highest"

        # Second should be medium priority (player_c: excluded + confidence 0.65)
        assert entries[1]["representative_candidate_key"] == "player_c"
        assert entries[1]["review_priority"] == "medium"

        # Third should be low priority (player_b: excluded + confidence 0.30)
        assert entries[2]["representative_candidate_key"] == "player_b"
        assert entries[2]["review_priority"] == "low"

    def test_badge_generation(self):
        """Confirm review badges are correctly generated."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        entries_by_key = {e["representative_candidate_key"]: e for e in result["all_review_entries"]}

        # Player A: selected, high confidence, top ranked
        player_a_badges = entries_by_key["player_a"]["review_badges"]
        assert "selected" in player_a_badges
        assert "high_confidence" in player_a_badges
        assert "top_ranked" in player_a_badges

        # Player B: excluded, low confidence, confidence blocked
        player_b_badges = entries_by_key["player_b"]["review_badges"]
        assert "excluded" in player_b_badges
        assert "low_confidence" in player_b_badges
        assert "confidence_blocked" in player_b_badges

        # Player C: excluded, moderate confidence, ranking limited
        player_c_badges = entries_by_key["player_c"]["review_badges"]
        assert "excluded" in player_c_badges
        assert "ranking_limited" in player_c_badges

    def test_review_priority_ordering(self):
        """Confirm review priority ordering is correct."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        entries_by_key = {e["representative_candidate_key"]: e for e in result["all_review_entries"]}

        # Player A: selected + rank 1 → highest
        assert entries_by_key["player_a"]["review_priority"] == "highest"

        # Player C: excluded + confidence 0.65 → medium
        assert entries_by_key["player_c"]["review_priority"] == "medium"

        # Player B: excluded + confidence 0.30 → low
        assert entries_by_key["player_b"]["review_priority"] == "low"

    def test_disabled_confidence_mode_valid(self):
        """Confirm disabled-confidence mode still produces valid review surface."""
        # Build with zero confidence values
        no_confidence_audit = {
            "all_decisions": [
                {
                    "representative_candidate_key": "player_a",
                    "representative_candidate_label": "Player A",
                    "refined_candidate_confidence": 0.0,
                    "status_impact": "selected_for_export",
                    "downstream_effect": "no_confidence_data_available",
                    "final_reel_score": 0.78,
                    "final_reel_rank": 1,
                    "selected_for_export": True,
                    "final_export_path": "/exports/player_a_reel.mp4",
                    "exclusion_reason": None,
                    "concise_decision_rationale": "Player A selected.",
                },
            ]
        }

        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=no_confidence_audit,
        )

        # Should still generate valid review surface
        assert result["total_reels"] > 0
        assert len(result["all_review_entries"]) > 0

        # All entries should have confidence 0.0
        for entry in result["all_review_entries"]:
            assert entry["refined_candidate_confidence"] == 0.0
            assert "review_priority" in entry
            assert "review_badges" in entry

    def test_paths_included_correctly(self):
        """Confirm reel paths are properly merged from ranking and export."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        entries_by_key = {e["representative_candidate_key"]: e for e in result["all_review_entries"]}

        # Player A should have all paths
        player_a = entries_by_key["player_a"]
        assert player_a["final_export_path"] == "/exports/player_a_reel.mp4"
        assert player_a["presented_reel_path"] == "/reels/player_a_presented.mp4"
        assert player_a["raw_reel_path"] == "/reels/player_a_raw.mp4"

        # Player B should have no export path
        player_b = entries_by_key["player_b"]
        assert player_b["final_export_path"] is None
        assert player_b["presented_reel_path"] == "/reels/player_b_presented.mp4"

    def test_rationale_preserved(self):
        """Confirm decision rationale is preserved in review entries."""
        result = build_final_review_surface(
            reel_ranking=_build_minimal_ranking_summary(),
            final_export=_build_minimal_export_summary(),
            final_decision_audit=_build_minimal_decision_audit(),
        )

        for entry in result["all_review_entries"]:
            assert isinstance(entry["concise_decision_rationale"], str)
            assert len(entry["concise_decision_rationale"]) > 10
