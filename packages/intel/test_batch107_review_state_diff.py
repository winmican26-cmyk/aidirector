"""
Batch 107: Review State Diff Tests

Tests detection of review_status change, effective_selected_for_export change,
assignment change, annotation change, candidate added/removed, deterministic
ordering, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.review_state_diff import build_review_state_diff


def _make_actions(keys: list[str], status_map: dict[str, str] | None = None, effective_map: dict[str, bool] | None = None, assigned_map: dict[str, str | None] = None, assignment_status_map: dict[str, str] = None, pinned_map: dict[str, bool] = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": (status_map or {}).get(key, "unreviewed"),
            "effective_selected_for_export": (effective_map or {}).get(key, False),
            "original_selected_for_export": False,
            "pinned": (pinned_map or {}).get(key, False),
            "assigned_reviewer_id": (assigned_map or {}).get(key),
            "assignment_status": (assignment_status_map or {}).get(key, "unassigned"),
            "override_selected_for_export": False,
            "reviewer_note": None,
            "last_reviewer_id": None,
            "last_review_action_at": None,
            "annotation_tags": [],
            "annotation_flags": {},
        })
    return {"all_review_actions": records}


class TestBatch107ReviewStateDiff:
    """Test review state diff."""

    def test_detects_review_status_change(self):
        """Confirm review_status change is detected."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        before = _make_actions(["a"], status_map={"a": "unreviewed"})
        after = _make_actions(["a"], status_map={"a": "approved"})

        result = build_review_state_diff(before, after, config=cfg)

        diff = result["state_diff"]
        assert "a" in diff["changed_candidate_keys"]
        assert diff["field_change_counts"].get("review_status", 0) >= 1

    def test_detects_effective_selected_for_export_change(self):
        """Confirm effective_selected_for_export change is detected."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        before = _make_actions(["a"], effective_map={"a": False})
        after = _make_actions(["a"], effective_map={"a": True})

        result = build_review_state_diff(before, after, config=cfg)

        diff = result["state_diff"]
        assert "a" in diff["changed_candidate_keys"]
        assert diff["field_change_counts"].get("effective_selected_for_export", 0) >= 1

    def test_detects_assignment_change(self):
        """Confirm assignment change is detected."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        before = _make_actions(["a"], assigned_map={"a": None}, assignment_status_map={"a": "unassigned"})
        after = _make_actions(["a"], assigned_map={"a": "r1"}, assignment_status_map={"a": "assigned_active"})

        result = build_review_state_diff(before, after, config=cfg)

        diff = result["state_diff"]
        assert "a" in diff["changed_candidate_keys"]
        assert diff["field_change_counts"].get("assigned_reviewer_id", 0) >= 1
        assert diff["field_change_counts"].get("assignment_status", 0) >= 1

    def test_detects_annotation_change(self):
        """Confirm annotation change is detected."""
        cfg = PipelineConfig(review_state_diff_enabled=True, include_annotation_changes_in_outcome_tracking=True)
        before = _make_actions(["a"])
        before["all_review_actions"][0]["annotation_tags"] = []
        after = _make_actions(["a"])
        after["all_review_actions"][0]["annotation_tags"] = ["high_interest"]

        result = build_review_state_diff(before, after, config=cfg)

        diff = result["state_diff"]
        assert "a" in diff["changed_candidate_keys"]
        assert diff["field_change_counts"].get("annotation_tags", 0) >= 1

    def test_detects_candidate_added_removed(self):
        """Confirm candidate added/removed is detected."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        before = _make_actions(["a"])
        after = _make_actions(["a", "b"])

        result = build_review_state_diff(before, after, config=cfg)

        diff = result["state_diff"]
        assert "b" in diff["changed_candidate_keys"]
        # Find the diff entry for b.
        b_diff = [d for d in diff["candidate_diffs"] if d["representative_candidate_key"] == "b"][0]
        assert "candidate_added" in b_diff["changed_fields"]

        # Now test removal.
        result2 = build_review_state_diff(after, before, config=cfg)
        diff2 = result2["state_diff"]
        assert "b" in diff2["changed_candidate_keys"]
        b_diff2 = [d for d in diff2["candidate_diffs"] if d["representative_candidate_key"] == "b"][0]
        assert "candidate_removed" in b_diff2["changed_fields"]

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same diff."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        before = _make_actions(["a", "b", "c"], status_map={"a": "unreviewed", "b": "unreviewed", "c": "unreviewed"})
        after = _make_actions(["a", "b", "c"], status_map={"a": "approved", "b": "unreviewed", "c": "rejected"})

        r1 = build_review_state_diff(before, after, config=cfg)
        r2 = build_review_state_diff(before, after, config=cfg)

        assert r1["state_diff"]["changed_candidate_keys"] == r2["state_diff"]["changed_candidate_keys"]
        assert r1["state_diff"]["summary_stats"] == r2["state_diff"]["summary_stats"]

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(review_state_diff_enabled=False)
        before = _make_actions(["a"])
        after = _make_actions(["a"])

        result = build_review_state_diff(before, after, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "review_state_diff_disabled"
        assert result["state_diff"] is None

    def test_no_state_available_returns_blocker(self):
        """Confirm missing before/after state returns blocker."""
        cfg = PipelineConfig(review_state_diff_enabled=True)
        result = build_review_state_diff({}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "no_before_after_state_available"
