"""
Batch 108: Unified Audit Timeline Tests

Tests merging into ordered timeline, grouping by type/reviewer/candidate,
summary counts, stable timestamp precedence, artifact writing, and backward compatibility.
"""
from __future__ import annotations

from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.unified_audit_timeline import build_unified_audit_timeline


def _make_events() -> list[dict[str, Any]]:
    return [
        {
            "event_id": "evt_a",
            "event_type": "review_action_applied",
            "event_time": "2025-01-01T10:00:00Z",
            "event_source": "action_log",
            "reviewer_id": "r1",
            "candidate_key": "a",
            "session_id": None,
            "execution_id": None,
            "rollback_execution_id": None,
            "parent_event_id": None,
            "severity": "info",
            "event_summary": "Reviewer r1 approved candidate a.",
            "event_details": {},
        },
        {
            "event_id": "sess_001",
            "event_type": "review_session_completed",
            "event_time": "2025-01-01T10:05:00Z",
            "event_source": "session_history",
            "reviewer_id": "r1",
            "candidate_key": None,
            "session_id": "sess_001",
            "execution_id": None,
            "rollback_execution_id": None,
            "parent_event_id": None,
            "severity": "info",
            "event_summary": "Session sess_001 completed.",
            "event_details": {},
        },
        {
            "event_id": "exec_001",
            "event_type": "receipt_execution_completed",
            "event_time": "2025-01-01T11:00:00Z",
            "event_source": "execution_history",
            "reviewer_id": "r1",
            "candidate_key": None,
            "session_id": None,
            "execution_id": "exec_001",
            "rollback_execution_id": None,
            "parent_event_id": None,
            "severity": "important",
            "event_summary": "Execution exec_001 applied 2 actions.",
            "event_details": {},
        },
        {
            "event_id": "outcome_001",
            "event_type": "outcome_material_export_change",
            "event_time": "2025-01-01T11:05:00Z",
            "event_source": "outcome_tracking",
            "reviewer_id": "r1",
            "candidate_key": None,
            "session_id": None,
            "execution_id": "receipt_001",
            "rollback_execution_id": None,
            "parent_event_id": None,
            "severity": "important",
            "event_summary": "Outcome: 1 reel added to export.",
            "event_details": {},
        },
    ]


class TestBatch108UnifiedAuditTimeline:
    """Test unified audit timeline."""

    def test_merges_normalized_events_into_one_ordered_timeline(self):
        """Confirm events are sorted chronologically."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        timeline = result["timeline"]
        times = [e["event_time"] for e in timeline["timeline_events"]]
        assert times == sorted(times)

    def test_groups_by_type_correctly(self):
        """Confirm events_by_type groups correctly."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        by_type = result["timeline"]["events_by_type"]
        assert "review_action_applied" in by_type
        assert "review_session_completed" in by_type
        assert len(by_type["review_action_applied"]) == 1

    def test_groups_by_reviewer_correctly(self):
        """Confirm events_by_reviewer groups correctly."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        by_reviewer = result["timeline"]["events_by_reviewer"]
        assert "r1" in by_reviewer
        assert len(by_reviewer["r1"]) == 4

    def test_groups_by_candidate_correctly(self):
        """Confirm events_by_candidate groups correctly."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        by_candidate = result["timeline"]["events_by_candidate"]
        assert "a" in by_candidate
        assert len(by_candidate["a"]) == 1

    def test_timeline_summary_counts_correct(self):
        """Confirm summary counts are accurate."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        s = result["timeline"]["timeline_summary"]
        assert s["total_events"] == 4
        assert s["total_review_actions"] == 1
        assert s["total_sessions"] == 1
        assert s["total_executions"] == 1
        assert s["total_material_outcomes"] == 1

    def test_identical_timestamps_use_stable_precedence(self):
        """Confirm events with same timestamp use type precedence then event_id."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = [
            {"event_id": "evt_b", "event_type": "receipt_execution_completed", "event_time": "2025-01-01T10:00:00Z", "event_source": "exec", "reviewer_id": "r1", "candidate_key": None, "session_id": None, "execution_id": None, "rollback_execution_id": None, "parent_event_id": None, "severity": "info", "event_summary": "Exec.", "event_details": {}},
            {"event_id": "evt_a", "event_type": "review_action_applied", "event_time": "2025-01-01T10:00:00Z", "event_source": "action", "reviewer_id": "r1", "candidate_key": None, "session_id": None, "execution_id": None, "rollback_execution_id": None, "parent_event_id": None, "severity": "info", "event_summary": "Action.", "event_details": {}},
        ]
        result = build_unified_audit_timeline(events, config=cfg)

        ids = [e["event_id"] for e in result["timeline"]["timeline_events"]]
        # review_action_applied (precedence 0) comes before receipt_execution_completed (precedence 2).
        assert ids == ["evt_a", "evt_b"]

    def test_artifact_written(self, tmp_path):
        """Confirm unified_audit_timeline_summary.json written."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        events = _make_events()
        result = build_unified_audit_timeline(events, config=cfg)

        from football_pipeline.io import write_unified_audit_timeline_summary
        write_unified_audit_timeline_summary(tmp_path / "unified_audit_timeline_summary.json", result)

        import json
        data = json.loads((tmp_path / "unified_audit_timeline_summary.json").read_text(encoding="utf-8"))
        assert "timeline" in data
        assert "timeline_summary" in data["timeline"]

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=False)
        result = build_unified_audit_timeline([], config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "unified_audit_timeline_disabled"
        assert result["timeline"] is None

    def test_no_events_returns_blocker(self):
        """Confirm empty events returns no_normalized_events_available blocker."""
        cfg = PipelineConfig(unified_audit_timeline_enabled=True)
        result = build_unified_audit_timeline([], config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "no_normalized_events_available"
