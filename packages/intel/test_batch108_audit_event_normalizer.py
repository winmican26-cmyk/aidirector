"""
Batch 108: Audit Event Normalizer Tests

Tests normalization of review actions, sessions, executions, rollbacks,
outcomes, parent linkage, deterministic ordering, and backward compatibility.
"""
from __future__ import annotations

from typing import Any

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.audit_event_normalizer import normalize_audit_events


def _make_action_log() -> dict[str, Any]:
    return {
        "action_events": [
            {
                "action_event_id": "ae_001",
                "session_id": "sess_001",
                "reviewer_id": "r1",
                "action_name": "approve",
                "applied_at": "2025-01-01T10:00:00Z",
                "representative_candidate_key": "a",
                "before_state": {"review_status": "unreviewed"},
                "after_state": {"review_status": "approved"},
            }
        ],
        "summary_stats": {"total_events": 1},
    }


def _make_session_history() -> dict[str, Any]:
    return {
        "history_entries": [
            {
                "session_id": "sess_001",
                "reviewer_id": "r1",
                "session_completed_at": "2025-01-01T10:05:00Z",
                "changed_reels": [{"representative_candidate_key": "a"}],
                "applied_actions": [{"action_name": "approve_all"}],
            }
        ],
        "summary_stats": {"total_sessions": 1},
    }


def _make_exec_history() -> list[dict[str, Any]]:
    return [
        {
            "execution_history_id": "eh_001",
            "execution_id": "exec_001",
            "reviewer_id": "r1",
            "actions_executed_count": 2,
            "actions_blocked_count": 0,
            "effective_export_changed": True,
            "mutation_ids": ["mut_001"],
            "timestamp": "2025-01-01T11:00:00Z",
        }
    ]


def _make_rb_history() -> list[dict[str, Any]]:
    return [
        {
            "rollback_history_id": "rbh_001",
            "rollback_execution_id": "rb_001",
            "source_execution_receipt_id": "receipt_001",
            "rollback_requested_by": "r1",
            "rollback_applied": True,
            "rollback_targets_executed_count": 1,
            "effective_export_changed": False,
            "source_mutation_ids": ["mut_001"],
            "rollback_mutation_ids": ["rb_mut_001"],
            "timestamp": "2025-01-01T12:00:00Z",
        }
    ]


def _make_outcome_tracking() -> dict[str, Any]:
    return {
        "outcome_tracking": {
            "operation_type": "receipt_execution",
            "source_execution_receipt_id": "receipt_001",
            "outcome_classification": "material_export_change",
            "outcome_rationale": "Execution added 1 reel to export.",
            "net_effect_summary": {"effective_selected_added": 1},
        },
        "summary_stats": {},
    }


class TestBatch108AuditEventNormalizer:
    """Test audit event normalizer."""

    def test_normalizes_review_action_events(self):
        """Confirm review action log events are normalized."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        log = _make_action_log()
        result = normalize_audit_events(review_action_log=log, config=cfg)

        events = result["normalized_events"]
        assert len(events) == 1
        assert events[0]["event_type"] == "review_action_applied"
        assert events[0]["reviewer_id"] == "r1"
        assert events[0]["candidate_key"] == "a"

    def test_normalizes_session_history_events(self):
        """Confirm session history events are normalized."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        hist = _make_session_history()
        result = normalize_audit_events(review_session_history=hist, config=cfg)

        events = result["normalized_events"]
        assert len(events) == 1
        assert events[0]["event_type"] == "review_session_completed"
        assert events[0]["session_id"] == "sess_001"

    def test_normalizes_execution_history_events(self):
        """Confirm execution history events are normalized."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        lines = _make_exec_history()
        result = normalize_audit_events(execution_history_lines=lines, config=cfg)

        events = result["normalized_events"]
        assert len(events) == 1
        assert events[0]["event_type"] == "receipt_execution_completed"
        assert events[0]["execution_id"] == "exec_001"

    def test_normalizes_rollback_history_events(self):
        """Confirm rollback history events are normalized."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        lines = _make_rb_history()
        result = normalize_audit_events(rollback_history_lines=lines, config=cfg)

        events = result["normalized_events"]
        assert len(events) == 1
        assert events[0]["event_type"] == "receipt_rollback_completed"
        assert events[0]["rollback_execution_id"] == "rb_001"

    def test_normalizes_outcome_summary_event(self):
        """Confirm outcome tracking summary is normalized."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        outcome = _make_outcome_tracking()
        result = normalize_audit_events(outcome_tracking=outcome, config=cfg)

        events = result["normalized_events"]
        assert len(events) == 1
        assert "outcome" in events[0]["event_type"]
        assert events[0]["event_type"] == "outcome_material_export_change"

    def test_parent_linkage_set_when_possible(self):
        """Confirm parent linkage is set where source provides IDs."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        # Action log event should have session_id.
        log = _make_action_log()
        result = normalize_audit_events(review_action_log=log, config=cfg)

        events = result["normalized_events"]
        assert events[0].get("session_id") == "sess_001"

    def test_deterministic_ordering(self):
        """Confirm same inputs produce same normalized events."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=True)
        log = _make_action_log()
        hist = _make_session_history()

        r1 = normalize_audit_events(review_action_log=log, review_session_history=hist, config=cfg)
        r2 = normalize_audit_events(review_action_log=log, review_session_history=hist, config=cfg)

        types1 = [e["event_type"] for e in r1["normalized_events"]]
        types2 = [e["event_type"] for e in r2["normalized_events"]]
        assert types1 == types2

    def test_disabled_mode_backward_compatibility(self):
        """Confirm disabled mode returns explicit blocker."""
        cfg = PipelineConfig(audit_event_normalizer_enabled=False)
        result = normalize_audit_events(config=cfg)

        assert len(result["blockers"]) > 0
        assert result["blockers"][0]["reason"] == "audit_event_normalizer_disabled"
        assert result["normalized_events"] == []
