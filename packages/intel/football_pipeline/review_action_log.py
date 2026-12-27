"""
Append-Only Review Action Log — Batch 93

Records one event per review mutation (approve, reject, pin, override, etc.).
Never overwrites old entries. Append-only.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig


_TRACKED_LOG_FIELDS = [
    "review_status",
    "pinned",
    "reviewer_note",
    "override_selected_for_export",
    "override_reason",
    "original_selected_for_export",
    "effective_selected_for_export",
    "last_reviewer_id",
    "last_review_action_at",
    "review_created_at",
    "review_updated_at",
]


def load_review_action_log(path: str | Path) -> dict[str, Any] | None:
    """Load existing review action log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "action_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def extract_record_state(record: dict[str, Any]) -> dict[str, Any]:
    """Extract compact tracked state for before/after logging."""
    return {
        field: record.get(field)
        for field in _TRACKED_LOG_FIELDS
    }


def build_action_event_id(session_id: str, candidate_key: str, ordinal: int) -> str:
    """Generate deterministic action event ID."""
    return f"evt_{session_id}_{candidate_key}_{ordinal:04d}"


def append_review_action_events(
    existing_log: dict[str, Any] | None,
    *,
    session_summary: dict[str, Any],
    before_records: list[dict[str, Any]],
    after_records: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Append one log entry per mutated candidate.

    Compares before/after per candidate and only logs entries where
    at least one tracked field actually changed.

    Returns updated log dict.
    """
    if not config.review_action_log_enabled:
        return {
            "action_events": [],
            "summary_stats": {"total_events": 0, "total_sessions": 0, "total_reviewers": 0},
            "blockers": [{"reason": "review_action_log_disabled"}],
        }

    # Initialize log if needed.
    if existing_log is None:
        log = {"action_events": [], "summary_stats": {"total_events": 0, "total_sessions": 0, "total_reviewers": set()}}
    else:
        log = copy.deepcopy(existing_log)
        if "summary_stats" not in log:
            log["summary_stats"] = {"total_events": 0, "total_sessions": 0, "total_reviewers": set()}
        if "total_reviewers" not in log["summary_stats"]:
            log["summary_stats"]["total_reviewers"] = set()

    session_id = session_summary.get("session_id", "unknown")
    reviewer_id = session_summary.get("reviewer_id", "unknown_reviewer")
    action_timestamp = session_summary.get("session_completed_at", session_summary.get("session_started_at", ""))
    applied_actions = session_summary.get("applied_actions", [])
    action_name = applied_actions[0]["action_name"] if applied_actions else "unknown"

    # Build before/after lookups.
    before_by_key: dict[str, dict[str, Any]] = {}
    for rec in before_records:
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            before_by_key[key] = rec

    after_by_key: dict[str, dict[str, Any]] = {}
    for rec in after_records:
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            after_by_key[key] = rec

    # Determine changed candidates.
    all_keys = set(before_by_key.keys()) | set(after_by_key.keys())
    ordinal = len(log["action_events"])
    new_events: list[dict[str, Any]] = []

    for key in sorted(all_keys):
        before = before_by_key.get(key, {})
        after = after_by_key.get(key, {})
        before_state = extract_record_state(before)
        after_state = extract_record_state(after)

        # Only log if something actually changed.
        if before_state == after_state:
            continue

        effective_changed = before.get("effective_selected_for_export") != after.get("effective_selected_for_export")
        change_desc = "effective_export_changed" if effective_changed else "review_state_changed"

        event = {
            "action_event_id": build_action_event_id(session_id, key, ordinal),
            "session_id": session_id,
            "reviewer_id": reviewer_id,
            "action_name": action_name,
            "applied_at": action_timestamp,
            "representative_candidate_key": key,
            "representative_candidate_label": str(after.get("representative_candidate_label") or before.get("representative_candidate_label") or key),
            "before_state": before_state,
            "after_state": after_state,
            "effective_export_changed": effective_changed,
            "change_description": change_desc,
        }
        new_events.append(event)
        ordinal += 1

    log["action_events"].extend(new_events)

    # Trim if max entries configured.
    max_entries = config.max_review_action_log_entries
    if max_entries > 0 and len(log["action_events"]) > max_entries:
        log["action_events"] = log["action_events"][-max_entries:]

    # Update summary stats.
    reviewers = set(log["summary_stats"].get("total_reviewers", set()))
    reviewers.add(reviewer_id)
    log["summary_stats"] = {
        "total_events": len(log["action_events"]),
        "total_sessions": len(set(e.get("session_id") for e in log["action_events"])),
        "total_reviewers": sorted(reviewers),
    }

    return log
