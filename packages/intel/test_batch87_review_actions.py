"""
Batch 87: Review Actions and Overrides Tests

Tests that review actions can be initialized, applied, and persisted
per final reel without changing original pipeline decisions.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.review_actions import (
    apply_batch_review_actions,
    apply_review_action,
    build_review_actions_summary,
    initialize_review_records,
    REVIEW_STATUS_APPROVED,
    REVIEW_STATUS_REJECTED,
    REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT,
    REVIEW_STATUS_UNREVIEWED,
)


def _build_minimal_review_surface() -> dict[str, Any]:
    return {
        "all_review_entries": [
            {
                "representative_candidate_key": "player_a",
                "representative_candidate_label": "Player A",
                "selected_for_export": True,
                "final_export_path": "/exports/player_a.mp4",
                "presented_reel_path": "/reels/player_a_p.mp4",
                "raw_reel_path": "/reels/player_a_r.mp4",
                "final_reel_rank": 1,
                "final_reel_score": 0.85,
                "refined_candidate_confidence": 0.92,
                "status_impact": "selected_for_export",
                "downstream_effect": "high_confidence_supported_export",
                "exclusion_reason": None,
                "concise_decision_rationale": "Player A selected.",
                "review_priority": "highest",
                "review_badges": ["selected", "high_confidence", "top_ranked"],
            },
            {
                "representative_candidate_key": "player_b",
                "representative_candidate_label": "Player B",
                "selected_for_export": False,
                "final_export_path": None,
                "presented_reel_path": "/reels/player_b_p.mp4",
                "raw_reel_path": "/reels/player_b_r.mp4",
                "final_reel_rank": None,
                "final_reel_score": 0.32,
                "refined_candidate_confidence": 0.30,
                "status_impact": "excluded_by_confidence",
                "downstream_effect": "low_confidence_contributed_to_exclusion",
                "exclusion_reason": "Confidence below threshold.",
                "concise_decision_rationale": "Player B excluded.",
                "review_priority": "low",
                "review_badges": ["excluded", "low_confidence", "confidence_blocked"],
            },
            {
                "representative_candidate_key": "player_c",
                "representative_candidate_label": "Player C",
                "selected_for_export": False,
                "final_export_path": None,
                "presented_reel_path": "/reels/player_c_p.mp4",
                "raw_reel_path": "/reels/player_c_r.mp4",
                "final_reel_rank": 2,
                "final_reel_score": 0.68,
                "refined_candidate_confidence": 0.78,
                "status_impact": "excluded_by_ranking_limit",
                "downstream_effect": "high_confidence_but_excluded_by_other_factors",
                "exclusion_reason": "Ranked 2 but limited to top 1.",
                "concise_decision_rationale": "Player C excluded by ranking limit.",
                "review_priority": "medium",
                "review_badges": ["excluded", "high_confidence", "ranking_limited"],
            },
        ]
    }


class TestBatch87ReviewActions:
    """Test review actions initialization, application, and persistence."""

    def test_initialization_of_review_records(self):
        """Confirm review records initialize correctly from review surface."""
        records = initialize_review_records(_build_minimal_review_surface())

        assert len(records) == 3
        keys = [r["representative_candidate_key"] for r in records]
        assert "player_a" in keys
        assert "player_b" in keys
        assert "player_c" in keys

        for record in records:
            # Verify all required fields exist
            assert "representative_candidate_key" in record
            assert "representative_candidate_label" in record
            assert "review_status" in record
            assert "pinned" in record
            assert "reviewer_note" in record
            assert "override_selected_for_export" in record
            assert "override_reason" in record
            assert "final_review_state" in record
            assert "original_selected_for_export" in record
            assert "effective_selected_for_export" in record

            # All start unreviewed
            assert record["review_status"] == REVIEW_STATUS_UNREVIEWED
            assert record["pinned"] is False
            assert record["reviewer_note"] is None
            assert record["override_selected_for_export"] is False
            assert record["override_reason"] is None
            assert record["final_review_state"] == "pending_review"

        # Verify original export decisions preserved
        records_by_key = {r["representative_candidate_key"]: r for r in records}
        assert records_by_key["player_a"]["original_selected_for_export"] is True
        assert records_by_key["player_b"]["original_selected_for_export"] is False
        assert records_by_key["player_c"]["original_selected_for_export"] is False

        # Effective matches original initially
        for record in records:
            assert record["effective_selected_for_export"] == record["original_selected_for_export"]

    def test_approve_behavior(self):
        """Confirm approve action works correctly."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_a = next(r for r in records if r["representative_candidate_key"] == "player_a")

        updated = apply_review_action(player_a, action="approve", reviewer_note="Great goal, clear evidence.")

        assert updated["review_status"] == REVIEW_STATUS_APPROVED
        assert updated["final_review_state"] == "approved"
        assert updated["reviewer_note"] == "Great goal, clear evidence."
        # Original decision preserved
        assert updated["original_selected_for_export"] is True
        # Effective matches original (no override needed for approve)
        assert updated["effective_selected_for_export"] is True
        assert updated["override_selected_for_export"] is False
        assert updated["override_reason"] is None

    def test_reject_behavior(self):
        """Confirm reject action works correctly."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_a = next(r for r in records if r["representative_candidate_key"] == "player_a")

        updated = apply_review_action(player_a, action="reject", reviewer_note="Wrong player, unclear footage.")

        assert updated["review_status"] == REVIEW_STATUS_REJECTED
        assert updated["final_review_state"] == "rejected"
        assert updated["reviewer_note"] == "Wrong player, unclear footage."
        # Original decision preserved
        assert updated["original_selected_for_export"] is True
        # Reject forces effective to False
        assert updated["effective_selected_for_export"] is False
        assert updated["override_selected_for_export"] is False

    def test_pin_unpin_behavior(self):
        """Confirm pin/unpin actions work correctly."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_b = next(r for r in records if r["representative_candidate_key"] == "player_b")

        # Pin
        pinned = apply_review_action(player_b, action="pin", reviewer_note="Review this manually.")
        assert pinned["pinned"] is True
        assert pinned["reviewer_note"] == "Review this manually."
        # Status unchanged
        assert pinned["review_status"] == REVIEW_STATUS_UNREVIEWED

        # Unpin
        unpinned = apply_review_action(pinned, action="unpin")
        assert unpinned["pinned"] is False
        # Other fields unchanged
        assert unpinned["review_status"] == REVIEW_STATUS_UNREVIEWED
        assert unpinned["original_selected_for_export"] is False

    def test_override_export_behavior(self):
        """Confirm override for export changes effective state without deleting original."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_b = next(r for r in records if r["representative_candidate_key"] == "player_b")

        # Player B was originally excluded
        assert player_b["original_selected_for_export"] is False

        updated = apply_review_action(
            player_b,
            action="override_for_export",
            override_reason="Strong replay evidence, confidence threshold too strict.",
            reviewer_note="Override exclusion — include in export.",
        )

        # Status changed
        assert updated["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT
        assert updated["final_review_state"] == "overridden_for_export"

        # Override fields set
        assert updated["override_selected_for_export"] is True
        assert "Strong replay evidence" in updated["override_reason"]
        assert updated["reviewer_note"] == "Override exclusion — include in export."

        # Effective changed to True
        assert updated["effective_selected_for_export"] is True

        # ORIGINAL decision PRESERVED
        assert updated["original_selected_for_export"] is False

    def test_note_persistence(self):
        """Confirm reviewer notes persist correctly."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_a = next(r for r in records if r["representative_candidate_key"] == "player_a")

        # Add note without changing status
        with_note = apply_review_action(player_a, action="add_note", reviewer_note="Check replay angle quality.")
        assert with_note["reviewer_note"] == "Check replay angle quality."
        # Status unchanged
        assert with_note["review_status"] == REVIEW_STATUS_UNREVIEWED

        # Approve with note
        approved = apply_review_action(player_a, action="approve", reviewer_note="Confirmed quality.")
        assert approved["reviewer_note"] == "Confirmed quality."
        assert approved["review_status"] == REVIEW_STATUS_APPROVED

    def test_deterministic_ordering(self):
        """Confirm deterministic ordering of review records."""
        records = initialize_review_records(_build_minimal_review_surface())
        keys = [r["representative_candidate_key"] for r in records]

        # Should be sorted by key
        assert keys == sorted(keys)

    def test_preservation_of_original_backend_decisions(self):
        """Confirm original export decisions remain intact after review actions."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_a = next(r for r in records if r["representative_candidate_key"] == "player_a")
        player_b = next(r for r in records if r["representative_candidate_key"] == "player_b")

        # Apply approve to player_a
        approved_a = apply_review_action(player_a, action="approve")
        # Apply reject to player_b
        rejected_b = apply_review_action(player_b, action="reject")

        # Original decisions preserved
        assert approved_a["original_selected_for_export"] is True
        assert rejected_b["original_selected_for_export"] is False

    def test_review_actions_summary_generation(self):
        """Confirm review actions summary is generated correctly."""
        review_surface = _build_minimal_review_surface()
        records = initialize_review_records(review_surface)

        # Apply some actions
        records_by_key = {r["representative_candidate_key"]: r for r in records}
        records_by_key["player_a"] = apply_review_action(records_by_key["player_a"], action="approve")
        records_by_key["player_b"] = apply_review_action(records_by_key["player_b"], action="reject")
        # Player C stays unreviewed

        updated_records = list(records_by_key.values())

        result = build_review_actions_summary(
            review_surface=review_surface,
            review_actions=updated_records,
        )

        # Verify structure
        assert "total_reels" in result
        assert "approved" in result
        assert "rejected" in result
        assert "overridden_for_export" in result
        assert "unreviewed" in result
        assert "pinned" in result
        assert "effective_selected_for_export" in result
        assert "effective_excluded_from_export" in result
        assert "all_review_actions" in result

        # Verify counts
        assert result["total_reels"] == 3
        assert len(result["approved"]) == 1
        assert len(result["rejected"]) == 1
        assert len(result["unreviewed"]) == 1
        assert len(result["overridden_for_export"]) == 0
        assert len(result["pinned"]) == 0

        # Verify effective counts
        assert len(result["effective_selected_for_export"]) == 1  # player_a
        assert len(result["effective_excluded_from_export"]) == 2  # player_b, player_c

    def test_batch_review_actions(self):
        """Confirm batch review actions apply correctly."""
        review_surface = _build_minimal_review_surface()

        actions = [
            {
                "representative_candidate_key": "player_a",
                "action": "approve",
                "reviewer_note": "Excellent highlight.",
            },
            {
                "representative_candidate_key": "player_b",
                "action": "override_for_export",
                "override_reason": "Good replay evidence despite low confidence.",
                "reviewer_note": "Override exclusion.",
            },
            {
                "representative_candidate_key": "player_c",
                "action": "reject",
                "reviewer_note": "Wrong angle.",
            },
        ]

        updated = apply_batch_review_actions(review_surface, actions)
        updated_by_key = {r["representative_candidate_key"]: r for r in updated}

        # Player A: approved
        assert updated_by_key["player_a"]["review_status"] == REVIEW_STATUS_APPROVED
        assert updated_by_key["player_a"]["reviewer_note"] == "Excellent highlight."

        # Player B: overridden for export
        assert updated_by_key["player_b"]["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT
        assert updated_by_key["player_b"]["effective_selected_for_export"] is True
        assert updated_by_key["player_b"]["original_selected_for_export"] is False

        # Player C: rejected
        assert updated_by_key["player_c"]["review_status"] == REVIEW_STATUS_REJECTED
        assert updated_by_key["player_c"]["effective_selected_for_export"] is False

    def test_undo_override(self):
        """Confirm undo_override restores original state."""
        records = initialize_review_records(_build_minimal_review_surface())
        player_b = next(r for r in records if r["representative_candidate_key"] == "player_b")

        # First override
        overridden = apply_review_action(
            player_b,
            action="override_for_export",
            override_reason="Test reason",
        )
        assert overridden["effective_selected_for_export"] is True
        assert overridden["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT

        # Undo
        undone = apply_review_action(overridden, action="undo_override")
        assert undone["effective_selected_for_export"] is False  # Back to original
        assert undone["original_selected_for_export"] is False  # Preserved
        assert undone["review_status"] == REVIEW_STATUS_UNREVIEWED
        assert undone["override_selected_for_export"] is False
        assert undone["override_reason"] is None
        assert undone["final_review_state"] == "pending_review"
