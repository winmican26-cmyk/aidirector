"""
Review Execution Confirmation State — Batch 104

Allows the reviewer to mark each planned action as approved/rejected/deferred
without executing anything. Deterministic. No mutation to review state.
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig

VALID_CONFIRMATION_STATES = {"pending", "approved", "rejected", "deferred", "blocked"}


def initialize_execution_confirmation_state(
    execution_console: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Initialize default pending confirmation state from an execution console."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_confirmation_enabled:
        return {
            "confirmation_state": None,
            "blockers": [{"reason": "review_execution_confirmation_disabled"}],
            "summary_stats": {},
        }

    console = execution_console.get("execution_console")
    if console is None:
        return {
            "confirmation_state": None,
            "blockers": [{"reason": "execution_console_not_available"}],
            "summary_stats": {},
        }

    planned_actions = console.get("planned_actions", [])

    # Initialize all actions as pending.
    action_confirmations: list[dict[str, Any]] = []
    for action in planned_actions:
        initial_state = str(action.get("initial_console_state", "pending_confirmation"))
        # Blocked actions start as blocked, not pending.
        if initial_state == "blocked":
            conf_state = "blocked"
        else:
            conf_state = "pending"

        action_confirmations.append({
            "planned_action_id": action["planned_action_id"],
            "representative_candidate_key": action["representative_candidate_key"],
            "action_name": action["action_name"],
            "safe_for_execution": action.get("safe_for_execution", False),
            "requires_manual_confirmation": action.get("requires_manual_confirmation", False),
            "confirmation_state": conf_state,
            "confirmation_reason": None,
        })

    console_id = console.get("console_id", "")
    reviewer_id = console.get("reviewer_id")

    state = {
        "confirmation_session_id": f"confirm_{uuid.uuid4().hex[:12]}",
        "console_id": console_id,
        "reviewer_id": reviewer_id,
        "confirmation_status": "awaiting_reviewer_input",
        "action_confirmations": action_confirmations,
        "approved_action_ids": [],
        "rejected_action_ids": [],
        "deferred_action_ids": [],
        "ready_to_execute_action_ids": [],
        "confirmation_rationale": "All actions initialized as pending confirmation.",
    }

    return {
        "confirmation_state": state,
        "blockers": [],
        "summary_stats": {
            "total_actions": len(action_confirmations),
            "approved_count": 0,
            "rejected_count": 0,
            "deferred_count": 0,
            "pending_count": len(action_confirmations),
        },
    }


def apply_execution_confirmation_decisions(
    confirmation_state: dict[str, Any],
    decisions: list[dict[str, Any]],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Apply confirmation decisions (approved/rejected/deferred) to confirmation state.

    Each decision dict must contain:
    - planned_action_id (required)
    - confirmation_state: one of approved/rejected/deferred
    - confirmation_reason (optional)

    Does NOT mutate review state. Only updates confirmation tracking.
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_confirmation_enabled:
        return {
            "confirmation_state": None,
            "blockers": [{"reason": "review_execution_confirmation_disabled"}],
            "summary_stats": {},
        }

    state = confirmation_state.get("confirmation_state")
    if state is None:
        return {
            "confirmation_state": None,
            "blockers": [{"reason": "confirmation_state_not_available"}],
            "summary_stats": {},
        }

    action_confirmations = list(state.get("action_confirmations", []))
    approved_ids: list[str] = []
    rejected_ids: list[str] = []
    deferred_ids: list[str] = []
    ready_ids: list[str] = []

    for conf in action_confirmations:
        pa_id = conf["planned_action_id"]
        # Check if there's a decision for this action.
        for decision in decisions:
            if decision.get("planned_action_id") == pa_id:
                new_state = str(decision.get("confirmation_state", "pending"))
                reason = decision.get("confirmation_reason")

                # Validate new state.
                if new_state not in VALID_CONFIRMATION_STATES:
                    new_state = "pending"

                # Blocked/manual-only actions cannot become ready-to-execute just by approval.
                if conf.get("requires_manual_confirmation") and new_state == "approved":
                    # Approved but not executable.
                    conf["confirmation_state"] = "approved"
                    conf["confirmation_reason"] = reason or "approved_but_manual_only"
                    approved_ids.append(pa_id)
                elif conf.get("confirmation_state") == "blocked" and new_state == "approved":
                    # Blocked actions stay blocked.
                    conf["confirmation_state"] = "blocked"
                    conf["confirmation_reason"] = "blocked_action_cannot_be_approved"
                else:
                    conf["confirmation_state"] = new_state
                    conf["confirmation_reason"] = reason
                    if new_state == "approved" and conf.get("safe_for_execution"):
                        ready_ids.append(pa_id)
                        approved_ids.append(pa_id)
                    elif new_state == "approved":
                        approved_ids.append(pa_id)
                    elif new_state == "rejected":
                        rejected_ids.append(pa_id)
                    elif new_state == "deferred":
                        if config.review_execution_console_allow_deferred_actions:
                            deferred_ids.append(pa_id)
                    break  # Apply first matching decision.

        # Track current state.
        current_state = conf.get("confirmation_state", "pending")
        if current_state == "approved" and pa_id not in approved_ids:
            if conf.get("safe_for_execution"):
                ready_ids.append(pa_id)
            approved_ids.append(pa_id)
        elif current_state == "rejected" and pa_id not in rejected_ids:
            rejected_ids.append(pa_id)
        elif current_state == "deferred" and pa_id not in deferred_ids:
            deferred_ids.append(pa_id)
        elif current_state == "approved" and conf.get("safe_for_execution") and pa_id not in ready_ids:
            ready_ids.append(pa_id)

    # Remove duplicates while preserving order.
    approved_ids = list(dict.fromkeys(approved_ids))
    rejected_ids = list(dict.fromkeys(rejected_ids))
    deferred_ids = list(dict.fromkeys(deferred_ids))
    ready_ids = list(dict.fromkeys(ready_ids))

    # Determine confirmation status.
    total = len(action_confirmations)
    pending_count = sum(1 for c in action_confirmations if c.get("confirmation_state") == "pending")
    blocked_count = sum(1 for c in action_confirmations if c.get("confirmation_state") == "blocked")

    if total == 0:
        confirmation_status = "nothing_confirmed"
    elif blocked_count == total:
        confirmation_status = "blocked"
    elif pending_count == total:
        confirmation_status = "awaiting_reviewer_input"
    elif pending_count > 0:
        confirmation_status = "partially_confirmed"
    elif ready_ids:
        confirmation_status = "fully_confirmed_safe_subset"
    elif approved_ids:
        confirmation_status = "fully_confirmed_safe_subset"
    else:
        confirmation_status = "fully_confirmed_safe_subset"

    # Determine if partial confirmation is allowed.
    if not config.review_execution_console_allow_partial_confirmation and len(approved_ids) < total - blocked_count:
        # In full mode, require all non-blocked actions to be confirmed.
        if pending_count > 0 or deferred_ids:
            confirmation_status = "partially_confirmed"

    updated_state = {
        "confirmation_session_id": state.get("confirmation_session_id", ""),
        "console_id": state.get("console_id", ""),
        "reviewer_id": reviewer_id or state.get("reviewer_id"),
        "confirmation_status": confirmation_status,
        "action_confirmations": action_confirmations,
        "approved_action_ids": approved_ids,
        "rejected_action_ids": rejected_ids,
        "deferred_action_ids": deferred_ids,
        "ready_to_execute_action_ids": ready_ids,
        "confirmation_rationale": f"{len(approved_ids)} approved, {len(rejected_ids)} rejected, {len(deferred_ids)} deferred, {pending_count} pending.",
    }

    return {
        "confirmation_state": updated_state,
        "blockers": [],
        "summary_stats": {
            "total_actions": total,
            "approved_count": len(approved_ids),
            "rejected_count": len(rejected_ids),
            "deferred_count": len(deferred_ids),
            "pending_count": pending_count,
            "ready_to_execute_count": len(ready_ids),
        },
    }
