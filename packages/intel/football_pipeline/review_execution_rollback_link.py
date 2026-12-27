"""
Review Execution Rollback Link — Batch 105

Creates real rollback targets from mutation records.
Does NOT execute rollback — only prepares metadata.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_execution_rollback_link(
    receipt_execution_result: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build rollback linkage from receipt execution result."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_rollback_link_enabled:
        return {
            "rollback_link": None,
            "blockers": [{"reason": "review_execution_rollback_link_disabled"}],
            "summary_stats": {},
        }

    result = receipt_execution_result.get("receipt_execution_result")
    if result is None:
        return {
            "rollback_link": None,
            "blockers": [{"reason": "receipt_execution_result_not_available"}],
            "summary_stats": {},
        }

    if not config.rollback_enable_for_receipt_execution:
        return {
            "rollback_link": None,
            "blockers": [{"reason": "rollback_disabled_for_receipt_execution"}],
            "summary_stats": {},
        }

    mutation_records = result.get("mutation_records", [])
    execution_id = result.get("execution_id", "")
    receipt_id = result.get("execution_receipt_id", "")

    # Build rollback mutation targets.
    rollback_targets: list[dict[str, Any]] = []
    for mutation in mutation_records:
        action_name = str(mutation.get("action_name") or "")
        previous = mutation.get("previous_state", {})
        candidate_key = str(mutation.get("representative_candidate_key") or "")

        # Determine inverse action.
        if action_name == "approve":
            inverse = "revert_to_previous_selection"
        elif action_name == "reject":
            inverse = "revert_to_previous_selection"
        elif action_name == "claim_for_review":
            inverse = "release_claim"
        elif action_name == "refresh_review_claim":
            inverse = "restore_expiry_timestamp"
        else:
            inverse = "revert_to_previous_selection"

        rollback_targets.append({
            "mutation_id": mutation.get("mutation_id", ""),
            "candidate_key": candidate_key,
            "action_name": action_name,
            "inverse_action": inverse,
            "previous_effective_export": previous.get("effective_selected_for_export", False),
            "previous_review_status": previous.get("review_status", "unreviewed"),
        })

    # Determine rollback strategy.
    if not rollback_targets:
        strategy = "no_op"
    elif not result.get("effective_export_changed", False):
        strategy = "reverse_mutations_in_order"
    else:
        strategy = "reverse_mutations_in_order"

    # Determine if rollback is ready.
    rollback_ready = strategy != "no_op" and len(rollback_targets) > 0

    rollback_link = {
        "rollback_execution_id": execution_id,
        "execution_receipt_id": receipt_id,
        "rollback_ready": rollback_ready,
        "rollback_strategy": strategy,
        "rollback_mutation_targets": rollback_targets,
        "rollback_rationale": f"Rollback link for {len(rollback_targets)} mutations from execution {execution_id}.",
    }

    return {
        "rollback_link": rollback_link,
        "blockers": [],
        "summary_stats": {
            "total_mutation_targets": len(rollback_targets),
            "rollback_ready": rollback_ready,
            "rollback_strategy": strategy,
        },
    }
