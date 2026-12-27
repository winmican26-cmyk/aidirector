"""
Batch 100: Reviewer Performance Analytics Tests

Tests analytics summary generation, action counts, rate computation,
behavior profile assignment, confidence-aware anomaly counts,
deterministic ordering, artifact writing, and backward compatibility.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.reviewer_performance_analytics import build_reviewer_performance_analytics


def _make_action_log(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"action_events": events, "summary_stats": {"total_events": len(events)}}


def _make_actions(keys: list[str], status_map: dict[str, str] | None = None, selected_map: dict[str, bool] | None = None, effective_map: dict[str, bool] | None = None) -> dict[str, Any]:
    records = []
    for key in keys:
        records.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "review_status": (status_map or {}).get(key, "unreviewed"),
            "original_selected_for_export": (selected_map or {}).get(key, key == "a"),
            "effective_selected_for_export": (effective_map or {}).get(key, key == "a"),
            "assigned_reviewer_id": None,
            "last_reviewer_id": None,
            "last_review_action_at": None,
            "final_reel_rank": 1,
            "pinned": False,
        })
    return {"all_review_actions": records}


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


def _make_decision_audit(keys: list[str]) -> dict[str, Any]:
    decisions = []
    for key in keys:
        decisions.append({
            "representative_candidate_key": key,
            "representative_candidate_label": f"Player {key}",
            "selected_for_export": key == "a",
            "final_reel_rank": 1,
            "final_reel_score": 0.8,
            "refined_candidate_confidence": 0.70,
            "status_impact": "selected" if key == "a" else "excluded",
            "downstream_effect": "high",
            "exclusion_reason": None,
            "concise_decision_rationale": "Rationale.",
        })
    return {"all_decisions": decisions, "total_candidates": len(keys)}


class TestBatch100ReviewerPerformanceAnalytics:
    """Test reviewer performance analytics."""

    def test_analytics_summary_generates(self):
        """Confirm analytics summary generates with expected structure."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        actions = _make_actions(["a"])
        surface = _make_surface(["a"])
        audit = _make_decision_audit(["a"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        assert len(result["reviewer_analytics"]) >= 1
        entry = result["reviewer_analytics"][0]
        assert "reviewer_id" in entry
        assert "total_action_events" in entry
        assert "reviewer_activity_band" in entry
        assert "reviewer_behavior_profile" in entry
        assert "analytics_rationale" in entry

    def test_action_counts_correct(self):
        """Confirm approve/reject/override/pin/note counts are accurate."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "reject", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "override_for_export", "session_id": "s1"},
            {"representative_candidate_key": "d", "reviewer_id": "r1", "action_name": "pin", "session_id": "s2"},
            {"representative_candidate_key": "e", "reviewer_id": "r1", "action_name": "add_note", "session_id": "s2"},
        ])
        actions = _make_actions(["a", "b", "c", "d", "e"])
        surface = _make_surface(["a", "b", "c", "d", "e"])
        audit = _make_decision_audit(["a", "b", "c", "d", "e"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        r1 = [e for e in result["reviewer_analytics"] if e["reviewer_id"] == "r1"][0]
        assert r1["approve_count"] == 1
        assert r1["reject_count"] == 1
        assert r1["override_for_export_count"] == 1
        assert r1["pin_count"] == 1
        assert r1["note_count"] == 1

    def test_rates_computed_correctly(self):
        """Confirm confirmation_rate, override_rate, rejection_rate are accurate."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "reject", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "override_for_export", "session_id": "s1"},
            {"representative_candidate_key": "d", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        actions = _make_actions(["a", "b", "c", "d"], selected_map={"a": True, "b": False, "c": False, "d": True})
        surface = _make_surface(["a", "b", "c", "d"])
        audit = _make_decision_audit(["a", "b", "c", "d"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        r1 = [e for e in result["reviewer_analytics"] if e["reviewer_id"] == "r1"][0]
        # 4 decision actions: 2 approves, 1 reject, 1 override
        assert r1["confirmation_rate"] > 0
        assert r1["override_rate"] == 0.25  # 1/4
        assert r1["rejection_rate"] == 0.25  # 1/4

    def test_behavior_profile_assigned_correctly(self):
        """Confirm machine_aligned vs aggressive_overrider profiles are assigned."""
        cfg = PipelineConfig(
            reviewer_performance_analytics_enabled=True,
            minimum_events_for_reviewer_profile=5,
        )
        # Machine-aligned reviewer: mostly approves machine-selected reels.
        keys = [f"item_{i}" for i in range(6)]
        sel_map = {k: True for k in keys}
        log = _make_action_log([
            {"representative_candidate_key": k, "reviewer_id": "aligned", "action_name": "approve", "session_id": "s1"}
            for k in keys
        ])
        actions = _make_actions(keys, selected_map=sel_map)
        surface = _make_surface(keys, selected_map=sel_map)
        audit = _make_decision_audit(keys)

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        aligned = [e for e in result["reviewer_analytics"] if e["reviewer_id"] == "aligned"][0]
        assert aligned["reviewer_behavior_profile"] == "machine_aligned"

    def test_high_confidence_rejects_counted(self):
        """Confirm rejecting high-confidence reels is counted."""
        cfg = PipelineConfig(
            reviewer_performance_analytics_enabled=True,
            reviewer_high_confidence_threshold=0.70,
        )
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "reject", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "reject", "session_id": "s1"},
        ])
        actions = _make_actions(["a", "b"])
        surface = _make_surface(["a", "b"], conf_map={"a": 0.85, "b": 0.75})
        audit = _make_decision_audit(["a", "b"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        r1 = [e for e in result["reviewer_analytics"] if e["reviewer_id"] == "r1"][0]
        assert r1["high_confidence_reject_count"] == 2

    def test_low_confidence_approves_counted(self):
        """Confirm approving low-confidence reels is counted."""
        cfg = PipelineConfig(
            reviewer_performance_analytics_enabled=True,
            reviewer_low_confidence_threshold=0.40,
        )
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "override_for_export", "session_id": "s1"},
        ])
        actions = _make_actions(["a", "b"])
        surface = _make_surface(["a", "b"], conf_map={"a": 0.30, "b": 0.25})
        audit = _make_decision_audit(["a", "b"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        r1 = [e for e in result["reviewer_analytics"] if e["reviewer_id"] == "r1"][0]
        assert r1["low_confidence_approve_count"] == 2

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same ordering."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r2", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "b", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
            {"representative_candidate_key": "c", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        actions = _make_actions(["a", "b", "c"])
        surface = _make_surface(["a", "b", "c"])
        audit = _make_decision_audit(["a", "b", "c"])

        r1 = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)
        r2 = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        ids1 = [e["reviewer_id"] for e in r1["reviewer_analytics"]]
        ids2 = [e["reviewer_id"] for e in r2["reviewer_analytics"]]
        assert ids1 == ids2

    def test_artifact_written(self, tmp_path: Path):
        """Confirm reviewer_performance_analytics_summary.json written."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=True)
        log = _make_action_log([
            {"representative_candidate_key": "a", "reviewer_id": "r1", "action_name": "approve", "session_id": "s1"},
        ])
        actions = _make_actions(["a"])
        surface = _make_surface(["a"])
        audit = _make_decision_audit(["a"])

        result = build_reviewer_performance_analytics(log, actions, surface, audit, config=cfg)

        from football_pipeline.io import write_reviewer_performance_analytics_summary
        write_reviewer_performance_analytics_summary(tmp_path / "reviewer_performance_analytics_summary.json", result)

        data = json.loads((tmp_path / "reviewer_performance_analytics_summary.json").read_text(encoding="utf-8"))
        assert "reviewer_analytics" in data
        assert "summary_stats" in data

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(reviewer_performance_analytics_enabled=False)
        result = build_reviewer_performance_analytics({}, {}, {}, {}, config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "reviewer_performance_analytics_disabled"
        assert result["reviewer_analytics"] == []
