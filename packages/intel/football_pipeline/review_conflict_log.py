"""
Append-Only Review Conflict Log — Batch 94

Records one event per real conflict detected during review sessions.
Never overwrites old entries. Append-only.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig


def load_review_conflict_log(path: str | Path) -> dict[str, Any] | None:
    """Load existing review conflict log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "conflict_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def build_conflict_event_id(session_id: str, candidate_key: str, ordinal: int) -> str:
    """Generate deterministic conflict event ID."""
    return f"conflict_{session_id}_{candidate_key}_{ordinal:04d}"


def append_review_conflict_events(
    existing_log: dict[str, Any] | None,
    *,
    session_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Append one conflict event per conflicted reel in session summary.

    Returns updated log dict.
    """
    if not config.review_conflict_log_enabled:
        return {
            "conflict_events": [],
            "summary_stats": {"total_conflicts": 0, "total_sessions": 0, "total_reviewers": []},
            "blockers": [{"reason": "review_conflict_log_disabled"}],
        }

    # Initialize log if needed.
    if existing_log is None:
        log = {"conflict_events": [], "summary_stats": {"total_conflicts": 0, "total_sessions": 0, "total_reviewers": set()}}
    else:
        log = copy.deepcopy(existing_log)
        if "summary_stats" not in log:
            log["summary_stats"] = {"total_conflicts": 0, "total_sessions": 0, "total_reviewers": set()}
        if "total_reviewers" not in log["summary_stats"]:
            log["summary_stats"]["total_reviewers"] = set()

    session_id = session_summary.get("session_id", "unknown")
    reviewer_id = session_summary.get("reviewer_id", "unknown_reviewer")
    action_timestamp = session_summary.get("session_completed_at", session_summary.get("session_started_at", ""))
    conflicted_reels = session_summary.get("conflicted_reels", [])

    ordinal = len(log["conflict_events"])
    new_events: list[dict[str, Any]] = []

    for conflict in conflicted_reels:
        candidate_key = str(conflict.get("representative_candidate_key") or "")
        event = {
            "conflict_event_id": build_conflict_event_id(session_id, candidate_key, ordinal),
            "session_id": session_id,
            "reviewer_id": reviewer_id,
            "action_name": conflict.get("attempted_action_name", "unknown"),
            "applied_at": action_timestamp,
            "representative_candidate_key": candidate_key,
            "expected_review_revision": conflict.get("expected_review_revision"),
            "actual_review_revision": conflict.get("actual_review_revision"),
            "expected_review_state_hash": conflict.get("expected_review_state_hash"),
            "actual_review_state_hash": conflict.get("actual_review_state_hash"),
            "conflict_reason": conflict.get("conflict_reason"),
            "current_last_reviewer_id": conflict.get("current_last_reviewer_id"),
            "current_last_review_action_at": conflict.get("current_last_review_action_at"),
        }
        new_events.append(event)
        ordinal += 1

    log["conflict_events"].extend(new_events)

    # Trim if max entries configured.
    max_entries = config.max_review_conflict_log_entries
    if max_entries > 0 and len(log["conflict_events"]) > max_entries:
        log["conflict_events"] = log["conflict_events"][-max_entries:]

    # Update summary stats.
    reviewers = set(log["summary_stats"].get("total_reviewers", set()))
    reviewers.add(reviewer_id)
    log["summary_stats"] = {
        "total_conflicts": len(log["conflict_events"]),
        "total_sessions": len(set(e.get("session_id") for e in log["conflict_events"])),
        "total_reviewers": sorted(reviewers),
    }

    return log
