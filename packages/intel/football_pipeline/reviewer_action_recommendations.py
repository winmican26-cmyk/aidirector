"""
Reviewer Action Recommendations — Batch 102

Deterministic per-reel action recommendations that convert routing/suggestions
into concrete recommended review session actions.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_action_recommendations(
    reviewer_recommendation_summary: dict[str, Any],
    adaptive_review_routing_summary: dict[str, Any],
    review_override_suggestions_summary: dict[str, Any],
    review_queue_boosts_summary: dict[str, Any],
    reviewer_inbox_summary: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic action recommendations per reel."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_action_recommendations_enabled:
        return {
            "reviewer_action_recommendations": [],
            "blockers": [{"reason": "reviewer_action_recommendations_disabled"}],
            "summary_stats": {"total_recommendations": 0},
        }

    # Build lookups.
    rec_by_key: dict[str, dict[str, Any]] = {}
    for rec in reviewer_recommendation_summary.get("reviewer_recommendations", []):
        key = str(rec.get("representative_candidate_key") or "")
        rec_by_key[key] = rec

    route_by_key: dict[str, dict[str, Any]] = {}
    for route in adaptive_review_routing_summary.get("adaptive_review_routes", []):
        key = str(route.get("representative_candidate_key") or "")
        route_by_key[key] = route

    override_by_key: dict[str, list[dict[str, Any]]] = {}
    for s in review_override_suggestions_summary.get("assignment_suggestions", []):
        key = str(s.get("representative_candidate_key") or "")
        override_by_key.setdefault(key, []).append(s)

    boost_by_key: dict[str, dict[str, Any]] = {}
    for b in review_queue_boosts_summary.get("boosted_queue_entries", []):
        key = str(b.get("representative_candidate_key") or "")
        boost_by_key[key] = b

    inbox_by_key: dict[str, dict[str, Any]] = {}
    for entry in reviewer_inbox_summary.get("full_worklist", []):
        key = str(entry.get("representative_candidate_key") or "")
        inbox_by_key[key] = entry

    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        actions_by_key[key] = rec

    # Get all candidate keys from recommendations.
    all_keys = sorted(rec_by_key.keys())

    recommendations: list[dict[str, Any]] = []

    for key in all_keys:
        rec = rec_by_key[key]
        route = route_by_key.get(key, {})
        overrides = override_by_key.get(key, [])
        boost = boost_by_key.get(key, {})
        inbox_entry = inbox_by_key.get(key, {})
        action_rec = actions_by_key.get(key, {})

        label = str(rec.get("representative_candidate_label") or key)
        recommended_reviewer = rec.get("recommended_reviewer_id")
        rec_type = str(rec.get("recommendation_type", ""))
        escalation = bool(rec.get("escalation_required", False))
        confidence = float(rec.get("recommendation_confidence", 0.0) or 0.0)
        priority = str(rec.get("recommendation_priority", "normal"))

        confidence_val = float(inbox_entry.get("refined_candidate_confidence", 0.0) or 0.0)
        selected = bool(action_rec.get("original_selected_for_export", False))
        effective_selected = bool(action_rec.get("effective_selected_for_export", selected))
        review_status = str(action_rec.get("review_status", "unreviewed"))
        owned_by_current = inbox_entry.get("assignment_owned_by_current_reviewer")
        assigned_reviewer = inbox_entry.get("assigned_reviewer_id")
        is_expired = inbox_entry.get("assignment_is_expired", False)
        is_active = inbox_entry.get("assignment_is_active", False)
        changed = bool(inbox_entry.get("changed_since_last_run", False))
        badges = list(inbox_entry.get("review_badges", []))
        blocking_factors = rec.get("blocking_factors", [])

        # Determine action recommendation.
        action_type, action_priority, action_target, safe_for_batch, requires_manual, session_action, supporting, blocking, review_context, rationale = _determine_action(
            key, label, rec_type, escalation, confidence, priority, confidence_val,
            selected, effective_selected, review_status, owned_by_current,
            assigned_reviewer, is_expired, is_active, changed, badges,
            blocking_factors, overrides, boost, route, config,
        )

        recommendations.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "recommended_reviewer_id": recommended_reviewer,
            "action_recommendation_type": action_type,
            "action_priority": action_priority,
            "action_target": action_target,
            "safe_for_batch_execution": safe_for_batch,
            "requires_manual_confirmation": requires_manual,
            "recommended_session_action": session_action,
            "supporting_reasons": supporting,
            "blocking_reasons": blocking,
            "review_context": review_context,
            "recommendation_rationale": rationale,
        })

    # Apply max cap.
    if config.max_reviewer_action_recommendations_per_run > 0:
        recommendations = recommendations[:config.max_reviewer_action_recommendations_per_run]

    # Sort deterministically by priority, then key.
    priority_order = {"urgent": 0, "very_high": 1, "high": 2, "normal": 3, "low": 4}
    recommendations.sort(
        key=lambda r: (
            priority_order.get(r.get("action_priority", "low"), 4),
            r["representative_candidate_key"],
        )
    )

    return {
        "reviewer_action_recommendations": recommendations,
        "blockers": [],
        "summary_stats": {
            "total_recommendations": len(recommendations),
        },
    }


def _determine_action(
    key: str, label: str, rec_type: str, escalation: bool, confidence: float,
    priority: str, confidence_val: float, selected: bool, effective_selected: bool,
    review_status: str, owned_by_current: bool | None, assigned_reviewer: str | None,
    is_expired: bool, is_active: bool, changed: bool, badges: list[str],
    blocking_factors: list[str], overrides: list[dict[str, Any]],
    boost: dict[str, Any], route: dict[str, Any], config: PipelineConfig,
) -> tuple[str, str, str, bool, bool, str, list[str], list[str], str, str]:
    """Determine action recommendation for one reel."""
    supporting: list[str] = []
    blocking: list[str] = list(blocking_factors)
    review_context_parts: list[str] = []

    # 1. Assigned to other reviewer → hold_no_action.
    if owned_by_current is False and is_active:
        return (
            "hold_no_action", "low", "single_reel",
            False, True, "no_action",
            ["assigned to other reviewer"],
            ["other_reviewer_owns_claim"],
            "claimed_by_other",
            f"Reel claimed by {assigned_reviewer}; hold until released or expired.",
        )

    # 2. Conflict escalation.
    if escalation or rec_type == "escalate_to_manual_resolution":
        return (
            "escalate_conflict", "urgent", "manual_resolution_only",
            False, True, "manual_escalation",
            ["conflict detected", "requires manual resolution"],
            blocking if blocking else ["conflict_present"],
            "conflict",
            "Conflict detected — requires manual escalation.",
        )

    # 3. Expiring claim → refresh_claim.
    if owned_by_current is True and is_active and is_expired:
        return (
            "refresh_claim", "high", "single_reel",
            True, False, "refresh_review_claim",
            ["claim expiring soon", "owned by current reviewer"],
            [],
            "expiring_claim",
            "Claim expires soon — refresh to maintain ownership.",
        )

    # 4. Unassigned and recommended to current reviewer → claim_then_review.
    if not assigned_reviewer and rec_type in ("assign_to_reviewer", "reassign_to_better_fit"):
        return (
            "claim_then_review", priority, "single_reel",
            True, False, "claim_for_review",
            ["unassigned", "recommended for review"],
            [],
            "unassigned_recommended",
            "Reel unassigned and recommended — claim then review.",
        )

    # 5. Fast-path approval: high confidence + selected + no risks + claimed_by_me.
    if (owned_by_current is True and review_status == "unreviewed"
            and confidence_val >= config.high_confidence_fast_path_threshold
            and selected and not any("risk" in b.lower() for b in blocking)):
        return (
            "approve_reel", "very_high", "batch_candidate",
            True, False, "approve",
            ["high confidence", "selected for export", "owned by current reviewer"],
            [],
            "fast_path",
            f"High confidence ({confidence_val:.2f}) selected reel — safe to approve.",
        )

    # 6. Low confidence selected + exclusion suggestion → reject_reel.
    if confidence_val < config.low_confidence_cleanup_threshold and selected:
        exclude_suggestions = [s for s in overrides if s.get("suggestion_type") == "suggest_exclude_despite_selection"]
        if exclude_suggestions or confidence_val < 0.30:
            return (
                "reject_reel", "high", "batch_candidate",
                True, False, "reject",
                ["low confidence", "selected but may not meet quality"],
                [],
                "low_confidence_cleanup",
                f"Low confidence ({confidence_val:.2f}) selected reel — recommend reject.",
            )

    # 7. Excluded but high-interest + include suggestion → override_for_export.
    if not selected and not effective_selected and review_status == "unreviewed":
        include_suggestions = [s for s in overrides if s.get("suggestion_type") == "suggest_include_despite_exclusion"]
        if include_suggestions and owned_by_current is True:
            return (
                "override_for_export", "high", "single_reel",
                False, True, "override_for_export",
                ["high interest", "excluded but recommended for inclusion"],
                [],
                "override_candidate",
                "Excluded but high-interest — consider override for export.",
            )

    # 8. Material change + high conflict → request_second_review.
    if changed and confidence_val >= config.material_change_manual_review_threshold:
        return (
            "request_second_review", "high", "single_reel",
            False, True, "request_second_review",
            ["material change detected", "confidence warrants re-review"],
            [],
            "material_change",
            "Material change detected — request second review.",
        )

    # 9. Owned by current reviewer, unreviewed → claim_then_review (already claimed).
    if owned_by_current is True and review_status == "unreviewed":
        return (
            "claim_then_review", "high", "single_reel",
            True, False, "claim_for_review",
            ["owned by current reviewer", "needs review"],
            [],
            "continuity_follow_up",
            "Reel owned — proceed with review.",
        )

    # 10. Default — hold_no_action.
    return (
        "hold_no_action", "low", "single_reel",
        False, True, "no_action",
        ["no clear action recommended"],
        blocking if blocking else ["insufficient_signal"],
        "hold",
        "No clear action — hold for further context.",
    )
