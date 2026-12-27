"""
Append-Only Review Assignment Event Log — Batch 95

Records one event per real assignment mutation (claim, release, refresh,
override, expired-claim-cleared). Never overwrites old entries. Append-only.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from .config import PipelineConfig


def load_review_assignment_log(path: str | Path) -> dict[str, Any] | None:
    """Load existing review assignment log from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        import json
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "assignment_events" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def build_assignment_event_id(session_id: str, candidate_key: str, ordinal: int) -> str:
    """Generate deterministic assignment event ID."""
    return f"assign_evt_{session_id}_{candidate_key}_{ordinal:04d}"


def append_review_assignment_events(
    existing_log: dict[str, Any] | None,
    *,
    session_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Append one assignment event per real assignment mutation in session summary.

    Session summary must include 'assignment_action_results' — a list of dicts
    produced by apply_assignment_action for each attempted assignment action.

    Returns updated log dict.
    """
    if not config.review_assignment_log_enabled:
        return {
            "assignment_events": [],
            "summary_stats": {"total_events": 0, "total_sessions": 0, "total_reviewers": []},
            "blockers": [{"reason": "review_assignment_log_disabled"}],
        }

    # Initialize log if needed.
    if existing_log is None:
        log: dict[str, Any] = {
            "assignment_events": [],
            "summary_stats": {"total_events": 0, "total_sessions": 0, "total_reviewers": set()},
        }
    else:
        log = copy.deepcopy(existing_log)
        if "summary_stats" not in log:
            log["summary_stats"] = {"total_events": 0, "total_sessions": 0, "total_reviewers": set()}
        if "total_reviewers" not in log["summary_stats"]:
            log["summary_stats"]["total_reviewers"] = set()

    session_id = session_summary.get("session_id", "unknown")
    reviewer_id = session_summary.get("reviewer_id", "unknown_reviewer")
    action_timestamp = session_summary.get("session_completed_at", session_summary.get("session_started_at", ""))

    # Collect assignment action results from session summary.
    assignment_results = session_summary.get("assignment_action_results", [])

    ordinal = len(log["assignment_events"])
    new_events: list[dict[str, Any]] = []

    for result in assignment_results:
        # Only log successful or conflict outcomes (not noop/blocked).
        outcome = result.get("action_outcome", "")
        if outcome in ("noop",):
            continue

        candidate_key = str(result.get("representative_candidate_key") or "")
        candidate_label = str(result.get("representative_candidate_label") or candidate_key)
        action_name = str(result.get("action_name") or "unknown")

        before_state = result.get("assignment_state_before", {})
        after_state = result.get("assignment_state_after", {})

        prev_reviewer = before_state.get("assigned_reviewer_id")
        new_reviewer = after_state.get("assigned_reviewer_id")
        prev_status = before_state.get("assignment_status", "unassigned")
        new_status = after_state.get("assignment_status", "unassigned")
        prev_expires = before_state.get("assignment_expires_at")
        new_expires = after_state.get("assignment_expires_at")

        # Build change description.
        if outcome == "success":
            change_desc = f"assignment_{action_name}"
        elif outcome == "conflict":
            change_desc = f"assignment_conflict:{result.get('conflict_reason', 'unknown')}"
        elif outcome == "blocked":
            change_desc = f"assignment_blocked:{result.get('conflict_reason', 'unknown')}"
        else:
            change_desc = f"assignment_{outcome}"

        event = {
            "assignment_event_id": build_assignment_event_id(session_id, candidate_key, ordinal),
            "session_id": session_id,
            "reviewer_id": reviewer_id,
            "action_name": action_name,
            "applied_at": action_timestamp,
            "representative_candidate_key": candidate_key,
            "representative_candidate_label": candidate_label,
            "previous_assigned_reviewer_id": prev_reviewer,
            "new_assigned_reviewer_id": new_reviewer,
            "previous_assignment_status": prev_status,
            "new_assignment_status": new_status,
            "previous_assignment_expires_at": prev_expires,
            "new_assignment_expires_at": new_expires,
            "action_outcome": outcome,
            "conflict_reason": result.get("conflict_reason"),
            "change_description": change_desc,
        }
        new_events.append(event)
        ordinal += 1

    log["assignment_events"].extend(new_events)

    # Trim if max entries configured.
    max_entries = config.max_review_assignment_log_entries
    if max_entries > 0 and len(log["assignment_events"]) > max_entries:
        log["assignment_events"] = log["assignment_events"][-max_entries:]

    # Update summary stats.
    reviewers = set(log["summary_stats"].get("total_reviewers", set()))
    reviewers.add(reviewer_id)
    log["summary_stats"] = {
        "total_events": len(log["assignment_events"]),
        "total_sessions": len(set(e.get("session_id") for e in log["assignment_events"])),
        "total_reviewers": sorted(reviewers),
        "claims_created": sum(1 for e in log["assignment_events"] if e.get("action_name") == "claim_for_review"),
        "claims_released": sum(1 for e in log["assignment_events"] if e.get("action_name") == "release_review_claim"),
        "claims_refreshed": sum(1 for e in log["assignment_events"] if e.get("action_name") == "refresh_review_claim"),
        "claims_overridden": sum(1 for e in log["assignment_events"] if e.get("action_name") == "override_review_claim"),
        "expired_claims_cleared": sum(1 for e in log["assignment_events"] if e.get("action_name") == "clear_expired_claim"),
        "conflicts": sum(1 for e in log["assignment_events"] if e.get("action_outcome") == "conflict"),
    }

    return log
