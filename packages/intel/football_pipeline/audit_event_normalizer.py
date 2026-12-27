"""
Audit Event Normalizer — Batch 108

Converts all audit-bearing sources into a shared, normalized event format.
Deterministic, one event per meaningful source row.
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig


def normalize_audit_events(
    *,
    review_action_log: dict[str, Any] | None = None,
    review_session_history: dict[str, Any] | None = None,
    execution_history_lines: list[dict[str, Any]] | None = None,
    rollback_history_lines: list[dict[str, Any]] | None = None,
    outcome_tracking: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Convert all audit sources into normalized events."""
    if config is None:
        config = PipelineConfig()
    if not config.audit_event_normalizer_enabled:
        return {
            "normalized_events": [],
            "blockers": [{"reason": "audit_event_normalizer_disabled"}],
            "summary_stats": {},
        }

    events: list[dict[str, Any]] = []

    # 1. Review action log events.
    if config.include_review_action_events_in_timeline and review_action_log:
        for action in review_action_log.get("action_events", []):
            events.append({
                "event_id": f"evt_{action.get('action_event_id', uuid.uuid4().hex[:12])}",
                "event_type": "review_action_applied",
                "event_time": action.get("applied_at"),
                "event_source": "review_action_log",
                "reviewer_id": action.get("reviewer_id"),
                "candidate_key": action.get("representative_candidate_key"),
                "session_id": action.get("session_id"),
                "execution_id": None,
                "rollback_execution_id": None,
                "parent_event_id": None,
                "severity": "info",
                "event_summary": f"Reviewer {action.get('reviewer_id', 'unknown')} applied {action.get('action_name', 'action')} to {action.get('representative_candidate_key', 'candidate')}.",
                "event_details": {
                    "action_name": action.get("action_name"),
                    "before_state": action.get("before_state"),
                    "after_state": action.get("after_state"),
                },
            })

    # 2. Session history events.
    if config.include_session_events_in_timeline and review_session_history:
        for session in review_session_history.get("history_entries", []):
            events.append({
                "event_id": f"sess_{session.get('session_id', uuid.uuid4().hex[:12])}",
                "event_type": "review_session_completed",
                "event_time": session.get("session_completed_at"),
                "event_source": "review_session_history",
                "reviewer_id": session.get("reviewer_id"),
                "candidate_key": None,
                "session_id": session.get("session_id"),
                "execution_id": None,
                "rollback_execution_id": None,
                "parent_event_id": None,
                "severity": "info",
                "event_summary": f"Session {session.get('session_id', 'unknown')} completed with {len(session.get('changed_reels', []))} changed reels.",
                "event_details": {
                    "changed_reels": session.get("changed_reels", []),
                    "applied_actions": session.get("applied_actions", []),
                },
            })

    # 3. Execution history events.
    if config.include_execution_events_in_timeline and execution_history_lines:
        for line in execution_history_lines:
            events.append({
                "event_id": f"exec_{line.get('execution_id', uuid.uuid4().hex[:12])}",
                "event_type": "receipt_execution_completed",
                "event_time": line.get("timestamp"),
                "event_source": "execution_history",
                "reviewer_id": line.get("reviewer_id"),
                "candidate_key": None,
                "session_id": line.get("session_id"),
                "execution_id": line.get("execution_id"),
                "rollback_execution_id": None,
                "parent_event_id": None,
                "severity": "important",
                "event_summary": f"Execution {line.get('execution_id', 'unknown')} applied {line.get('actions_executed_count', 0)} actions.",
                "event_details": {
                    "actions_executed_count": line.get("actions_executed_count"),
                    "actions_blocked_count": line.get("actions_blocked_count"),
                    "effective_export_changed": line.get("effective_export_changed"),
                    "mutation_ids": line.get("mutation_ids", []),
                },
            })

    # 4. Rollback history events.
    if config.include_rollback_events_in_timeline and rollback_history_lines:
        for line in rollback_history_lines:
            events.append({
                "event_id": f"rb_{line.get('rollback_execution_id', uuid.uuid4().hex[:12])}",
                "event_type": "receipt_rollback_completed",
                "event_time": line.get("timestamp"),
                "event_source": "rollback_history",
                "reviewer_id": line.get("rollback_requested_by"),
                "candidate_key": None,
                "session_id": None,
                "execution_id": None,
                "rollback_execution_id": line.get("rollback_execution_id"),
                "parent_event_id": None,
                "severity": "high",
                "event_summary": f"Rollback {line.get('rollback_execution_id', 'unknown')} restored {line.get('rollback_targets_executed_count', 0)} mutations.",
                "event_details": {
                    "source_execution_receipt_id": line.get("source_execution_receipt_id"),
                    "rollback_targets_executed_count": line.get("rollback_targets_executed_count"),
                    "effective_export_changed": line.get("effective_export_changed"),
                    "source_mutation_ids": line.get("source_mutation_ids", []),
                },
            })

    # 5. Outcome tracking summary events.
    if config.include_outcome_events_in_timeline and outcome_tracking:
        outcome = outcome_tracking.get("outcome_tracking", {})
        if outcome and outcome.get("operation_type") != "no_op":
            event_type = "outcome_no_effect"
            classification = outcome.get("outcome_classification", "no_effect")
            if classification == "material_export_change":
                event_type = "outcome_material_export_change"
                severity = "important"
            elif classification == "review_state_change_only":
                event_type = "outcome_review_state_change"
                severity = "info"
            elif classification == "assignment_only_change":
                event_type = "outcome_assignment_change"
                severity = "info"
            elif classification == "annotation_only_change":
                event_type = "outcome_annotation_change"
                severity = "info"
            elif classification == "rollback_restoration":
                event_type = "outcome_review_state_change"
                severity = "high"
            else:
                severity = "info"

            events.append({
                "event_id": f"outcome_{outcome.get('source_execution_receipt_id', uuid.uuid4().hex[:12])}",
                "event_type": event_type,
                "event_time": None,
                "event_source": "outcome_tracking",
                "reviewer_id": outcome.get("source_rollback_execution_id"),
                "candidate_key": None,
                "session_id": None,
                "execution_id": outcome.get("source_execution_receipt_id"),
                "rollback_execution_id": outcome.get("source_rollback_execution_id"),
                "parent_event_id": None,
                "severity": severity,
                "event_summary": outcome.get("outcome_rationale", "Outcome tracking recorded changes."),
                "event_details": {
                    "operation_type": outcome.get("operation_type"),
                    "outcome_classification": outcome.get("outcome_classification"),
                    "net_effect_summary": outcome.get("net_effect_summary"),
                },
            })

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

    events.sort(
        key=lambda e: (
            e.get("event_time") or "zzz",
            type_order.get(e.get("event_type", ""), 99),
            e.get("event_id", ""),
        )
    )

    # Apply caps.
    if config.max_unified_audit_events > 0:
        events = events[:config.max_unified_audit_events]

    return {
        "normalized_events": events,
        "blockers": [],
        "summary_stats": {
            "total_normalized_events": len(events),
        },
    }
