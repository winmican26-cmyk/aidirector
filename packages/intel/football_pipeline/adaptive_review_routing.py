"""
Adaptive Review Routing — Batch 101

UI-ready routing buckets and workload-aware routing recommendations.
Groups recommendations into: ready_now, keep_current, escalations, blocked, backup_pool.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_adaptive_review_routing(
    reviewer_recommendations_summary: dict[str, Any],
    reviewer_fit_matrix_summary: dict[str, Any],
    reviewer_workload_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build adaptive review routing with routing groups and badges."""
    if config is None:
        config = PipelineConfig()
    if not config.adaptive_review_routing_enabled:
        return {
            "adaptive_review_routes": [],
            "routing_groups": {
                "ready_now": [],
                "keep_current": [],
                "escalations": [],
                "blocked": [],
                "backup_pool": [],
            },
            "blockers": [{"reason": "adaptive_review_routing_disabled"}],
            "summary_stats": {"total_routes": 0},
        }

    # Build workload lookup.
    workload_by_reviewer: dict[str, dict[str, Any]] = {}
    for wl in reviewer_workload_summary.get("reviewer_workloads", []):
        workload_by_reviewer[wl["reviewer_id"]] = wl

    # Build queue lookup.
    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    routes: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {
        "ready_now": [],
        "keep_current": [],
        "escalations": [],
        "blocked": [],
        "backup_pool": [],
    }

    for rec in reviewer_recommendations_summary.get("reviewer_recommendations", []):
        key = str(rec.get("representative_candidate_key") or "")
        label = str(rec.get("representative_candidate_label") or key)
        rec_type = str(rec.get("recommendation_type", ""))
        rec_reviewer = rec.get("recommended_reviewer_id")
        backup_reviewer = rec.get("recommended_backup_reviewer_id")
        priority = str(rec.get("recommendation_priority", "normal"))
        escalation = bool(rec.get("escalation_required", False))
        next_step = str(rec.get("recommended_next_step", ""))
        blocking_factors = rec.get("blocking_factors", [])
        supporting_factors = rec.get("supporting_factors", [])
        confidence = float(rec.get("recommendation_confidence", 0.0) or 0.0)

        # Determine route status.
        if rec_type == "escalate_to_manual_resolution":
            route_status = "needs_manual_resolution"
            group_key = "escalations"
        elif rec_type == "keep_with_current_reviewer":
            route_status = "keep_current_owner"
            group_key = "keep_current"
        elif rec_type == "no_valid_reviewer_found" or rec_type == "hold_due_to_conflict":
            route_status = "routing_blocked"
            group_key = "blocked"
        elif backup_reviewer and not escalation:
            route_status = "backup_only"
            group_key = "backup_pool"
        else:
            route_status = "ready_for_assignment"
            group_key = "ready_now"

        # Determine estimated review mode.
        review_mode = _determine_review_mode(rec_type, confidence, blocking_factors)

        # Determine route badges.
        badges = _determine_route_badges(
            rec_type, confidence, blocking_factors, supporting_factors, escalation,
        )

        route_entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "route_status": route_status,
            "recommended_reviewer_id": rec_reviewer,
            "backup_reviewer_id": backup_reviewer,
            "route_priority": priority,
            "route_reason": rec.get("recommendation_rationale", ""),
            "escalation_required": escalation,
            "estimated_review_mode": review_mode,
            "route_badges": badges,
        }
        routes.append(route_entry)
        groups[group_key].append(route_entry)

    # Apply max routes cap.
    if config.max_adaptive_review_routes_per_run > 0:
        routes = routes[:config.max_adaptive_review_routes_per_run]
        for g in groups:
            groups[g] = [r for r in routes if r in groups.get(g, [])]

    return {
        "adaptive_review_routes": routes,
        "routing_groups": groups,
        "blockers": [],
        "summary_stats": {
            "total_routes": len(routes),
            "ready_now_count": len(groups.get("ready_now", [])),
            "keep_current_count": len(groups.get("keep_current", [])),
            "escalations_count": len(groups.get("escalations", [])),
            "blocked_count": len(groups.get("blocked", [])),
            "backup_pool_count": len(groups.get("backup_pool", [])),
        },
    }


def _determine_review_mode(
    rec_type: str, confidence: float, blocking_factors: list[str],
) -> str:
    """Determine estimated review mode."""
    if rec_type == "escalate_to_manual_resolution":
        return "conflict_resolution_review"
    if rec_type == "no_valid_reviewer_found":
        return "senior_review"
    if blocking_factors:
        return "careful_review"
    if confidence >= 0.70:
        return "fast_path_review"
    return "normal_review"


def _determine_route_badges(
    rec_type: str, confidence: float, blocking_factors: list[str],
    supporting_factors: list[str], escalation: bool,
) -> list[str]:
    """Determine route badges."""
    badges: list[str] = []
    if confidence >= 0.70 and not blocking_factors:
        badges.append("high_confidence_fast_path")
    elif confidence >= 0.50:
        badges.append("high_fit")
    if "continuity" in " ".join(supporting_factors).lower():
        badges.append("continuity_preferred")
    if blocking_factors:
        badges.append("conflict_present")
    if "reassign" in rec_type.lower():
        badges.append("overloaded_reassignment")
    if escalation:
        badges.append("manual_resolution_needed")
    return badges
