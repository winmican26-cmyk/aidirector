"""
Operator Dashboard Summary — Batch 109

Condenses all review-and-execution state into one compact control-plane artifact.
Single source for future UI homepage, ops/QA view, and admin monitoring.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_operator_dashboard_summary(
    *,
    final_review_surface_summary: dict[str, Any] | None = None,
    review_queue_summary: dict[str, Any] | None = None,
    review_assignment_summary: dict[str, Any] | None = None,
    reviewer_workload_summary: dict[str, Any] | None = None,
    review_conflict_surface_summary: dict[str, Any] | None = None,
    review_queue_boosts_summary: dict[str, Any] | None = None,
    review_plan_execution_guardrails_summary: dict[str, Any] | None = None,
    reviewer_action_recommendations_summary: dict[str, Any] | None = None,
    review_session_plans_summary: dict[str, Any] | None = None,
    review_execution_receipt_summary: dict[str, Any] | None = None,
    review_outcome_tracking_summary: dict[str, Any] | None = None,
    unified_audit_timeline_summary: dict[str, Any] | None = None,
    dashboard_alerts_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build unified operator dashboard from all available sources."""
    if config is None:
        config = PipelineConfig()
    if not config.operator_dashboard_summary_enabled:
        return {
            "dashboard": None,
            "blockers": [{"reason": "operator_dashboard_summary_disabled"}],
            "summary_stats": {},
        }

    # Check if any sources available.
    sources = [
        final_review_surface_summary, review_queue_summary, review_assignment_summary,
        reviewer_workload_summary, review_conflict_surface_summary, review_queue_boosts_summary,
        reviewer_action_recommendations_summary, review_session_plans_summary,
        review_execution_receipt_summary, review_outcome_tracking_summary,
        unified_audit_timeline_summary, dashboard_alerts_summary,
    ]
    if not any(s for s in sources):
        return {
            "dashboard": None,
            "blockers": [{"reason": "no_dashboard_sources_available"}],
            "summary_stats": {},
        }

    # Job overview.
    total_reels = 0
    selected = 0
    excluded = 0
    pending_review = 0
    reviewed_confirmed = 0
    reviewed_rejected = 0
    reviewed_overridden = 0

    if final_review_surface_summary:
        surface_entries = final_review_surface_summary.get("all_review_entries", [])
        total_reels = len(surface_entries)
        for entry in surface_entries:
            if entry.get("selected_for_export"):
                selected += 1
            else:
                excluded += 1

    if review_queue_summary:
        queue_summary = review_queue_summary.get("summary", {})
        pending_review = queue_summary.get("pending_count", 0)
        reviewed_confirmed = queue_summary.get("confirmed_count", 0)
        reviewed_rejected = queue_summary.get("rejected_count", 0)
        reviewed_overridden = queue_summary.get("overridden_count", 0)

    # Review pressure.
    needs_attention = 0
    new_candidates = 0
    material_changes = 0
    boosted_urgent = 0
    conflict_count = 0

    if review_queue_summary:
        queue_summary = review_queue_summary.get("summary", {})
        needs_attention = queue_summary.get("needs_attention_count", 0)
        new_candidates = queue_summary.get("new_candidates_count", 0)
        material_changes = queue_summary.get("material_changes_count", 0)

    if review_queue_boosts_summary:
        for entry in review_queue_boosts_summary.get("boosted_queue_entries", []):
            if entry.get("boosted_priority") == "urgent":
                boosted_urgent += 1

    if review_conflict_surface_summary:
        conflict_count = review_conflict_surface_summary.get("summary_stats", {}).get("total_conflicts", 0)

    # Assignment status.
    assigned_active = 0
    assigned_expired = 0
    unassigned_count = 0
    claimed_by_current = None

    if review_assignment_summary:
        assign_stats = review_assignment_summary.get("summary_stats", {})
        assigned_active = assign_stats.get("total_assigned_active", 0)
        assigned_expired = assign_stats.get("total_expired_claims", 0)
        unassigned_count = assign_stats.get("total_unassigned", 0)
        claimed_by_current = assign_stats.get("total_assigned_to_current_reviewer")

    # Reviewer capacity.
    very_high_load = 0
    high_load = 0
    medium_load = 0
    low_load = 0
    idle_count = 0

    if reviewer_workload_summary:
        for wl in reviewer_workload_summary.get("reviewer_workloads", []):
            band = wl.get("workload_band", "")
            if band == "very_high":
                very_high_load += 1
            elif band == "high":
                high_load += 1
            elif band == "medium":
                medium_load += 1
            elif band == "low":
                low_load += 1
            elif band == "idle":
                idle_count += 1

    # Execution status.
    safe_actions_ready = 0
    manual_actions_pending = 0
    blocked_actions = 0
    receipt_status = None

    if review_plan_execution_guardrails_summary:
        guardrail = review_plan_execution_guardrails_summary.get("guardrail_result", {})
        safe_actions_ready = guardrail.get("safe_actions_count", 0)
        manual_actions_pending = guardrail.get("manual_actions_count", 0)
        blocked_actions = guardrail.get("blocked_actions_count", 0)

    if review_execution_receipt_summary:
        receipt = review_execution_receipt_summary.get("execution_receipt", {})
        receipt_status = receipt.get("receipt_status")

    # Recent activity.
    timeline_total = 0
    executions_count = 0
    rollbacks_count = 0
    latest_event_time = None

    if unified_audit_timeline_summary and config.include_recent_activity_in_dashboard:
        timeline = unified_audit_timeline_summary.get("timeline", {})
        tl_summary = timeline.get("timeline_summary", {})
        timeline_total = tl_summary.get("total_events", 0)
        executions_count = tl_summary.get("total_executions", 0)
        rollbacks_count = tl_summary.get("total_rollbacks", 0)
        latest_event_time = timeline.get("latest_event_time")

    # Top attention candidates (from queue summary).
    top_attention: list[dict[str, Any]] = []
    if review_queue_summary:
        for entry in review_queue_summary.get("all_queue_entries", []):
            top_attention.append({
                "representative_candidate_key": entry.get("representative_candidate_key"),
                "representative_candidate_label": entry.get("representative_candidate_label"),
                "review_priority": entry.get("queue_priority"),
                "boosted_priority": None,
                "selected_for_export": entry.get("selected_for_export"),
                "effective_selected_for_export": entry.get("effective_selected_for_export"),
                "refined_candidate_confidence": entry.get("confidence"),
                "exclusion_reason": None,
                "recommended_reviewer_focus": None,
            })
        # Sort by queue priority, then key.
        priority_order = {
            "review_needed": 0, "newly_added": 1, "material_change": 2,
            "review_overridden": 3, "review_confirmed": 4, "review_rejected": 5,
        }
        top_attention.sort(
            key=lambda c: (priority_order.get(c.get("review_priority", ""), 99), c.get("representative_candidate_key", ""))
        )
        if config.max_operator_attention_candidates > 0:
            top_attention = top_attention[:config.max_operator_attention_candidates]

    # Top boosted candidates (from queue boosts).
    top_boosted: list[dict[str, Any]] = []
    if review_queue_boosts_summary:
        boosted_entries = []
        for entry in review_queue_boosts_summary.get("boosted_queue_entries", []):
            boosted_entries.append({
                "representative_candidate_key": entry.get("representative_candidate_key"),
                "representative_candidate_label": entry.get("representative_candidate_label"),
                "boost_score": entry.get("boost_score", 0),
                "boost_reasons": entry.get("boost_reasons", []),
            })
        boosted_entries.sort(key=lambda b: (-b.get("boost_score", 0), b.get("representative_candidate_key", "")))
        if config.max_operator_boosted_candidates > 0:
            boosted_entries = boosted_entries[:config.max_operator_boosted_candidates]
        top_boosted = boosted_entries

    # Operator alerts.
    operator_alerts = []
    if dashboard_alerts_summary:
        operator_alerts = dashboard_alerts_summary.get("dashboard_alerts", [])

    # Summary rationale.
    rationale_parts: list[str] = []
    if total_reels > 0:
        rationale_parts.append(f"Job has {total_reels} reels")
        if pending_review > 0:
            rationale_parts.append(f"{pending_review} pending review")
        if conflict_count > 0:
            rationale_parts.append(f"{conflict_count} active conflicts")
        if safe_actions_ready > 0:
            rationale_parts.append(f"{safe_actions_ready} safe actions ready")
        if very_high_load > 0:
            rationale_parts.append(f"{very_high_load} overloaded reviewers")
    else:
        rationale_parts.append("No review data available")

    if not rationale_parts:
        rationale_parts.append("Job is stable: no pending review, no active conflicts, and no executable actions.")

    dashboard = {
        "job_overview": {
            "total_reels": total_reels,
            "selected_for_export": selected,
            "excluded_from_export": excluded,
            "pending_review": pending_review,
            "reviewed_confirmed": reviewed_confirmed,
            "reviewed_rejected": reviewed_rejected,
            "reviewed_overridden": reviewed_overridden,
        },
        "review_pressure": {
            "needs_attention_count": needs_attention,
            "new_candidates_count": new_candidates,
            "material_changes_count": material_changes,
            "boosted_urgent_count": boosted_urgent,
            "conflict_count": conflict_count,
        },
        "assignment_status": {
            "assigned_active_count": assigned_active,
            "assigned_expired_count": assigned_expired,
            "unassigned_count": unassigned_count,
            "claimed_by_current_reviewer_count": claimed_by_current,
        },
        "reviewer_capacity": {
            "very_high_load_count": very_high_load,
            "high_load_count": high_load,
            "medium_load_count": medium_load,
            "low_load_count": low_load,
            "idle_count": idle_count,
        },
        "execution_status": {
            "safe_actions_ready_count": safe_actions_ready,
            "manual_actions_pending_count": manual_actions_pending,
            "blocked_actions_count": blocked_actions,
            "receipt_status": receipt_status,
        },
        "recent_activity": {
            "timeline_total_events": timeline_total,
            "executions_count": executions_count,
            "rollbacks_count": rollbacks_count,
            "latest_event_time": latest_event_time,
        },
        "top_attention_candidates": top_attention,
        "top_boosted_candidates": top_boosted,
        "operator_alerts": operator_alerts,
        "operator_summary_rationale": "; ".join(rationale_parts) + ".",
    }

    return {
        "dashboard": dashboard,
        "blockers": [],
        "summary_stats": {
            "total_reels": total_reels,
            "pending_review": pending_review,
            "conflict_count": conflict_count,
            "safe_actions_ready": safe_actions_ready,
        },
    }
