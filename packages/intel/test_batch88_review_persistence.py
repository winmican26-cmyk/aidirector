"""
Batch 88: Review State Persistence and Reload Tests

Tests that review actions persist across pipeline reruns,
merge correctly with new candidates, and remain idempotent.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.review_actions import (
    apply_incremental_review_actions,
    apply_review_action,
    build_review_actions_summary,
    initialize_review_records,
    load_review_actions_summary,
    merge_review_state,
    REVIEW_STATUS_APPROVED,
    REVIEW_STATUS_REJECTED,
    REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT,
    REVIEW_STATUS_UNREVIEWED,
)
from football_pipeline.io import read_review_actions_summary, write_review_actions_summary


def _build_review_surface(keys: list[str]) -> dict[str, Any]:
    """Build a minimal review surface with given candidate keys."""
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,  # Only first is selected
            "final_export_path": f"/exports/{key}.mp4" if i == 0 else None,
            "presented_reel_path": f"/reels/{key}_p.mp4",
            "raw_reel_path": f"/reels/{key}_r.mp4",
            "final_reel_rank": i + 1,
            "final_reel_score": 0.9 - i * 0.2,
            "refined_candidate_confidence": 0.85 - i * 0.15,
            "status_impact": "selected_for_export" if i == 0 else "excluded",
            "downstream_effect": "high_confidence",
            "exclusion_reason": None if i == 0 else "Excluded.",
            "concise_decision_rationale": f"Player {key} decision.",
            "review_priority": "highest" if i == 0 else "low",
            "review_badges": ["selected"] if i == 0 else ["excluded"],
        })
    return {"all_review_entries": entries}


class TestBatch88ReviewPersistence:
    """Test review state persistence and reload across runs."""

    def test_loading_existing_state(self, tmp_path: Path):
        """Confirm loading existing review actions from disk works."""
        surface = _build_review_surface(["a", "b", "c"])
        records = initialize_review_records(surface)
        records_by_key = {r["representative_candidate_key"]: r for r in records}
        records_by_key["a"] = apply_review_action(records_by_key["a"], action="approve")

        summary = build_review_actions_summary(surface, review_actions=list(records_by_key.values()))

        # Write to disk
        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary)

        # Load back
        loaded = load_review_actions_summary(path)
        assert loaded is not None
        assert "all_review_actions" in loaded
        assert len(loaded["all_review_actions"]) == 3

        # Player A should be approved
        a_record = next(r for r in loaded["all_review_actions"] if r["representative_candidate_key"] == "a")
        assert a_record["review_status"] == REVIEW_STATUS_APPROVED

    def test_preserving_decisions_across_runs(self, tmp_path: Path):
        """Confirm decisions persist after rerunning the pipeline."""
        # Run 1: Initialize and approve player A
        surface1 = _build_review_surface(["a", "b"])
        records1 = initialize_review_records(surface1)
        records1_by_key = {r["representative_candidate_key"]: r for r in records1}
        records1_by_key["a"] = apply_review_action(records1_by_key["a"], action="approve", reviewer_note="Good.")
        summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))

        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary1)

        # Simulate rerun: load existing, merge with same surface
        loaded = load_review_actions_summary(path)
        assert loaded is not None

        merged = merge_review_state(loaded, surface1)
        merged_by_key = {r["representative_candidate_key"]: r for r in merged}

        # Player A should still be approved
        assert merged_by_key["a"]["review_status"] == REVIEW_STATUS_APPROVED
        assert merged_by_key["a"]["reviewer_note"] == "Good."

        # Player B should still be unreviewed
        assert merged_by_key["b"]["review_status"] == REVIEW_STATUS_UNREVIEWED

    def test_adding_new_candidates_without_overwriting(self, tmp_path: Path):
        """Confirm new candidates are merged without overwriting old decisions."""
        # Run 1: Two candidates, approve A
        surface1 = _build_review_surface(["a", "b"])
        records1 = initialize_review_records(surface1)
        records1_by_key = {r["representative_candidate_key"]: r for r in records1}
        records1_by_key["a"] = apply_review_action(records1_by_key["a"], action="approve")
        summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))

        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary1)

        # Run 2: Three candidates (A, B, C) — C is new
        surface2 = _build_review_surface(["a", "b", "c"])

        loaded = load_review_actions_summary(path)
        merged = merge_review_state(loaded, surface2)
        merged_by_key = {r["representative_candidate_key"]: r for r in merged}

        # Should have 3 candidates
        assert len(merged) == 3

        # A should still be approved
        assert merged_by_key["a"]["review_status"] == REVIEW_STATUS_APPROVED

        # B should still be unreviewed
        assert merged_by_key["b"]["review_status"] == REVIEW_STATUS_UNREVIEWED

        # C should be new and unreviewed
        assert merged_by_key["c"]["representative_candidate_key"] == "c"
        assert merged_by_key["c"]["review_status"] == REVIEW_STATUS_UNREVIEWED

    def test_applying_incremental_actions(self, tmp_path: Path):
        """Confirm incremental updates work correctly."""
        surface = _build_review_surface(["a", "b", "c"])
        records = initialize_review_records(surface)

        # Apply first batch of actions
        records = apply_incremental_review_actions(records, [
            {"representative_candidate_key": "a", "action": "approve", "reviewer_note": "First review."},
        ])

        # Apply second batch of actions
        records = apply_incremental_review_actions(records, [
            {"representative_candidate_key": "b", "action": "reject", "reviewer_note": "Not suitable."},
            {"representative_candidate_key": "c", "action": "override_for_export", "override_reason": "Good reel."},
        ])

        records_by_key = {r["representative_candidate_key"]: r for r in records}

        assert records_by_key["a"]["review_status"] == REVIEW_STATUS_APPROVED
        assert records_by_key["a"]["reviewer_note"] == "First review."
        assert records_by_key["b"]["review_status"] == REVIEW_STATUS_REJECTED
        assert records_by_key["c"]["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT

    def test_idempotent_reruns(self, tmp_path: Path):
        """Confirm rerunning pipeline does not reset review state."""
        surface = _build_review_surface(["a", "b"])
        records = initialize_review_records(surface)
        records_by_key = {r["representative_candidate_key"]: r for r in records}
        records_by_key["a"] = apply_review_action(records_by_key["a"], action="approve")
        records_by_key["b"] = apply_review_action(records_by_key["b"], action="reject")

        summary = build_review_actions_summary(surface, review_actions=list(records_by_key.values()))
        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary)

        # Simulate multiple reruns
        for _ in range(3):
            loaded = load_review_actions_summary(path)
            merged = merge_review_state(loaded, surface)
            new_summary = build_review_actions_summary(surface, review_actions=merged)
            write_review_actions_summary(path, new_summary)

        # Final state should still have A approved and B rejected
        final = load_review_actions_summary(path)
        final_by_key = {r["representative_candidate_key"]: r for r in final["all_review_actions"]}
        assert final_by_key["a"]["review_status"] == REVIEW_STATUS_APPROVED
        assert final_by_key["b"]["review_status"] == REVIEW_STATUS_REJECTED

    def test_deterministic_ordering_preserved(self, tmp_path: Path):
        """Confirm deterministic ordering remains after merge."""
        surface1 = _build_review_surface(["c", "a", "b"])  # Out of order
        records1 = initialize_review_records(surface1)
        records1_by_key = {r["representative_candidate_key"]: r for r in records1}
        records1_by_key["a"] = apply_review_action(records1_by_key["a"], action="approve")

        summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))
        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary1)

        surface2 = _build_review_surface(["c", "a", "b", "d"])  # Add D

        loaded = load_review_actions_summary(path)
        merged = merge_review_state(loaded, surface2)

        # Should be sorted by key
        keys = [r["representative_candidate_key"] for r in merged]
        assert keys == sorted(keys)

    def test_effective_state_recomputed_on_merge(self, tmp_path: Path):
        """Confirm effective_selected_for_export is recomputed after merge."""
        surface1 = _build_review_surface(["a", "b"])
        records1 = initialize_review_records(surface1)
        records1_by_key = {r["representative_candidate_key"]: r for r in records1}
        # A was originally selected, B was not
        records1_by_key["b"] = apply_review_action(records1_by_key["b"], action="override_for_export")

        summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))
        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary1)

        # Rerun: pipeline now excludes A (opposite of before)
        surface2 = _build_review_surface(["a", "b"])
        # In this surface, A is still first (selected=True), B is second (selected=False)
        # But let's verify the merge preserves B's override

        loaded = load_review_actions_summary(path)
        merged = merge_review_state(loaded, surface2)
        merged_by_key = {r["representative_candidate_key"]: r for r in merged}

        # B should still be overridden → effective True
        assert merged_by_key["b"]["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT
        assert merged_by_key["b"]["effective_selected_for_export"] is True
        assert merged_by_key["b"]["original_selected_for_export"] is False

    def test_io_read_review_actions(self, tmp_path: Path):
        """Confirm io.read_review_actions_summary works correctly."""
        surface = _build_review_surface(["a"])
        records = initialize_review_records(surface)
        summary = build_review_actions_summary(surface, review_actions=records)

        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary)

        # Read via io module
        loaded = read_review_actions_summary(path)
        assert loaded is not None
        assert "all_review_actions" in loaded
        assert len(loaded["all_review_actions"]) == 1

        # Read non-existent file
        assert read_review_actions_summary(tmp_path / "nonexistent.json") is None

    def test_merge_handles_removed_candidates(self, tmp_path: Path):
        """Confirm candidates no longer in new surface are dropped."""
        surface1 = _build_review_surface(["a", "b", "c"])
        records1 = initialize_review_records(surface1)
        records1_by_key = {r["representative_candidate_key"]: r for r in records1}
        records1_by_key["a"] = apply_review_action(records1_by_key["a"], action="approve")

        summary1 = build_review_actions_summary(surface1, review_actions=list(records1_by_key.values()))
        path = tmp_path / "review_actions_summary.json"
        write_review_actions_summary(path, summary1)

        # Rerun: B is no longer in the surface (pipeline change)
        surface2 = _build_review_surface(["a", "c"])

        loaded = load_review_actions_summary(path)
        merged = merge_review_state(loaded, surface2)
        merged_keys = {r["representative_candidate_key"] for r in merged}

        # A and C present, B dropped
        assert "a" in merged_keys
        assert "c" in merged_keys
        assert "b" not in merged_keys

        # A should still be approved
        merged_by_key = {r["representative_candidate_key"]: r for r in merged}
        assert merged_by_key["a"]["review_status"] == REVIEW_STATUS_APPROVED
