"""
Review Assignment Suggestions — Batch 99

Deterministic suggestions for:
- assigning unowned reels to least-loaded reviewers
- reassigning from overloaded reviewers
- reassigning expired claims
- keeping continuity-sensitive reels with current reviewer
- escalating conflicts for manual resolution

Not auto-assignment. Pure rule-based coordination.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_assignment_suggestions(
    review_queue_summary: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    reviewer_workload_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic assignment suggestions from queue, assignment, and workload data."""
    if config is None:
        config = PipelineConfig()
    if not config.review_assignment_suggestions_enabled:
        return {
            "assignment_suggestions": [],
            "blockers": [{"reason": "review_assignment_suggestions_disabled"}],
            "summary_stats": {"total_suggestions": 0},
        }

    # Build lookups.
    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_assignment_summary.get("assigned_active", []) + \
              review_assignment_summary.get("assigned_released", []) + \
              review_assignment_summary.get("assigned_expired", []) + \
              review_assignment_summary.get("assigned_overridden", []) + \
              review_assignment_summary.get("unassigned", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = rec

    # Build workload lookup by reviewer_id.
    workload_by_reviewer: dict[str, dict[str, Any]] = {}
    for wl in reviewer_workload_summary.get("reviewer_workloads", []):
        workload_by_reviewer[wl["reviewer_id"]] = wl

    # Find least-loaded reviewer.
    sorted_reviewers = sorted(
        workload_by_reviewer.values(),
        key=lambda w: (w["workload_score"], w["reviewer_id"]),
    )
    least_loaded = sorted_reviewers[0]["reviewer_id"] if sorted_reviewers else None
    underloaded_reviewers = [w["reviewer_id"] for w in sorted_reviewers if w["workload_band"] in ("low", "idle")]
    overloaded_reviewers = [w["reviewer_id"] for w in sorted_reviewers if w["workload_band"] in ("very_high", "high")]

    suggestions: list[dict[str, Any]] = []

    for key in sorted(queue_by_key.keys()):
        queue_entry = queue_by_key[key]
        action_rec = actions_by_key.get(key, {})

        label = str(queue_entry.get("representative_candidate_label") or key)
        assigned_reviewer = action_rec.get("assigned_reviewer_id")
        assigned_status = str(action_rec.get("assignment_status", "unassigned"))
        is_expired = bool(action_rec.get("assignment_is_expired", False))
        is_active = bool(action_rec.get("assignment_is_active", False))
        review_priority = str(queue_entry.get("queue_priority", "review_needed"))
        review_status = str(queue_entry.get("review_state", "unreviewed"))
        selected = bool(queue_entry.get("selected_for_export", False))
        effective_selected = bool(queue_entry.get("effective_selected_for_export", False))
        changed = bool(queue_entry.get("changed_since_last_run", False))
        delta_reasons = queue_entry.get("delta_reasons", [])
        pinned = False  # Would need action record for this.

        # Check continuity signals.
        has_override = review_status == "overridden_for_export"
        has_notes = False  # Would need action record.
        has_human_disagreement = selected != effective_selected

        # 5. escalate_conflict_for_manual_resolution (check BEFORE continuity)
        if is_active and changed and has_override:
            suggestions.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "current_assignment_status": assigned_status,
                "current_assigned_reviewer_id": assigned_reviewer,
                "suggested_reviewer_id": None,
                "suggestion_type": "escalate_conflict_for_manual_resolution",
                "suggestion_priority": "highest",
                "suggestion_reason": "Active claim + material change + human override — needs manual resolution.",
                "supporting_factors": ["active_claim", "material_change", "human_override"],
                "current_review_priority": review_priority,
                "current_boosted_priority": queue_entry.get("boosted_priority"),
                "current_selected_for_export": selected,
                "current_effective_selected_for_export": effective_selected,
            })
            continue

        # 4. keep_with_current_reviewer (check AFTER escalation for continuity-sensitive reels)
        if assigned_reviewer and is_active and config.prefer_reviewer_continuity_for_overridden_reels:
            if has_override or has_notes or has_human_disagreement:
                suggestions.append({
                    "representative_candidate_key": key,
                    "representative_candidate_label": label,
                    "current_assignment_status": assigned_status,
                    "current_assigned_reviewer_id": assigned_reviewer,
                    "suggested_reviewer_id": assigned_reviewer,
                    "suggestion_type": "keep_with_current_reviewer",
                    "suggestion_priority": "high",
                    "suggestion_reason": "Continuity-sensitive reel (override/notes/disagreement).",
                    "supporting_factors": [
                        "has_override" if has_override else "",
                        "has_human_disagreement" if has_human_disagreement else "",
                    ],
                    "current_review_priority": review_priority,
                    "current_boosted_priority": queue_entry.get("boosted_priority"),
                    "current_selected_for_export": selected,
                    "current_effective_selected_for_export": effective_selected,
                })
                continue

        # 1. assign_unowned_reel
        if not assigned_reviewer and review_priority in ("review_needed", "newly_added", "material_change"):
            target = least_loaded or underloaded_reviewers[0] if underloaded_reviewers else None
            if target:
                suggestions.append({
                    "representative_candidate_key": key,
                    "representative_candidate_label": label,
                    "current_assignment_status": assigned_status,
                    "current_assigned_reviewer_id": None,
                    "suggested_reviewer_id": target,
                    "suggestion_type": "assign_unowned_reel",
                    "suggestion_priority": "high" if review_priority == "material_change" else "medium",
                    "suggestion_reason": f"Unassigned reel with {review_priority} — suggest least-loaded reviewer.",
                    "supporting_factors": [f"review_priority={review_priority}", f"least_loaded={target}"],
                    "current_review_priority": review_priority,
                    "current_boosted_priority": queue_entry.get("boosted_priority"),
                    "current_selected_for_export": selected,
                    "current_effective_selected_for_export": effective_selected,
                })
                continue

        # 3. reassign_expired_claim
        if is_expired:
            if not config.allow_assignment_suggestions_from_expired_claims_only:
                target = least_loaded or underloaded_reviewers[0] if underloaded_reviewers else None
                if target:
                    suggestions.append({
                        "representative_candidate_key": key,
                        "representative_candidate_label": label,
                        "current_assignment_status": assigned_status,
                        "current_assigned_reviewer_id": assigned_reviewer,
                        "suggested_reviewer_id": target,
                        "suggestion_type": "reassign_expired_claim",
                        "suggestion_priority": "high",
                        "suggestion_reason": "Expired claim — suggest reassignment to least-loaded reviewer.",
                        "supporting_factors": ["expired_claim", f"least_loaded={target}"],
                        "current_review_priority": review_priority,
                        "current_boosted_priority": queue_entry.get("boosted_priority"),
                        "current_selected_for_export": selected,
                        "current_effective_selected_for_export": effective_selected,
                    })
                    continue

        # 2. reassign_from_overloaded_reviewer
        if assigned_reviewer and is_active:
            owner_workload = workload_by_reviewer.get(assigned_reviewer, {})
            owner_band = owner_workload.get("workload_band", "medium")
            if owner_band == "very_high" and underloaded_reviewers:
                target = underloaded_reviewers[0]
                # Check not pinned or continuity-sensitive.
                if not has_override and not has_human_disagreement:
                    suggestions.append({
                        "representative_candidate_key": key,
                        "representative_candidate_label": label,
                        "current_assignment_status": assigned_status,
                        "current_assigned_reviewer_id": assigned_reviewer,
                        "suggested_reviewer_id": target,
                        "suggestion_type": "reassign_from_overloaded_reviewer",
                        "suggestion_priority": "high",
                        "suggestion_reason": f"Owner '{assigned_reviewer}' is overloaded — suggest reassignment to '{target}'.",
                        "supporting_factors": [f"owner_band={owner_band}", f"underloaded={target}"],
                        "current_review_priority": review_priority,
                        "current_boosted_priority": queue_entry.get("boosted_priority"),
                        "current_selected_for_export": selected,
                        "current_effective_selected_for_export": effective_selected,
                    })
                    continue

    # Apply max suggestions cap.
    if config.max_assignment_suggestions_per_run > 0:
        priority_order = {"highest": 0, "high": 1, "medium": 2, "low": 3}
        suggestions.sort(
            key=lambda s: (
                priority_order.get(s.get("suggestion_priority", "low"), 3),
                queue_by_key.get(s["representative_candidate_key"], {}).get("rank") or 999,
                s["representative_candidate_key"],
            )
        )
        suggestions = suggestions[:config.max_assignment_suggestions_per_run]

    # Include routing recommendations.
    result = {
        "assignment_suggestions": suggestions,
        "recommended_reviewer_distribution": {
            "underloaded_reviewers": underloaded_reviewers,
            "overloaded_reviewers": overloaded_reviewers,
        },
        "blockers": [],
        "summary_stats": {
            "total_suggestions": len(suggestions),
            "assign_unowned_count": sum(1 for s in suggestions if s["suggestion_type"] == "assign_unowned_reel"),
            "reassign_overloaded_count": sum(1 for s in suggestions if s["suggestion_type"] == "reassign_from_overloaded_reviewer"),
            "reassign_expired_count": sum(1 for s in suggestions if s["suggestion_type"] == "reassign_expired_claim"),
            "keep_current_count": sum(1 for s in suggestions if s["suggestion_type"] == "keep_with_current_reviewer"),
            "escalate_count": sum(1 for s in suggestions if s["suggestion_type"] == "escalate_conflict_for_manual_resolution"),
        },
    }
    return result
