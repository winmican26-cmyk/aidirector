"""
Batch 90: Review Queue Prioritization and Delta Surface Tests

Tests that the review queue correctly prioritizes pending items,
detects new/changed candidates, and orders deterministically.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.review_queue import (
    build_review_queue,
    compute_review_deltas,
    load_previous_review_state,
    QUEUE_PRIORITY_MATERIAL_CHANGE,
    QUEUE_PRIORITY_NEWLY_ADDED,
    QUEUE_PRIORITY_REVIEW_CONFIRMED,
    QUEUE_PRIORITY_REVIEW_NEEDED,
    QUEUE_PRIORITY_REVIEW_OVERRIDDEN,
    QUEUE_PRIORITY_REVIEW_REJECTED,
)


def _build_surface(keys: list[str]) -> dict[str, Any]:
    entries = []
    for i, key in enumerate(keys):
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": i == 0,
            "final_reel_rank": i + 1,
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "concise_decision_rationale": f"Rationale for {key}.",
        })
    return {"all_review_entries": entries}


def _build_actions(keys: list[str]) -> dict[str, Any]:
    records = []
    for i, key in enumerate(keys):
        status = "unreviewed"
        if key == "a":
            status = "approved"
        elif key == "b":
            status = "rejected"
        elif key == "c":
            status = "overridden_for_export"

        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": status,
            "original_selected_for_export": i == 0,
            "effective_selected_for_export": i == 0 or key == "c",
            "refined_candidate_confidence": 0.9 - i * 0.1,
            "final_reel_rank": i + 1,
        })
    return {"all_review_actions": records}


class TestBatch90ReviewQueue:
    """Test review queue prioritization and delta detection."""

    def test_pending_items_sorted_first(self):
        """Confirm pending review candidates are surfaced first."""
        surface = _build_surface(["a", "b", "c", "d"])
        # Make d unreviewed (not in keys a,b,c which have statuses)
        actions = _build_actions(["a", "b", "c", "d"])

        queue = build_review_queue(surface, actions)

        # First entry should be pending (d)
        pending = queue["pending_review"]
        assert len(pending) >= 1
        assert pending[0]["representative_candidate_key"] == "d"

        # All queue entries should be ordered by priority
        all_entries = queue["all_queue_entries"]
        pending_indices = [i for i, e in enumerate(all_entries) if e["queue_priority"] == QUEUE_PRIORITY_REVIEW_NEEDED]
        confirmed_indices = [i for i, e in enumerate(all_entries) if e["queue_priority"] == QUEUE_PRIORITY_REVIEW_CONFIRMED]

        if pending_indices and confirmed_indices:
            assert max(pending_indices) < min(confirmed_indices)

    def test_confirmed_rejected_overridden_preserved(self):
        """Confirm reviewed states are correctly categorized."""
        surface = _build_surface(["a", "b", "c"])
        actions = _build_actions(["a", "b", "c"])

        queue = build_review_queue(surface, actions)

        approved_keys = [e["representative_candidate_key"] for e in queue["review_confirmed"]]
        rejected_keys = [e["representative_candidate_key"] for e in queue["review_rejected"]]
        overridden_keys = [e["representative_candidate_key"] for e in queue["review_overridden"]]

        assert "a" in approved_keys
        assert "b" in rejected_keys
        assert "c" in overridden_keys

    def test_new_candidates_detected(self):
        """Confirm new candidates are flagged."""
        # Previous state with a, b
        previous = {
            "all_review_actions": [
                {"representative_candidate_key": "a", "original_selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.9},
                {"representative_candidate_key": "b", "original_selected_for_export": False, "final_reel_rank": 2, "refined_candidate_confidence": 0.8},
            ]
        }

        # Current state with a, b, c (c is new)
        surface = _build_surface(["a", "b", "c"])
        actions = _build_actions(["a", "b", "c"])

        queue = build_review_queue(surface, actions, previous_state=previous)

        # c should be flagged as newly added
        deltas = queue["deltas"]
        assert "c" in deltas["new_candidates"]
        assert "a" not in deltas["new_candidates"]
        assert "b" not in deltas["new_candidates"]

        # c should have newly_added_candidate in delta_reasons
        c_entry = next(e for e in queue["all_queue_entries"] if e["representative_candidate_key"] == "c")
        assert "newly_added_candidate" in c_entry["delta_reasons"]
        assert c_entry["changed_since_last_run"] is True

    def test_material_confidence_change_detected(self):
        """Confirm material confidence changes are flagged."""
        # Previous state with a at confidence 0.9
        previous = {
            "all_review_actions": [
                {"representative_candidate_key": "a", "original_selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.9},
            ]
        }

        # Current state with a at confidence 0.7 (0.20 change)
        surface = {"all_review_entries": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.7}]}
        actions = {"all_review_actions": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "review_status": "unreviewed", "original_selected_for_export": True, "effective_selected_for_export": True, "refined_candidate_confidence": 0.7, "final_reel_rank": 1}]}

        queue = build_review_queue(surface, actions, previous_state=previous)

        # a should have material confidence change
        deltas = queue["deltas"]
        assert "a" in deltas["material_changes"]
        assert "confidence_changed_materially" in deltas["material_changes"]["a"]

    def test_machine_decision_change_detected(self):
        """Confirm machine decision changes are flagged."""
        # Previous state with a originally selected
        previous = {
            "all_review_actions": [
                {"representative_candidate_key": "a", "original_selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.9},
            ]
        }

        # Current state with a originally excluded (pipeline changed)
        surface = {"all_review_entries": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "selected_for_export": False, "final_reel_rank": 2, "refined_candidate_confidence": 0.9}]}
        actions = {"all_review_actions": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "review_status": "unreviewed", "original_selected_for_export": False, "effective_selected_for_export": False, "refined_candidate_confidence": 0.9, "final_reel_rank": 2}]}

        queue = build_review_queue(surface, actions, previous_state=previous)

        # a should have machine_decision_changed
        deltas = queue["deltas"]
        assert "a" in deltas["material_changes"]
        assert "machine_decision_changed" in deltas["material_changes"]["a"]

    def test_removed_candidates_detected(self):
        """Confirm removed candidates are explicitly handled."""
        # Previous state with a, b, c
        previous = {
            "all_review_actions": [
                {"representative_candidate_key": "a", "original_selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.9},
                {"representative_candidate_key": "b", "original_selected_for_export": False, "final_reel_rank": 2, "refined_candidate_confidence": 0.8},
                {"representative_candidate_key": "c", "original_selected_for_export": False, "final_reel_rank": 3, "refined_candidate_confidence": 0.7},
            ]
        }

        # Current state with only a, c (b removed)
        surface = _build_surface(["a", "c"])
        actions = _build_actions(["a", "c"])

        queue = build_review_queue(surface, actions, previous_state=previous)

        # b should be flagged as removed
        deltas = queue["deltas"]
        assert "b" in deltas["removed_candidates"]

    def test_deterministic_queue_ordering(self):
        """Confirm deterministic queue ordering."""
        # Without previous state, all candidates are "newly_added"
        # newly_added priority (1) > all review status priorities for reviewed items
        # which become material_change (2)
        # unreviewed newly_added stays as newly_added (1)

        surface = _build_surface(["a", "b", "c", "d"])
        actions = _build_actions(["a", "b", "c", "d"])

        queue = build_review_queue(surface, actions)
        keys = [e["representative_candidate_key"] for e in queue["all_queue_entries"]]

        # d is unreviewed newly_added (priority newly_added=1, rank=4)
        # a,b,c are reviewed newly_added → material_change (priority 2, ranks 1,2,3)
        # Within same priority, sorted by rank then key
        assert keys[0] == "d"  # newly_added first (only unreviewed one)
        # Then material_change sorted by rank: a(1), b(2), c(3)
        assert keys[1] == "a"
        assert keys[2] == "b"
        assert keys[3] == "c"

    def test_unchanged_reviewed_sinks_lower(self):
        """Confirm unchanged reviewed candidates have lower priority."""
        previous = {
            "all_review_actions": [
                {"representative_candidate_key": "a", "original_selected_for_export": True, "final_reel_rank": 1, "refined_candidate_confidence": 0.9},
                {"representative_candidate_key": "b", "original_selected_for_export": False, "final_reel_rank": 2, "refined_candidate_confidence": 0.8},
            ]
        }

        surface = _build_surface(["a", "b"])
        actions = _build_actions(["a", "b"])

        queue = build_review_queue(surface, actions, previous_state=previous)

        # a (approved) should be confirmed
        a_entry = next(e for e in queue["all_queue_entries"] if e["representative_candidate_key"] == "a")
        assert a_entry["queue_priority"] == QUEUE_PRIORITY_REVIEW_CONFIRMED
        assert a_entry["changed_since_last_run"] is False

        # b (rejected) should be rejected
        b_entry = next(e for e in queue["all_queue_entries"] if e["representative_candidate_key"] == "b")
        assert b_entry["queue_priority"] == QUEUE_PRIORITY_REVIEW_REJECTED
        assert b_entry["changed_since_last_run"] is False

    def test_review_queue_entry_structure(self):
        """Confirm each queue entry has all required fields."""
        surface = _build_surface(["a"])
        actions = {"all_review_actions": [{"representative_candidate_key": "a", "representative_candidate_label": "Player a", "review_status": "unreviewed", "original_selected_for_export": True, "effective_selected_for_export": True, "refined_candidate_confidence": 0.9, "final_reel_rank": 1}]}

        queue = build_review_queue(surface, actions)

        entry = queue["all_queue_entries"][0]
        required_fields = [
            "representative_candidate_key",
            "representative_candidate_label",
            "review_state",
            "queue_priority",
            "changed_since_last_run",
            "delta_reasons",
            "selected_for_export",
            "effective_selected_for_export",
            "confidence",
            "rank",
            "rationale",
        ]
        for field in required_fields:
            assert field in entry, f"Missing field: {field}"

    def test_load_previous_review_state(self, tmp_path: Path):
        """Confirm loading previous state works correctly."""
        # Write valid file
        valid_data = {"all_review_actions": []}
        valid_path = tmp_path / "review_actions_summary.json"
        valid_path.write_text(json.dumps(valid_data), encoding="utf-8")

        loaded = load_previous_review_state(valid_path)
        assert loaded is not None
        assert "all_review_actions" in loaded

        # Non-existent file
        assert load_previous_review_state(tmp_path / "nonexistent.json") is None

        # Invalid JSON
        invalid_path = tmp_path / "invalid.json"
        invalid_path.write_text("not json", encoding="utf-8")
        assert load_previous_review_state(invalid_path) is None

    def test_summary_stats(self):
        """Confirm summary stats are accurate."""
        surface = _build_surface(["a", "b", "c", "d", "e"])
        actions = _build_actions(["a", "b", "c", "d", "e"])

        queue = build_review_queue(surface, actions)
        stats = queue["summary"]

        # Without previous state, all 5 are "new candidates"
        # d,e are unreviewed newly_added; a,b,c are reviewed newly_added
        assert stats["new_candidates_count"] == 5  # all are new without previous state
        assert stats["pending_count"] == 2  # d, e are unreviewed
        assert stats["confirmed_count"] == 1  # a
        assert stats["rejected_count"] == 1  # b
        assert stats["overridden_count"] == 1  # c
        # needs_attention = pending + new_candidates + material_changes = 2 + 5 + 0 = 7
        assert stats["needs_attention_count"] == 7
