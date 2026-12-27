"""
Unified Audit Timeline — Batch 108

Sorts, groups, and summarizes normalized audit events into one deterministic chronological timeline.
Single-source audit narrative for operators, debugging, and future UI.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_unified_audit_timeline(
    normalized_events: list[dict[str, Any]],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build unified audit timeline from normalized events."""
    if config is None:
        config = PipelineConfig()
    if not config.unified_audit_timeline_enabled:
        return {
            "timeline": None,
            "blockers": [{"reason": "unified_audit_timeline_disabled"}],
            "summary_stats": {},
        }

    if not normalized_events:
        return {
            "timeline": None,
            "blockers": [{"reason": "no_normalized_events_available"}],
            "summary_stats": {},
        }

    timeline_events = list(normalized_events)

    # Deterministic ordering: by event_time (nulls last), then event_type precedence, then event_id.
    type_order = {
        "review_action_applied": 0,
        "review_session_completed": 1,
        "receipt_execution_completed": 2,
        "receipt_rollback_completed": 3,
        "outcome_material_export_change": 4,
        "outcome_review_state_change": 5,
        "outcome_assignment_change": 6,
        "outcome_annotation_change": 7,
        "outcome_no_effect": 8,
    }

    timeline_events.sort(
        key=lambda e: (
            e.get("event_time") or "zzz",
            type_order.get(e.get("event_type", ""), 99),
            e.get("event_id", ""),
        )
    )

    # Group by type.
    events_by_type: dict[str, list[str]] = {}
    events_by_reviewer: dict[str, list[str]] = {}
    events_by_candidate: dict[str, list[str]] = {}

    total_review_actions = 0
    total_sessions = 0
    total_executions = 0
    total_rollbacks = 0
    total_material_outcomes = 0

    for event in timeline_events:
        event_id = event.get("event_id", "")
        event_type = event.get("event_type", "")
        reviewer_id = event.get("reviewer_id")
        candidate_key = event.get("candidate_key")

        # Type grouping.
        events_by_type.setdefault(event_type, []).append(event_id)

        # Reviewer grouping.
        if reviewer_id:
            events_by_reviewer.setdefault(str(reviewer_id), []).append(event_id)

        # Candidate grouping.
        if candidate_key:
            events_by_candidate.setdefault(str(candidate_key), []).append(event_id)

        # Counts.
        if event_type == "review_action_applied":
            total_review_actions += 1
        elif event_type == "review_session_completed":
            total_sessions += 1
        elif event_type == "receipt_execution_completed":
            total_executions += 1
        elif event_type == "receipt_rollback_completed":
            total_rollbacks += 1
        elif event_type in ("outcome_material_export_change", "outcome_review_state_change"):
            total_material_outcomes += 1

    # Apply per-candidate and per-reviewer caps.
    if config.max_audit_events_per_candidate > 0:
        for key in events_by_candidate:
            events_by_candidate[key] = events_by_candidate[key][:config.max_audit_events_per_candidate]
    if config.max_audit_events_per_reviewer > 0:
        for key in events_by_reviewer:
            events_by_reviewer[key] = events_by_reviewer[key][:config.max_audit_events_per_reviewer]

    # Find earliest/latest event times.
    times = [e.get("event_time") for e in timeline_events if e.get("event_time")]
    earliest = min(times) if times else None
    latest = max(times) if times else None

    timeline = {
        "timeline_events": timeline_events,
        "events_by_type": events_by_type,
        "events_by_reviewer": events_by_reviewer,
        "events_by_candidate": events_by_candidate,
        "timeline_summary": {
            "total_events": len(timeline_events),
            "total_review_actions": total_review_actions,
            "total_sessions": total_sessions,
            "total_executions": total_executions,
            "total_rollbacks": total_rollbacks,
            "total_material_outcomes": total_material_outcomes,
        },
        "latest_event_time": latest,
        "earliest_event_time": earliest,
    }

    return {
        "timeline": timeline,
        "blockers": [],
        "summary_stats": timeline["timeline_summary"],
    }
