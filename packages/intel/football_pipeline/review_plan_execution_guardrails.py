"""
Review Plan Execution Guardrails — Batch 103

Decides whether a plan/preset is: executable now, partially executable,
preview-only, or blocked. Never auto-executes unsafe actions.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

SAFE_EXECUTABLE_ACTIONS = {
    "approve", "reject", "claim_for_review",
    "refresh_review_claim", "release_review_claim",
}

UNSAFE_ACTIONS = {
    "override_for_export", "manual_escalation", "request_second_review",
}


def evaluate_review_plan_execution_guardrails(
    review_session_plans_summary: dict[str, Any],
    review_session_plan_presets_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    plan_id: str | None = None,
    preset_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate execution guardrails for a plan or preset."""
    if config is None:
        config = PipelineConfig()
    if not config.review_plan_execution_guardrails_enabled:
        return {
            "guardrail_result": None,
            "blockers": [{"reason": "review_plan_execution_guardrails_disabled"}],
            "summary_stats": {
                "safe_actions_count": 0,
                "manual_actions_count": 0,
                "blocked_actions_count": 0,
            },
        }

    # Validate: exactly one target.
    if plan_id and preset_id:
        return {
            "guardrail_result": None,
            "blockers": [{"reason": "cannot_specify_both_plan_and_preset"}],
            "summary_stats": {},
        }
    if not plan_id and not preset_id:
        return {
            "guardrail_result": None,
            "blockers": [{"reason": "must_specify_plan_or_preset"}],
            "summary_stats": {},
        }

    # Resolve target keys and actions.
    target_keys: list[str] = []
    if plan_id:
        target_plan = None
        for plan in review_session_plans_summary.get("review_session_plans", []):
            if plan.get("plan_id") == plan_id:
                target_plan = plan
                break
        if not target_plan:
            return {
                "guardrail_result": None,
                "blockers": [{"reason": "plan_not_found", "plan_id": plan_id}],
                "summary_stats": {},
            }
        target_keys = target_plan.get("target_reel_keys", [])
    else:
        target_preset = None
        for preset in review_session_plan_presets_summary.get("session_plan_presets", []):
            if preset.get("preset_id") == preset_id:
                target_preset = preset
                break
        if not target_preset:
            return {
                "guardrail_result": None,
                "blockers": [{"reason": "preset_not_found", "preset_id": preset_id}],
                "summary_stats": {},
            }
        target_keys = target_preset.get("included_reel_keys", [])
        # Use preset execution mode as hint.
        execution_mode = target_preset.get("execution_mode", "manual_only")

    # Classify actions.
    safe_keys: list[str] = []
    manual_keys: list[str] = []
    blocked_keys: list[str] = []
    guardrail_reasons: list[str] = []

    for key in sorted(target_keys):
        # In a real scenario we'd look up the recommended action from action recommendations.
        # For guardrails, we classify based on plan groups or preset mode.
        # Simplified: assume safe if plan has safe batch groups containing the key.
        if plan_id:
            is_safe = False
            is_manual = False
            is_blocked = False
            for plan in review_session_plans_summary.get("review_session_plans", []):
                if plan.get("plan_id") == plan_id:
                    for group in plan.get("safe_batch_action_groups", []):
                        if key in group.get("target_keys", []):
                            is_safe = True
                            break
                    if not is_safe:
                        for group in plan.get("manual_review_groups", []):
                            if key in group.get("target_keys", []):
                                is_manual = True
                                break
                    if not is_safe and not is_manual:
                        for group in plan.get("escalation_groups", []):
                            if key in group.get("target_keys", []):
                                is_blocked = True
                                break
                    break

            if is_safe:
                safe_keys.append(key)
            elif is_blocked:
                blocked_keys.append(key)
                guardrail_reasons.append(f"conflict_escalation: {key}")
            else:
                manual_keys.append(key)
                guardrail_reasons.append(f"manual_review_required: {key}")
        else:
            # Preset-based: use execution mode.
            execution_mode = target_preset.get("execution_mode", "manual_only")
            if execution_mode == "safe_batch_only":
                safe_keys.append(key)
            elif execution_mode in ("manual_only", "escalation_only"):
                blocked_keys.append(key)
                guardrail_reasons.append(f"preset_mode_{execution_mode}: {key}")
            elif execution_mode == "claim_then_review":
                safe_keys.append(key)
            elif execution_mode == "batch_first_then_manual":
                safe_keys.append(key)
            else:
                manual_keys.append(key)

    # Determine execution decision.
    if not target_keys:
        decision = "blocked"
        guardrail_reasons.append("no_target_keys")
    elif safe_keys and not manual_keys and not blocked_keys:
        decision = "allow_full_safe_execution"
    elif safe_keys and (manual_keys or blocked_keys):
        decision = "allow_partial_safe_execution"
        guardrail_reasons.append("mixed_plan_safe_subset_only")
    elif not safe_keys and (manual_keys or blocked_keys):
        decision = "preview_only"
        guardrail_reasons.append("no_safe_actions_available")
    else:
        decision = "blocked"
        guardrail_reasons.append("no_executable_actions")

    # Build allowed/disallowed batch action lists.
    allowed_batch_actions = []
    disallowed_batch_actions = []
    if plan_id:
        for plan in review_session_plans_summary.get("review_session_plans", []):
            if plan.get("plan_id") == plan_id:
                for group in plan.get("safe_batch_action_groups", []):
                    if any(k in safe_keys for k in group.get("target_keys", [])):
                        allowed_batch_actions.append(group.get("batch_action_name", ""))
                    else:
                        disallowed_batch_actions.append(group.get("batch_action_name", ""))
                break

    rationale_parts: list[str] = []
    rationale_parts.append(f"{len(safe_keys)} safe, {len(manual_keys)} manual, {len(blocked_keys)} blocked")
    if guardrail_reasons:
        rationale_parts.append(f"reasons: {', '.join(guardrail_reasons[:3])}")

    return {
        "guardrail_result": {
            "target_plan_id": plan_id,
            "target_preset_id": preset_id,
            "execution_decision": decision,
            "safe_actions_count": len(safe_keys),
            "manual_actions_count": len(manual_keys),
            "blocked_actions_count": len(blocked_keys),
            "allowed_batch_actions": allowed_batch_actions,
            "disallowed_batch_actions": disallowed_batch_actions,
            "manual_only_actions": manual_keys,
            "guardrail_reasons": guardrail_reasons,
            "guardrail_rationale": "; ".join(rationale_parts),
        },
        "blockers": [],
        "summary_stats": {
            "safe_actions_count": len(safe_keys),
            "manual_actions_count": len(manual_keys),
            "blocked_actions_count": len(blocked_keys),
        },
    }
