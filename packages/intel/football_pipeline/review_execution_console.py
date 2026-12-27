"""
Review Execution Console Builder — Batch 104

Produces a UI-ready execution console model for one plan or preset.
Derives planned actions from Batch 103 dry-run + guardrails.
No mutation. Deterministic.
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig


def build_review_execution_console(
    review_plan_dry_run_summary: dict[str, Any],
    review_plan_execution_guardrails_summary: dict[str, Any],
    review_session_plans_summary: dict[str, Any],
    review_session_plan_presets_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    plan_id: str | None = None,
    preset_id: str | None = None,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Build an execution console model for a plan or preset."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_console_enabled:
        return {
            "execution_console": None,
            "blockers": [{"reason": "review_execution_console_disabled"}],
            "summary_stats": {"total_planned_actions": 0},
        }

    # Validate: exactly one target.
    if plan_id and preset_id:
        return {
            "execution_console": None,
            "blockers": [{"reason": "cannot_specify_both_plan_and_preset"}],
            "summary_stats": {"total_planned_actions": 0},
        }
    if not plan_id and not preset_id:
        return {
            "execution_console": None,
            "blockers": [{"reason": "must_specify_plan_or_preset"}],
            "summary_stats": {"total_planned_actions": 0},
        }

    # Get dry-run preview.
    dry_run = review_plan_dry_run_summary.get("dry_run_preview")
    if dry_run is None:
        return {
            "execution_console": None,
            "blockers": [{"reason": "dry_run_preview_not_available"}],
            "summary_stats": {"total_planned_actions": 0},
        }

    candidate_actions = dry_run.get("candidate_actions", [])
    guardrail = review_plan_execution_guardrails_summary.get("guardrail_result", {})
    execution_decision = guardrail.get("execution_decision", "blocked")

    # Cap actions.
    if config.max_execution_console_actions > 0:
        candidate_actions = candidate_actions[:config.max_execution_console_actions]

    # Build planned actions.
    planned_actions: list[dict[str, Any]] = []
    for i, action in enumerate(candidate_actions):
        key = str(action.get("representative_candidate_key") or "")
        label = str(action.get("representative_candidate_label") or key)
        action_name = str(action.get("planned_action") or "no_action")
        batch_name = action.get("planned_batch_action_name")
        safe = bool(action.get("safe_for_execution", False))
        requires_manual = bool(action.get("requires_manual_confirmation", False))
        blocking_reason = action.get("blocking_reason")

        # Determine initial console state.
        if blocking_reason:
            initial_state = "blocked"
        elif requires_manual:
            initial_state = "manual_required"
        elif safe:
            initial_state = "safe_ready"
        else:
            initial_state = "pending_confirmation"

        planned_actions.append({
            "planned_action_id": f"pa_{uuid.uuid4().hex[:8]}",
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "action_name": action_name,
            "batch_action_name": batch_name,
            "safe_for_execution": safe,
            "requires_manual_confirmation": requires_manual,
            "initial_console_state": initial_state,
            "predicted_state_change": bool(action.get("predicted_state_change", False)),
            "predicted_effective_export_change": bool(action.get("predicted_effective_export_change", False)),
            "predicted_rebuild_impact": bool(action.get("predicted_rebuild_impact", False)),
            "blocking_reason": blocking_reason,
        })

    # Sort deterministically.
    planned_actions.sort(key=lambda a: a["representative_candidate_key"])

    # Determine console status.
    safe_count = sum(1 for a in planned_actions if a["initial_console_state"] == "safe_ready")
    manual_count = sum(1 for a in planned_actions if a["initial_console_state"] == "manual_required")
    blocked_count = sum(1 for a in planned_actions if a["initial_console_state"] == "blocked")

    if blocked_count == len(planned_actions) and planned_actions:
        console_status = "blocked"
    elif safe_count > 0 and manual_count == 0 and blocked_count == 0:
        console_status = "ready_for_safe_execution"
    elif safe_count > 0 and manual_count > 0:
        console_status = "mixed_confirmation_required"
    elif safe_count > 0:
        console_status = "ready_for_confirmation"
    elif manual_count > 0:
        console_status = "mixed_confirmation_required"
    else:
        console_status = "ready_for_confirmation"

    # Build confirmation checklist.
    confirmation_checklist: list[dict[str, Any]] = []
    if config.review_execution_console_require_checklists:
        checklist_items = _build_confirmation_checklist(planned_actions, execution_decision, config)
        confirmation_checklist = checklist_items

    # Classify actions.
    ready_actions = [a for a in planned_actions if a["initial_console_state"] == "safe_ready"]
    manual_actions = [a for a in planned_actions if a["initial_console_state"] == "manual_required"]
    blocked_actions = [a for a in planned_actions if a["initial_console_state"] == "blocked"]

    console = {
        "console_id": f"console_{uuid.uuid4().hex[:12]}",
        "reviewer_id": reviewer_id,
        "target_plan_id": plan_id,
        "target_preset_id": preset_id,
        "console_status": console_status,
        "execution_decision": execution_decision,
        "safe_to_apply_directly": dry_run.get("safe_to_apply_directly", False),
        "confirmation_required": manual_count > 0 or len(planned_actions) > 1,
        "planned_actions": planned_actions,
        "confirmation_checklist": confirmation_checklist,
        "ready_for_execution_actions": [a["planned_action_id"] for a in ready_actions],
        "manual_confirmation_actions": [a["planned_action_id"] for a in manual_actions],
        "blocked_actions": [a["planned_action_id"] for a in blocked_actions],
        "deferred_actions": [],
        "console_rationale": f"{len(planned_actions)} planned actions: {safe_count} safe, {manual_count} manual, {blocked_count} blocked.",
    }

    return {
        "execution_console": console,
        "blockers": [],
        "summary_stats": {
            "total_planned_actions": len(planned_actions),
            "safe_count": safe_count,
            "manual_count": manual_count,
            "blocked_count": blocked_count,
        },
    }


def _build_confirmation_checklist(
    planned_actions: list[dict[str, Any]], execution_decision: str, config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Build confirmation checklist items."""
    checklist: list[dict[str, Any]] = []
    step = 1
    safe_ids = [a["planned_action_id"] for a in planned_actions if a["initial_console_state"] == "safe_ready"]
    manual_ids = [a["planned_action_id"] for a in planned_actions if a["initial_console_state"] == "manual_required"]
    has_rebuild = any(a.get("predicted_rebuild_impact") for a in planned_actions)
    blocked_ids = [a["planned_action_id"] for a in planned_actions if a["initial_console_state"] == "blocked"]

    if safe_ids:
        checklist.append({
            "checklist_item_id": f"cl_{step:03d}",
            "checklist_type": "confirm_safe_batch",
            "label": f"Confirm safe batch execution ({len(safe_ids)} actions).",
            "required": True,
            "applies_to_action_ids": safe_ids,
        })
        step += 1

    if manual_ids:
        checklist.append({
            "checklist_item_id": f"cl_{step:03d}",
            "checklist_type": "confirm_manual_items_not_executed",
            "label": f"Acknowledge {len(manual_ids)} manual items will NOT be executed.",
            "required": True,
            "applies_to_action_ids": manual_ids,
        })
        step += 1

    if execution_decision == "allow_partial_safe_execution":
        checklist.append({
            "checklist_item_id": f"cl_{step:03d}",
            "checklist_type": "confirm_partial_execution",
            "label": "Confirm partial execution of safe subset only.",
            "required": True,
            "applies_to_action_ids": safe_ids,
        })
        step += 1

    if has_rebuild:
        checklist.append({
            "checklist_item_id": f"cl_{step:03d}",
            "checklist_type": "acknowledge_export_rebuild",
            "label": "Acknowledge reviewed export rebuild may be triggered.",
            "required": True,
            "applies_to_action_ids": [a["planned_action_id"] for a in planned_actions if a.get("predicted_rebuild_impact")],
        })
        step += 1

    if blocked_ids:
        checklist.append({
            "checklist_item_id": f"cl_{step:03d}",
            "checklist_type": "acknowledge_blocked_actions",
            "label": f"Acknowledge {len(blocked_ids)} blocked actions will not execute.",
            "required": True,
            "applies_to_action_ids": blocked_ids,
        })
        step += 1

    # Cap checklist items.
    if config.max_execution_checklist_items > 0:
        checklist = checklist[:config.max_execution_checklist_items]

    return checklist
