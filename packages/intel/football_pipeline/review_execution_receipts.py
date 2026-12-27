"""
Review Execution Receipts — Batch 104

Creates a durable receipt describing exactly what the reviewer signed off on.
Includes rollback hook metadata (does not run rollback).
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig


def build_review_execution_receipt(
    execution_console: dict[str, Any],
    confirmation_state: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Build an execution receipt from console + confirmation state."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_receipts_enabled:
        return {
            "execution_receipt": None,
            "blockers": [{"reason": "review_execution_receipts_disabled"}],
            "summary_stats": {},
        }

    console = execution_console.get("execution_console")
    conf_state = confirmation_state.get("confirmation_state")
    if console is None:
        return {
            "execution_receipt": None,
            "blockers": [{"reason": "execution_console_not_available"}],
            "summary_stats": {},
        }
    if conf_state is None:
        return {
            "execution_receipt": None,
            "blockers": [{"reason": "confirmation_state_not_available"}],
            "summary_stats": {},
        }

    # Extract action lists from confirmation state.
    approved_ids = list(conf_state.get("approved_action_ids", []))
    rejected_ids = list(conf_state.get("rejected_action_ids", []))
    deferred_ids = list(conf_state.get("deferred_action_ids", []))
    ready_ids = list(conf_state.get("ready_to_execute_action_ids", []))

    # Collect blocked action IDs from console.
    blocked_ids = list(console.get("blocked_actions", []))

    # Cap lists.
    if config.max_execution_receipt_actions > 0:
        approved_ids = approved_ids[:config.max_execution_receipt_actions]
        rejected_ids = rejected_ids[:config.max_execution_receipt_actions] if config.execution_receipt_include_rejected_actions else []
        deferred_ids = deferred_ids[:config.max_execution_receipt_actions] if config.execution_receipt_include_deferred_actions else []
        blocked_ids = blocked_ids[:config.max_execution_receipt_actions] if config.execution_receipt_include_blocked_actions else []

    # Determine receipt status.
    console_status = str(console.get("console_status", "blocked"))
    confirmation_status = str(conf_state.get("confirmation_status", "awaiting_reviewer_input"))

    if console_status == "blocked" or confirmation_status == "blocked":
        receipt_status = "blocked"
    elif ready_ids:
        receipt_status = "approved_safe_subset_ready"
    elif approved_ids:
        receipt_status = "approved_nothing_executable"
    elif confirmation_status == "awaiting_reviewer_input":
        receipt_status = "draft"
    else:
        receipt_status = "draft"

    # Build rollback hook metadata.
    rollback_hook = _build_rollback_hook_metadata(
        console, conf_state, approved_ids, rejected_ids, deferred_ids, blocked_ids, config,
    )

    # Build summary.
    summary_parts: list[str] = []
    summary_parts.append(f"{len(approved_ids)} approved, {len(rejected_ids)} rejected, {len(deferred_ids)} deferred")
    if ready_ids:
        summary_parts.append(f"{len(ready_ids)} ready to execute")
    if blocked_ids:
        summary_parts.append(f"{len(blocked_ids)} blocked")
    summary_parts.append(f"status={receipt_status}")

    receipt = {
        "execution_receipt_id": f"receipt_{uuid.uuid4().hex[:12]}",
        "console_id": console.get("console_id", ""),
        "confirmation_session_id": conf_state.get("confirmation_session_id", ""),
        "reviewer_id": reviewer_id or console.get("reviewer_id") or conf_state.get("reviewer_id"),
        "target_plan_id": console.get("target_plan_id"),
        "target_preset_id": console.get("target_preset_id"),
        "receipt_status": receipt_status,
        "approved_action_ids": approved_ids,
        "rejected_action_ids": rejected_ids,
        "deferred_action_ids": deferred_ids,
        "ready_to_execute_action_ids": ready_ids,
        "blocked_action_ids": blocked_ids,
        "receipt_summary": "; ".join(summary_parts),
        "rollback_hook_metadata": rollback_hook,
        "receipt_rationale": f"Receipt for {console.get('target_plan_id') or console.get('target_preset_id')}: {receipt_status}.",
    }

    return {
        "execution_receipt": receipt,
        "blockers": [],
        "summary_stats": {
            "approved_count": len(approved_ids),
            "rejected_count": len(rejected_ids),
            "deferred_count": len(deferred_ids),
            "blocked_count": len(blocked_ids),
            "ready_to_execute_count": len(ready_ids),
        },
    }


def _build_rollback_hook_metadata(
    console: dict[str, Any],
    conf_state: dict[str, Any],
    approved_ids: list[str],
    rejected_ids: list[str],
    deferred_ids: list[str],
    blocked_ids: list[str],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build rollback hook metadata without running rollback."""
    # Determine hook type.
    if approved_ids and any(
        a.get("safe_for_execution")
        for a in console.get("planned_actions", [])
        if a.get("planned_action_id") in approved_ids
    ):
        hook_type = "execution_batch_safe_actions"
    elif not approved_ids and not rejected_ids and not deferred_ids:
        hook_type = "no_op"
    else:
        hook_type = "blocked_execution"

    # Determine expected mutation scope.
    safe_approved = [
        a for a in console.get("planned_actions", [])
        if a.get("planned_action_id") in approved_ids and a.get("safe_for_execution")
    ]
    would_change_export = any(
        a.get("predicted_effective_export_change") for a in safe_approved
    )
    mutation_scope = "export_state_change" if would_change_export else "review_state_only"

    return {
        "rollback_hook_id": f"rbhook_{uuid.uuid4().hex[:12]}",
        "rollback_hook_type": hook_type,
        "target_execution_receipt_id": None,  # Will be set when receipt is written.
        "eligible_for_future_rollback": hook_type == "execution_batch_safe_actions" and would_change_export,
        "expected_mutation_scope": mutation_scope,
        "affected_action_ids": approved_ids,
        "approved_count": len(approved_ids),
        "rejected_count": len(rejected_ids),
        "deferred_count": len(deferred_ids),
        "blocked_count": len(blocked_ids),
    }
