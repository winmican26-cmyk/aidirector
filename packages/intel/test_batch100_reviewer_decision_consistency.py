"""
Batch 100: Reviewer Decision Consistency Tests

Tests consistency summary generation, repeated pattern detection,
inconsistency detection, deterministic scoring, flag assignment,
insufficient data handling, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_decision_consistency import build_reviewer_decision_consistency


def _make_action_log(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"action_events": events, "summary_stats": {"total_events": len(events)}}


def _make_surface(keys: list[str], conf_map: dict[str, float] | None = None, selected_map: dict[str, bool] | None = None) -> dict[str, Any]:
    entries = []
    for key in keys:
        entries.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": (selected_map or {}).get(key, key == "a"),
            "final_reel_rank": 1,
            "refined_candidate_confidence": (conf_map or {}).get(key, 0.70),
            "final_reel_score": 0.8,
            "concise_decision_rationale": "Rationale.",
        })
    return {"all_review_entries": entries}


def _make_annotations(keys: list[str], tags_map: dict[str, list[str]] | None = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "annotation_tags": (tags_map or {}).get(key, []),
            "annotation_flags": {},
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": "2025-01-01T00:00:00.000000Z",
            "annotation_updated_at": "2025-01-01T00:00:00.000000Z",
        })
    return {"annotation_records": records}


class TestBatch100ReviewerDecisionConsistency:
    """Test reviewer decision consistency."""

    def test_consistency_summary_generates(self):
        """Confirm consistency summary generates with expected structure."""
        cfg = PipelineConfig(reviewer_decision_consistency_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a"])
        annotations = _make_annotations(["a"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        assert len(result["reviewer_consistency"]) >= 1
        entry = result["reviewer_consistency"][0]
        assert "reviewer_id" in entry
        assert "consistency_score" in entry
        assert "consistency_band" in entry
        assert "consistency_flags" in entry

    def test_repeated_similar_patterns_detected(self):
        """Confirm consistent behavior within same pattern group is detected."""
        cfg = PipelineConfig(
            reviewer_decision_consistency_enabled=True,
            minimum_pattern_group_size_for_consistency=2,
            minimum_events_for_reviewer_profile=2,
        )
        # Same reviewer approves 3 high-confidence machine-selected reels.
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a", "b", "c"], conf_map={"a": 0.85, "b": 0.80, "c": 0.90}, selected_map={"a": True, "b": True, "c": True})
        annotations = _make_annotations(["a", "b", "c"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        r1 = [e for e in result["reviewer_consistency"] if e["reviewer_id"] == "r1"][0]
        # All same pattern (True_high_none) and same decision (confirm).
        assert r1["same_pattern_inconsistent_count"] == 0
        assert r1["consistency_band"] in ("high", "moderate")

    def test_inconsistency_detected_on_similar_cases(self):
        """Confirm mixing approve/reject on same pattern triggers inconsistency."""
        cfg = PipelineConfig(
            reviewer_decision_consistency_enabled=True,
            minimum_pattern_group_size_for_consistency=2,
        )
        # Same reviewer approves some high-confidence but rejects others.
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "reject", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a", "b", "c"], conf_map={"a": 0.85, "b": 0.80, "c": 0.90}, selected_map={"a": True, "b": True, "c": True})
        annotations = _make_annotations(["a", "b", "c"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        r1 = [e for e in result["reviewer_consistency"] if e["reviewer_id"] == "r1"][0]
        assert r1["same_pattern_inconsistent_count"] > 0
        assert r1["consistency_score"] < 1.0

    def test_consistency_score_deterministic(self):
        """Confirm same inputs produce same consistency score."""
        cfg = PipelineConfig(reviewer_decision_consistency_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a", "b"])
        annotations = _make_annotations(["a", "b"])

        r1 = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)
        r2 = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        assert r1["reviewer_consistency"] == r2["reviewer_consistency"]

    def test_flags_assigned_correctly(self):
        """Confirm consistency flags are set based on behavior."""
        cfg = PipelineConfig(
            reviewer_decision_consistency_enabled=True,
            minimum_pattern_group_size_for_consistency=2,
            minimum_events_for_reviewer_profile=2,
        )
        # Consistent high-confidence confirms.
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "d", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a", "b", "c", "d"], conf_map={"a": 0.85, "b": 0.80, "c": 0.90, "d": 0.75}, selected_map={"a": True, "b": True, "c": True, "d": True})
        annotations = _make_annotations(["a", "b", "c", "d"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        r1 = [e for e in result["reviewer_consistency"] if e["reviewer_id"] == "r1"][0]
        # High consistency should have alignment flag.
        assert any("stable" in f for f in r1["consistency_flags"])

    def test_insufficient_data_handled(self):
        """Confirm too few events gives insufficient_data band."""
        cfg = PipelineConfig(
            reviewer_decision_consistency_enabled=True,
            minimum_events_for_reviewer_profile=5,
        )
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a"])
        annotations = _make_annotations(["a"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        r1 = [e for e in result["reviewer_consistency"] if e["reviewer_id"] == "r1"][0]
        assert r1["consistency_band"] == "insufficient_data"

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_decision_consistency_summary.json written."""
        cfg = PipelineConfig(reviewer_decision_consistency_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        surface = _make_surface(["a"])
        annotations = _make_annotations(["a"])

        result = build_reviewer_decision_consistency(log, surface, annotations, config=cfg)

        from football_pipeline.io import write_reviewer_decision_consistency_summary
        write_reviewer_decision_consistency_summary(tmp_path / "reviewer_decision_consistency_summary.json", result)

        data = json.loads((tmp_path / "reviewer_decision_consistency_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_consistency" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_decision_consistency_enabled=False)
        result = build_reviewer_decision_consistency({}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_decision_consistency_disabled"
        assert result["reviewer_consistency"] == []
