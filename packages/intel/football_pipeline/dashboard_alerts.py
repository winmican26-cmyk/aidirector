"""
Dashboard Alerts — Batch 109

Generates compact alert cards for high-priority operator conditions from
review/execution state. Deterministic, threshold-based, operator-readable.
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig


def build_dashboard_alerts(
    *,
    review_queue_summary: dict[str, Any] | None = None,
    review_conflict_surface_summary: dict[str, Any] | None = None,
    reviewer_workload_summary: dict[str, Any] | None = None,
    review_plan_execution_guardrails_summary: dict[str, Any] | None = None,
    review_outcome_tracking_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Generate alert cards for operator attention."""
    if config is None:
        config = PipelineConfig()
    if not config.dashboard_alerts_enabled:
        return {
            "dashboard_alerts": [],
            "blockers": [{"reason": "dashboard_alerts_disabled"}],
            "summary_stats": {},
        }

    alerts: list[dict[str, Any]] = []

    # 1. Pending review backlog.
    if review_queue_summary:
        queue_summary = review_queue_summary.get("summary", {})
        pending = queue_summary.get("pending_count", 0)
        if pending >= config.pending_review_alert_threshold:
            alerts.append({
                "alert_id": f"alert_pending_{uuid.uuid4().hex[:8]}",
                "alert_type": "pending_review_backlog",
                "alert_severity": "high" if pending >= 2 * config.pending_review_alert_threshold else "medium",
                "alert_title": "Pending Review Backlog",
                "alert_summary": f"{pending} reels awaiting review (threshold: {config.pending_review_alert_threshold}).",
                "supporting_counts": {"pending_count": pending, "threshold": config.pending_review_alert_threshold},
                "recommended_operator_action": "Assign reviewers or approve safe actions.",
            })

    # 2. Active conflict backlog.
    if review_conflict_surface_summary:
        conflict_stats = review_conflict_surface_summary.get("summary_stats", {})
        conflict_count = conflict_stats.get("total_conflicts", 0)
        if conflict_count >= config.conflict_alert_threshold:
            alerts.append({
                "alert_id": f"alert_conflict_{uuid.uuid4().hex[:8]}",
                "alert_type": "active_conflict_backlog",
                "alert_severity": "high",
                "alert_title": "Active Conflicts Detected",
                "alert_summary": f"{conflict_count} conflicts need resolution.",
                "supporting_counts": {"conflict_count": conflict_count},
                "recommended_operator_action": "Review and resolve conflicts before execution.",
            })

    # 3. Reviewer overload.
    if reviewer_workload_summary:
        workloads = reviewer_workload_summary.get("reviewer_workloads", [])
        overloaded = [w for w in workloads if w.get("workload_band") == "very_high"]
        if len(overloaded) >= config.very_high_workload_alert_threshold:
            names = [w["reviewer_id"] for w in overloaded]
            alerts.append({
                "alert_id": f"alert_overload_{uuid.uuid4().hex[:8]}",
                "alert_type": "reviewer_overload_detected",
                "alert_severity": "high",
                "alert_title": "Reviewer Overload Detected",
                "alert_summary": f"{len(overloaded)} reviewer(s) at very_high workload: {', '.join(names)}.",
                "supporting_counts": {"overloaded_count": len(overloaded), "reviewers": names},
                "recommended_operator_action": "Redistribute workload or pause new assignments.",
            })

    # 4. Execution blocked.
    if review_plan_execution_guardrails_summary:
        guardrail = review_plan_execution_guardrails_summary.get("guardrail_result", {})
        decision = guardrail.get("execution_decision", "")
        safe_count = guardrail.get("safe_actions_count", 0)
        if decision in ("preview_only", "blocked") and safe_count >= config.safe_actions_ready_alert_threshold:
            alerts.append({
                "alert_id": f"alert_exec_blocked_{uuid.uuid4().hex[:8]}",
                "alert_type": "execution_blocked",
                "alert_severity": "medium",
                "alert_title": "Execution Blocked",
                "alert_summary": f"{safe_count} safe actions ready but execution is {decision}.",
                "supporting_counts": {"safe_actions_count": safe_count, "decision": decision},
                "recommended_operator_action": "Check guardrails and approve execution.",
            })

    # 5. Material export change.
    if review_outcome_tracking_summary:
        outcome = review_outcome_tracking_summary.get("outcome_tracking", {})
        classification = outcome.get("outcome_classification", "")
        if classification == "material_export_change":
            net = outcome.get("net_effect_summary", {})
            alerts.append({
                "alert_id": f"alert_export_change_{uuid.uuid4().hex[:8]}",
                "alert_type": "material_export_change_detected",
                "alert_severity": "medium",
                "alert_title": "Material Export Change",
                "alert_summary": f"Export membership changed: +{net.get('effective_selected_added', 0)}/-{net.get('effective_selected_removed', 0)}.",
                "supporting_counts": net,
                "recommended_operator_action": "Verify export changes are intentional.",
            })

    # 6. Rollback activity.
    if review_outcome_tracking_summary:
        outcome = review_outcome_tracking_summary.get("outcome_tracking", {})
        classification = outcome.get("outcome_classification", "")
        if classification == "rollback_restoration":
            alerts.append({
                "alert_id": f"alert_rollback_{uuid.uuid4().hex[:8]}",
                "alert_type": "rollback_activity_detected",
                "alert_severity": "high",
                "alert_title": "Rollback Activity Detected",
                "alert_summary": "A rollback restored prior review state.",
                "supporting_counts": {"operation_type": outcome.get("operation_type")},
                "recommended_operator_action": "Review rollback rationale and verify state.",
            })

    # 7. No actionable work.
    has_pending = False
    if review_queue_summary:
        has_pending = review_queue_summary.get("summary", {}).get("pending_count", 0) > 0
    has_conflicts = False
    if review_conflict_surface_summary:
        has_conflicts = review_conflict_surface_summary.get("summary_stats", {}).get("total_conflicts", 0) > 0
    has_safe_actions = False
    if review_plan_execution_guardrails_summary:
        has_safe_actions = review_plan_execution_guardrails_summary.get("guardrail_result", {}).get("safe_actions_count", 0) > 0

    if not has_pending and not has_conflicts and not has_safe_actions:
        alerts.append({
            "alert_id": f"alert_no_work_{uuid.uuid4().hex[:8]}",
            "alert_type": "no_actionable_work",
            "alert_severity": "info",
            "alert_title": "No Actionable Work",
            "alert_summary": "No pending review, no conflicts, and no safe actions ready.",
            "supporting_counts": {"pending": 0, "conflicts": 0, "safe_actions": 0},
            "recommended_operator_action": "Job is stable; no immediate action needed.",
        })

    # 8. Review capacity available.
    if reviewer_workload_summary and has_pending:
        workloads = reviewer_workload_summary.get("reviewer_workloads", [])
        idle = [w for w in workloads if w.get("workload_band") == "idle"]
        if idle and config.include_idle_reviewers_in_dashboard:
            names = [w["reviewer_id"] for w in idle]
            alerts.append({
                "alert_id": f"alert_capacity_{uuid.uuid4().hex[:8]}",
                "alert_type": "review_capacity_available",
                "alert_severity": "low",
                "alert_title": "Review Capacity Available",
                "alert_summary": f"{len(idle)} idle reviewer(s): {', '.join(names)}.",
                "supporting_counts": {"idle_count": len(idle), "reviewers": names},
                "recommended_operator_action": "Assign pending work to idle reviewers.",
            })

    # Deterministic ordering: severity precedence, then alert_type, then alert_id.
    severity_order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    alerts.sort(key=lambda a: (severity_order.get(a["alert_severity"], 99), a["alert_type"], a["alert_id"]))

    # Cap alerts.
    if config.max_operator_alerts > 0:
        alerts = alerts[:config.max_operator_alerts]

    # Summary stats.
    high_count = sum(1 for a in alerts if a["alert_severity"] == "high")
    medium_count = sum(1 for a in alerts if a["alert_severity"] == "medium")
    low_count = sum(1 for a in alerts if a["alert_severity"] == "low")
    info_count = sum(1 for a in alerts if a["alert_severity"] == "info")

    return {
        "dashboard_alerts": alerts,
        "summary_stats": {
            "total_alerts": len(alerts),
            "high_alerts": high_count,
            "medium_alerts": medium_count,
            "low_alerts": low_count,
            "info_alerts": info_count,
        },
        "blockers": [],
    }
