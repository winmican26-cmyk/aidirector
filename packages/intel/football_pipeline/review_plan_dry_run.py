"""
Review Plan Dry-Run Preview — Batch 103

Shows exactly what would happen if a plan or preset were executed.
No mutation. Deterministic. Supports plan-based and preset-based preview.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

SAFE_ACTIONS = {"approve", "reject", "claim_for_review", "refresh_review_claim", "release_review_claim"}


def preview_review_session_plan_execution(
    review_session_plans_summary: dict[str, Any],
    review_session_plan_presets_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    plan_id: str | None = None,
    preset_id: str | None = None,
) -> dict[str, Any]:
    """Preview what would happen if a plan or preset were executed."""
    if config is None:
        config = PipelineConfig()
    if not config.review_plan_dry_run_enabled:
        return {
            "dry_run_preview": None,
            "blockers": [{"reason": "review_plan_dry_run_disabled"}],
            "summary_stats": {"total_candidate_actions": 0},
        }

    # Validate input: exactly one of plan_id or preset_id must be provided.
    if plan_id and preset_id:
        return {
            "dry_run_preview": None,
            "blockers": [{"reason": "cannot_specify_both_plan_and_preset"}],
            "summary_stats": {"total_candidate_actions": 0},
        }
    if not plan_id and not preset_id:
        return {
            "dry_run_preview": None,
            "blockers": [{"reason": "must_specify_plan_or_preset"}],
            "summary_stats": {"total_candidate_actions": 0},
        }

    # Build lookups.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = rec

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    # Resolve target.
    if plan_id:
        target_plan = None
        for plan in review_session_plans_summary.get("review_session_plans", []):
            if plan.get("plan_id") == plan_id:
                target_plan = plan
                break
        if not target_plan:
            return {
                "dry_run_preview": None,
                "blockers": [{"reason": "plan_not_found", "plan_id": plan_id}],
                "summary_stats": {"total_candidate_actions": 0},
            }
        execution_mode = "plan_based"
        target_keys = target_plan.get("target_reel_keys", [])
        safe_batch_groups = target_plan.get("safe_batch_action_groups", [])
        manual_groups = target_plan.get("manual_review_groups", [])
        escalation_groups = target_plan.get("escalation_groups", [])
    else:
        target_preset = None
        for preset in review_session_plan_presets_summary.get("session_plan_presets", []):
            if preset.get("preset_id") == preset_id:
                target_preset = preset
                break
        if not target_preset:
            return {
                "dry_run_preview": None,
                "blockers": [{"reason": "preset_not_found", "preset_id": preset_id}],
                "summary_stats": {"total_candidate_actions": 0},
            }
        execution_mode = target_preset.get("execution_mode", "manual_only")
        target_keys = target_preset.get("included_reel_keys", [])
        safe_batch_groups = []
        manual_groups = []
        escalation_groups = []

    # Cap preview entries.
    if config.max_review_plan_preview_entries > 0:
        target_keys = target_keys[:config.max_review_plan_preview_entries]

    candidate_actions: list[dict[str, Any]] = []
    would_apply: list[str] = []
    would_skip: list[str] = []
    would_block: list[str] = []

    for key in sorted(target_keys):
        action_rec = actions_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        label = str(action_rec.get("representative_candidate_label") or queue_entry.get("representative_candidate_label") or key)

        # Determine planned action from safe batch groups or manual/escalation.
        planned_action = "no_action"
        batch_action_name = None
        for group in safe_batch_groups:
            if key in group.get("target_keys", []):
                batch_action_name = group.get("batch_action_name", "")
                if "approve" in batch_action_name:
                    planned_action = "approve"
                elif "reject" in batch_action_name:
                    planned_action = "reject"
                elif "claim" in batch_action_name:
                    planned_action = "claim_for_review"
                elif "refresh" in batch_action_name:
                    planned_action = "refresh_review_claim"
                elif "release" in batch_action_name:
                    planned_action = "release_review_claim"
                break

        # If not in safe batch groups, check manual/escalation.
        if planned_action == "no_action":
            for group in manual_groups:
                if key in group.get("target_keys", []):
                    planned_action = "manual_review"
                    break
            for group in escalation_groups:
                if key in group.get("target_keys", []):
                    planned_action = "manual_escalation"
                    break

        # Determine safety.
        safe = planned_action in SAFE_ACTIONS
        requires_manual = planned_action in ("manual_review", "manual_escalation", "override_for_export", "request_second_review")

        # Predict state changes.
        original_selected = bool(action_rec.get("original_selected_for_export", False))
        effective = bool(action_rec.get("effective_selected_for_export", original_selected))
        predicted_effective_change = False
        predicted_rebuild = False

        if planned_action == "approve" and not effective:
            predicted_effective_change = True
            predicted_rebuild = True
        elif planned_action == "reject" and effective:
            predicted_effective_change = True
            predicted_rebuild = True

        blocking_reason = None
        if requires_manual:
            blocking_reason = "manual_only_action"
            would_block.append(key)
        elif safe:
            if config.allow_safe_batch_plan_execution:
                would_apply.append(key)
            else:
                blocking_reason = "safe_batch_execution_disabled"
                would_block.append(key)
        else:
            would_skip.append(key)

        candidate_actions.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "planned_action": planned_action,
            "planned_batch_action_name": batch_action_name,
            "safe_for_execution": safe and not requires_manual,
            "requires_manual_confirmation": requires_manual,
            "predicted_state_change": planned_action not in ("no_action",),
            "predicted_effective_export_change": predicted_effective_change,
            "predicted_rebuild_impact": predicted_rebuild,
            "blocking_reason": blocking_reason,
        })

    # Sort deterministically.
    candidate_actions.sort(key=lambda c: c["representative_candidate_key"])

    total_effective_changes = sum(1 for c in candidate_actions if c["predicted_effective_export_change"])

    preview = {
        "target_plan_id": plan_id,
        "target_preset_id": preset_id,
        "execution_mode": execution_mode,
        "safe_to_apply_directly": all(c.get("safe_for_execution") for c in candidate_actions) and candidate_actions,
        "candidate_actions": candidate_actions,
        "would_apply_actions": sorted(would_apply),
        "would_skip_actions": sorted(would_skip),
        "would_block_actions": sorted(would_block),
        "would_change_review_state_count": sum(1 for c in candidate_actions if c["predicted_state_change"]),
        "would_change_effective_export_count": total_effective_changes,
        "would_trigger_reviewed_export_rebuild": total_effective_changes > 0,
        "preview_rationale": f"{len(candidate_actions)} candidate actions: {len(would_apply)} safe to apply, {len(would_skip)} skipped, {len(would_block)} blocked.",
    }

    return {
        "dry_run_preview": preview,
        "blockers": [],
        "summary_stats": {
            "total_candidate_actions": len(candidate_actions),
            "safe_to_apply": len(would_apply),
            "would_skip": len(would_skip),
            "would_block": len(would_block),
        },
    }
