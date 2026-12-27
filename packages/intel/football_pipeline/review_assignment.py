"""
Review Assignment, Ownership Claims, and Soft-Lock Workflow — Batch 95

Provides reviewer assignment state, soft-lock claim/release/refresh/override
actions, lazy expiration evaluation, and assignment-aware blocking for
review actions.

This does NOT change scoring, ranking, or export logic.
It adds the ownership/claim layer so multiple reviewers can work
without colliding on the same reels.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


# Valid assignment status values.
VALID_ASSIGNMENT_STATUSES = {
    "unassigned",
    "assigned_active",
    "assigned_released",
    "assigned_expired",
    "assigned_overridden",
}

# Valid assignment action names.
VALID_ASSIGNMENT_ACTIONS = {
    "claim_for_review",
    "release_review_claim",
    "refresh_review_claim",
    "override_review_claim",
    "clear_expired_claim",
}

# Assignment-aware conflict reasons.
CONFLICT_CLAIMED_BY_OTHER = "claimed_by_other_reviewer"
CONFLICT_CLAIM_EXPIRED = "claim_expired"
CONFLICT_CLAIM_MISSING = "claim_missing_for_required_assignment_mode"
CONFLICT_CLAIM_OVERRIDE_REQUIRED = "claim_override_required"
CONFLICT_CLAIM_OVERRIDE_NOT_ALLOWED = "claim_override_not_allowed"


def _now_timestamp(now_value: str | None, config: PipelineConfig) -> str:
    """Resolve timestamp for assignment operations."""
    if now_value:
        return now_value
    # Fallback to UTC ISO — same pattern as review_identity
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_iso_timestamp(ts: str) -> float:
    """Parse ISO timestamp to epoch seconds for comparison."""
    from datetime import datetime, timezone
    try:
        # Handle both 'Z' suffix and '+00:00'
        clean = ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError):
        return 0.0


def evaluate_assignment_state(
    record: dict[str, Any],
    *,
    reviewer_id: str,
    now_value: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Evaluate normalized assignment state for a review record.

    Returns dict with:
        assignment_status: current status
        assignment_is_active: bool
        assignment_is_expired: bool
        assignment_owned_by_current_reviewer: bool | None
        assigned_reviewer_id: str | None
        assignment_expires_at: str | None
        effective_status: str (active/expired/unowned/owned_by_other)
    """
    if config is None:
        config = PipelineConfig()

    now_ts = _now_timestamp(now_value, config)
    assigned_reviewer = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"
    expires_at = record.get("assignment_expires_at")

    # Lazy expiration evaluation.
    is_expired = False
    if status == "assigned_active" and expires_at and config.review_soft_lock_enabled:
        expires_epoch = _parse_iso_timestamp(expires_at)
        now_epoch = _parse_iso_timestamp(now_ts)
        if now_epoch > expires_epoch:
            is_expired = True

    is_active = status == "assigned_active" and not is_expired
    owned_by_current = assigned_reviewer == reviewer_id if assigned_reviewer else None

    # Determine effective status.
    if is_active and owned_by_current:
        effective = "owned_by_current"
    elif is_active and not owned_by_current:
        effective = "owned_by_other"
    elif is_expired:
        effective = "expired"
    else:
        effective = "unowned"

    return {
        "assignment_status": status,
        "assignment_is_active": is_active,
        "assignment_is_expired": is_expired,
        "assignment_owned_by_current_reviewer": owned_by_current,
        "assigned_reviewer_id": assigned_reviewer,
        "assignment_expires_at": expires_at,
        "effective_status": effective,
    }


def initialize_assignment_fields(
    record: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Set default unassigned state on a new review record.

    Returns new dict with all assignment fields initialized.
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_assignment_enabled:
        return record

    record = dict(record)
    record["assigned_reviewer_id"] = None
    record["assignment_status"] = "unassigned"
    record["assignment_claimed_at"] = None
    record["assignment_expires_at"] = None
    record["assignment_released_at"] = None
    record["assignment_last_action_at"] = None
    record["assignment_note"] = None
    return record


def apply_assignment_action(
    record: dict[str, Any],
    *,
    action_name: str,
    reviewer_id: str,
    now_value: str | None = None,
    config: PipelineConfig | None = None,
    assignment_note: str | None = None,
) -> dict[str, Any]:
    """Apply a single assignment action to a review record.

    Returns dict with:
        record: updated or unchanged record
        action_outcome: str (success/conflict/noop/blocked)
        conflict_reason: str | None
        assignment_state_before: dict
        assignment_state_after: dict
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_assignment_enabled:
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
            "assignment_state_before": evaluate_assignment_state(record, reviewer_id=reviewer_id, now_value=now_value, config=config),
            "assignment_state_after": evaluate_assignment_state(record, reviewer_id=reviewer_id, now_value=now_value, config=config),
        }

    now_ts = _now_timestamp(now_value, config)
    before_state = evaluate_assignment_state(record, reviewer_id=reviewer_id, now_value=now_ts, config=config)
    record = dict(record)  # Copy

    # Dispatch to specific action handlers.
    if action_name == "claim_for_review":
        result = _apply_claim(record, reviewer_id, now_ts, config, assignment_note)
    elif action_name == "release_review_claim":
        result = _apply_release(record, reviewer_id, now_ts, config, assignment_note)
    elif action_name == "refresh_review_claim":
        result = _apply_refresh(record, reviewer_id, now_ts, config, assignment_note)
    elif action_name == "override_review_claim":
        result = _apply_override(record, reviewer_id, now_ts, config, assignment_note)
    elif action_name == "clear_expired_claim":
        result = _apply_clear_expired(record, reviewer_id, now_ts, config, assignment_note)
    else:
        return {
            "record": record,
            "action_outcome": "blocked",
            "conflict_reason": f"unknown_assignment_action:{action_name}",
            "assignment_state_before": before_state,
            "assignment_state_after": before_state,
        }

    result["assignment_state_before"] = before_state
    after_state = evaluate_assignment_state(result["record"], reviewer_id=reviewer_id, now_value=now_ts, config=config)
    result["assignment_state_after"] = after_state
    return result


def build_assignment_conflict_entry(
    candidate_key: str,
    candidate_label: str,
    attempted_action_name: str,
    conflict_reason: str,
    current_record: dict[str, Any],
    session_id: str | None = None,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Build standardized assignment conflict payload."""
    return {
        "representative_candidate_key": candidate_key,
        "representative_candidate_label": candidate_label,
        "attempted_action_name": attempted_action_name,
        "assignment_conflict_reason": conflict_reason,
        "current_assigned_reviewer_id": current_record.get("assigned_reviewer_id"),
        "current_assignment_status": current_record.get("assignment_status", "unassigned"),
        "current_assignment_expires_at": current_record.get("assignment_expires_at"),
        "session_id": session_id,
        "reviewer_id": reviewer_id,
    }


def should_block_review_action_due_to_assignment(
    record: dict[str, Any],
    *,
    reviewer_id: str,
    now_value: str | None = None,
    action_name: str,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Check if a review action should be blocked due to assignment ownership.

    Returns:
        {
            "blocked": bool,
            "block_reason": str | None,
        }
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_assignment_enabled:
        return {"blocked": False, "block_reason": None}

    if not config.review_assignment_required_for_decision_actions:
        return {"blocked": False, "block_reason": None}

    # Only block decision actions.
    decision_actions = {"approve", "reject", "override_for_export", "undo_override"}
    note_actions = {"pin", "unpin", "add_note"}

    if action_name in note_actions and not config.review_assignment_required_for_note_actions:
        return {"blocked": False, "block_reason": None}

    if action_name not in decision_actions and action_name not in note_actions:
        return {"blocked": False, "block_reason": None}

    now_ts = _now_timestamp(now_value, config)
    assigned_reviewer = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"
    expires_at = record.get("assignment_expires_at")

    # Check lazy expiration.
    is_expired = False
    if status == "assigned_active" and expires_at and config.review_soft_lock_enabled:
        expires_epoch = _parse_iso_timestamp(expires_at)
        now_epoch = _parse_iso_timestamp(now_ts)
        if now_epoch > expires_epoch:
            is_expired = True

    # Unassigned or expired: not blocked.
    if status == "unassigned" or is_expired or status in ("assigned_released", "assigned_expired"):
        return {"blocked": False, "block_reason": None}

    # Owned by current reviewer: not blocked.
    if assigned_reviewer == reviewer_id and status == "assigned_active":
        return {"blocked": False, "block_reason": None}

    # Owned by someone else: blocked.
    if assigned_reviewer and assigned_reviewer != reviewer_id and status == "assigned_active":
        return {
            "blocked": True,
            "block_reason": CONFLICT_CLAIMED_BY_OTHER,
        }

    # Fallback: not blocked.
    return {"blocked": False, "block_reason": None}


# --- Internal action handlers ---


def _compute_expires_at(now_ts: str, config: PipelineConfig) -> str:
    """Compute expiration timestamp from now + duration."""
    from datetime import datetime, timezone, timedelta
    try:
        clean = now_ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        dt = datetime.now(timezone.utc)

    expires = dt + timedelta(minutes=config.review_soft_lock_duration_minutes)
    return expires.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _apply_claim(
    record: dict[str, Any],
    reviewer_id: str,
    now_ts: str,
    config: PipelineConfig,
    note: str | None,
) -> dict[str, Any]:
    """Claim a reel for review.

    Claims succeed if:
    - record is unassigned, released, or expired
    - soft-lock is enabled
    """
    assigned = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"
    expires_at = record.get("assignment_expires_at")

    # Lazy expiration check.
    is_expired = False
    if status == "assigned_active" and expires_at and config.review_soft_lock_enabled:
        expires_epoch = _parse_iso_timestamp(expires_at)
        now_epoch = _parse_iso_timestamp(now_ts)
        if now_epoch > expires_epoch:
            is_expired = True

    # Check if claimable.
    if status == "unassigned" or status == "assigned_released" or is_expired or status == "assigned_expired":
        record["assigned_reviewer_id"] = reviewer_id
        record["assignment_status"] = "assigned_active"
        record["assignment_claimed_at"] = now_ts
        record["assignment_expires_at"] = _compute_expires_at(now_ts, config)
        record["assignment_last_action_at"] = now_ts
        if note:
            record["assignment_note"] = note
        return {
            "record": record,
            "action_outcome": "success",
            "conflict_reason": None,
        }

    # Already actively claimed by same reviewer — noop.
    if assigned == reviewer_id and status == "assigned_active" and not is_expired:
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
        }

    # Claimed by another reviewer — conflict.
    if status == "assigned_active" and assigned and assigned != reviewer_id:
        return {
            "record": record,
            "action_outcome": "conflict",
            "conflict_reason": CONFLICT_CLAIMED_BY_OTHER,
        }

    # Fallback conflict.
    return {
        "record": record,
        "action_outcome": "conflict",
        "conflict_reason": f"claim_blocked_by_status:{status}",
    }


def _apply_release(
    record: dict[str, Any],
    reviewer_id: str,
    now_ts: str,
    config: PipelineConfig,
    note: str | None,
) -> dict[str, Any]:
    """Release an active claim.

    Only current assigned reviewer can release their own active claim.
    """
    assigned = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"

    # Check self-release policy.
    if config.review_assignment_allow_self_release_only:
        if assigned != reviewer_id:
            return {
                "record": record,
                "action_outcome": "blocked",
                "conflict_reason": "release_not_owner",
            }

    if status != "assigned_active" or not assigned:
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
        }

    record["assignment_status"] = "assigned_released"
    record["assignment_released_at"] = now_ts
    record["assignment_last_action_at"] = now_ts
    if note:
        record["assignment_note"] = note
    return {
        "record": record,
        "action_outcome": "success",
        "conflict_reason": None,
    }


def _apply_refresh(
    record: dict[str, Any],
    reviewer_id: str,
    now_ts: str,
    config: PipelineConfig,
    note: str | None,
) -> dict[str, Any]:
    """Refresh an active claim, extending expiration.

    Only current assigned reviewer can refresh.
    """
    assigned = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"

    if assigned != reviewer_id:
        return {
            "record": record,
            "action_outcome": "blocked",
            "conflict_reason": "refresh_not_owner",
        }

    if status != "assigned_active":
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
        }

    record["assignment_expires_at"] = _compute_expires_at(now_ts, config)
    record["assignment_last_action_at"] = now_ts
    if note:
        record["assignment_note"] = note
    return {
        "record": record,
        "action_outcome": "success",
        "conflict_reason": None,
    }


def _apply_override(
    record: dict[str, Any],
    reviewer_id: str,
    now_ts: str,
    config: PipelineConfig,
    note: str | None,
) -> dict[str, Any]:
    """Override another reviewer's claim.

    Only allowed if config enables override.
    """
    if not config.review_assignment_override_enabled:
        return {
            "record": record,
            "action_outcome": "blocked",
            "conflict_reason": CONFLICT_CLAIM_OVERRIDE_NOT_ALLOWED,
        }

    assigned = record.get("assigned_reviewer_id")
    status = record.get("assignment_status", "unassigned") or "unassigned"

    # Can only override active claims by another reviewer.
    if status != "assigned_active" or not assigned or assigned == reviewer_id:
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
        }

    prev_reviewer = assigned
    record["assigned_reviewer_id"] = reviewer_id
    record["assignment_status"] = "assigned_overridden"
    record["assignment_claimed_at"] = now_ts
    record["assignment_expires_at"] = _compute_expires_at(now_ts, config)
    record["assignment_last_action_at"] = now_ts
    record["assignment_note"] = f"override: took over from {prev_reviewer}" + (f" — {note}" if note else "")
    return {
        "record": record,
        "action_outcome": "success",
        "conflict_reason": None,
    }


def _apply_clear_expired(
    record: dict[str, Any],
    reviewer_id: str,
    now_ts: str,
    config: PipelineConfig,
    note: str | None,
) -> dict[str, Any]:
    """Clear an expired claim, marking it assigned_expired."""
    status = record.get("assignment_status", "unassigned") or "unassigned"
    expires_at = record.get("assignment_expires_at")

    # Check if actually expired.
    is_expired = False
    if status == "assigned_active" and expires_at and config.review_soft_lock_enabled:
        expires_epoch = _parse_iso_timestamp(expires_at)
        now_epoch = _parse_iso_timestamp(now_ts)
        if now_epoch > expires_epoch:
            is_expired = True

    if not is_expired:
        return {
            "record": record,
            "action_outcome": "noop",
            "conflict_reason": None,
        }

    record["assignment_status"] = "assigned_expired"
    record["assignment_last_action_at"] = now_ts
    if note:
        record["assignment_note"] = note
    return {
        "record": record,
        "action_outcome": "success",
        "conflict_reason": None,
    }
