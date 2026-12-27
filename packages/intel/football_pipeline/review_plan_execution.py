"""
Review Plan Execution — Batch 103

Executes only the safe allowed actions from a plan/preset.
Uses Batch 91 session action machinery where possible.
Compares before/after effective export state.
Rebuilds reviewed export only if effective export changed.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .review_actions import apply_review_action, REVIEW_STATUS_APPROVED, REVIEW_STATUS_REJECTED


def execute_review_session_plan(
    review_session_plans_summary: dict[str, Any],
    review_session_plan_presets_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    final_reviewed_candidate_reel_export_summary: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    plan_id: str | None = None,
    preset_id: str | None = None,
    execution_mode: str = "safe_apply_with_preview",
) -> dict[str, Any]:
    """Execute safe allowed actions from a plan or preset."""
    from pathlib import Path
    if config is None:
        config = PipelineConfig()
    if not config.review_plan_execution_enabled:
        return {
            "review_plan_execution_result": None,
            "blockers": [{"reason": "review_plan_execution_disabled"}],
            "summary_stats": {},
        }

    # Validate target.
    if plan_id and preset_id:
        return {
            "review_plan_execution_result": None,
            "blockers": [{"reason": "cannot_specify_both_plan_and_preset"}],
            "summary_stats": {},
        }
    if not plan_id and not preset_id:
        return {
            "review_plan_execution_result": None,
            "blockers": [{"reason": "must_specify_plan_or_preset"}],
            "summary_stats": {},
        }

    # Resolve target keys.
    target_keys: list[str] = []
    if plan_id:
        target_plan = None
        for plan in review_session_plans_summary.get("review_session_plans", []):
            if plan.get("plan_id") == plan_id:
                target_plan = plan
                break
        if not target_plan:
            return {
                "review_plan_execution_result": None,
                "blockers": [{"reason": "plan_not_found", "plan_id": plan_id}],
                "summary_stats": {},
            }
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
                "review_plan_execution_result": None,
                "blockers": [{"reason": "preset_not_found", "preset_id": preset_id}],
                "summary_stats": {},
            }
        target_keys = target_preset.get("included_reel_keys", [])
        preset_mode = target_preset.get("execution_mode", "manual_only")
        safe_batch_groups = []
        manual_groups = []
        escalation_groups = []

    # Cap actions.
    if config.max_review_plan_actions_per_execution > 0:
        target_keys = target_keys[:config.max_review_plan_actions_per_execution]

    # Build lookups.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = dict(rec)  # Copy

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    # Before state.
    before_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))

    # Classify and execute.
    actions_applied: list[dict[str, Any]] = []
    actions_skipped: list[dict[str, Any]] = []
    actions_blocked: list[dict[str, Any]] = []

    for key in sorted(target_keys):
        action_rec = actions_by_key.get(key, {})
        label = str(action_rec.get("representative_candidate_label") or queue_by_key.get(key, {}).get("representative_candidate_label") or key)

        # Determine planned action.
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

        if planned_action == "no_action":
            for group in manual_groups:
                if key in group.get("target_keys", []):
                    planned_action = "manual_review"
                    break
            for group in escalation_groups:
                if key in group.get("target_keys", []):
                    planned_action = "manual_escalation"
                    break

        # Determine if safe to execute.
        is_safe = planned_action in {"approve", "reject"}
        is_claim = planned_action in {"claim_for_review", "refresh_review_claim", "release_review_claim"}
        is_manual = planned_action in {"manual_review", "manual_escalation", "override_for_export", "request_second_review"}

        # Check config flags.
        can_apply = False
        if is_safe:
            if planned_action == "approve" and config.allow_approve_actions_in_safe_execution:
                can_apply = True
            elif planned_action == "reject" and config.allow_reject_actions_in_safe_execution:
                can_apply = True
        elif is_claim:
            if planned_action == "claim_for_review" and config.allow_claim_actions_in_safe_execution:
                can_apply = True
            elif planned_action == "refresh_review_claim" and config.allow_refresh_claim_actions_in_safe_execution:
                can_apply = True
            elif planned_action == "release_review_claim" and config.allow_release_claim_actions_in_safe_execution:
                can_apply = True

        # Execute or block/skip.
        if execution_mode == "dry_run_only":
            actions_skipped.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "action_name": planned_action,
                "batch_action_name": batch_action_name,
                "action_outcome": "preview_only",
                "reason": "dry_run_mode_no_mutation",
            })
        elif is_manual:
            actions_blocked.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "action_name": planned_action,
                "batch_action_name": batch_action_name,
                "action_outcome": "blocked_manual_only",
                "reason": "manual_confirmation_required",
            })
        elif can_apply and config.allow_safe_batch_plan_execution:
            # Execute using Batch 91 session action machinery.
            before_effective_for_key = bool(action_rec.get("effective_selected_for_export", False))
            if planned_action == "approve":
                updated = apply_review_action(
                    action_rec, action="approve", config=config,
                    reviewer_id=reviewer_id, action_timestamp=None,
                    candidate_key=key, candidate_label=label,
                )
                actions_by_key[key] = updated
                after_effective_for_key = bool(updated.get("effective_selected_for_export", False))
                actions_applied.append({
                    "representative_candidate_key": key,
                    "representative_candidate_label": label,
                    "action_name": "approve",
                    "batch_action_name": batch_action_name,
                    "action_outcome": "applied",
                    "reason": f"safe_batch_approve: {label}",
                })
            elif planned_action == "reject":
                updated = apply_review_action(
                    action_rec, action="reject", config=config,
                    reviewer_id=reviewer_id, action_timestamp=None,
                    candidate_key=key, candidate_label=label,
                )
                actions_by_key[key] = updated
                actions_applied.append({
                    "representative_candidate_key": key,
                    "representative_candidate_label": label,
                    "action_name": "reject",
                    "batch_action_name": batch_action_name,
                    "action_outcome": "applied",
                    "reason": f"safe_batch_reject: {label}",
                })
            else:
                # Claim actions don't change effective export state.
                actions_skipped.append({
                    "representative_candidate_key": key,
                    "representative_candidate_label": label,
                    "action_name": planned_action,
                    "batch_action_name": batch_action_name,
                    "action_outcome": "skipped_safe_subset_only",
                    "reason": f"claim_action_not_executed_in_safe_mode: {planned_action}",
                })
        else:
            actions_skipped.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "action_name": planned_action,
                "batch_action_name": batch_action_name,
                "action_outcome": "skipped_safe_subset_only",
                "reason": "not_allowed_in_current_config",
            })

    # After state.
    after_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))
    effective_changed = before_effective != after_effective

    # Rebuild reviewed export if effective changed.
    rebuild_triggered = effective_changed and config.review_plan_rebuild_on_effective_change_only
    reviewed_export_summary_path = None
    if rebuild_triggered:
        from .final_candidate_reel_export import rebuild_reviewed_candidate_reel_export, write_reviewed_candidate_reel_export
        import json
        job_path = Path(job_dir) if not isinstance(job_dir, Path) else job_dir
        original_export_path = job_path / "final_candidate_reel_export_summary.json"
        original_export = {}
        if original_export_path.exists():
            original_export = json.loads(original_export_path.read_text(encoding="utf-8"))

        updated_actions = {"all_review_actions": list(actions_by_key.values())}
        rebuild_result = rebuild_reviewed_candidate_reel_export(
            updated_actions, original_export, job_dir=job_path, config=config,
        )
        write_result = write_reviewed_candidate_reel_export(
            rebuild_result, job_dir=job_path, config=config,
        )
        reviewed_export_summary_path = str(job_path / "final_reviewed_candidate_reel_export_summary.json")

    # Build updated actions summary.
    updated_actions_summary = {
        **review_actions_summary,
        "all_review_actions": list(actions_by_key.values()),
    }

    # Determine decision.
    if execution_mode == "dry_run_only":
        decision = "dry_run_preview"
    elif actions_applied and not actions_blocked:
        decision = "allow_full_safe_execution"
    elif actions_applied and actions_blocked:
        decision = "allow_partial_safe_execution"
    else:
        decision = "preview_only"

    execution_result = {
        "execution_id": f"exec_{uuid.uuid4().hex[:12]}",
        "reviewer_id": reviewer_id,
        "target_plan_id": plan_id,
        "target_preset_id": preset_id,
        "execution_mode": execution_mode,
        "execution_decision": decision,
        "preview_generated": execution_mode == "safe_apply_with_preview",
        "actions_requested": len(target_keys),
        "actions_applied": actions_applied,
        "actions_skipped": actions_skipped,
        "actions_blocked": actions_blocked,
        "changed_reels": [a["representative_candidate_key"] for a in actions_applied],
        "effective_export_changed": effective_changed,
        "rebuild_triggered": rebuild_triggered,
        "reviewed_export_summary_path": reviewed_export_summary_path,
        "execution_rationale": f"{len(actions_applied)} applied, {len(actions_skipped)} skipped, {len(actions_blocked)} blocked. Effective export {'changed' if effective_changed else 'unchanged'}.",
        "updated_review_actions_summary": updated_actions_summary,
    }

    return {
        "review_plan_execution_result": execution_result,
        "blockers": [],
        "summary_stats": {
            "total_requested": len(target_keys),
            "total_applied": len(actions_applied),
            "total_skipped": len(actions_skipped),
            "total_blocked": len(actions_blocked),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild_triggered,
        },
    }
