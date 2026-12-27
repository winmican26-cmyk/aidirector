"""
Review Session Plan Builder — Batch 102

Groups per-reel action recommendations into session-sized action plans per reviewer.
"""
from __future__ import annotations

import uuid
from typing import Any

from .config import PipelineConfig


def build_review_session_plans(
    reviewer_action_recommendations_summary: dict[str, Any],
    reviewer_inbox_summary: dict[str, Any],
    reviewer_workload_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build review session plans grouped by reviewer."""
    if config is None:
        config = PipelineConfig()
    if not config.review_session_plan_builder_enabled:
        return {
            "review_session_plans": [],
            "blockers": [{"reason": "review_session_plan_builder_disabled"}],
            "summary_stats": {"total_plans": 0},
        }

    recommendations = reviewer_action_recommendations_summary.get("reviewer_action_recommendations", [])

    # Group by reviewer.
    by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for rec in recommendations:
        rid = str(rec.get("recommended_reviewer_id") or "unassigned")
        by_reviewer.setdefault(rid, []).append(rec)

    # Build workload lookup.
    workload_by_reviewer: dict[str, dict[str, Any]] = {}
    for wl in reviewer_workload_summary.get("reviewer_workloads", []):
        workload_by_reviewer[wl["reviewer_id"]] = wl

    plans: list[dict[str, Any]] = []

    for reviewer_id in sorted(by_reviewer.keys()):
        recs = by_reviewer[reviewer_id]

        # Sort by priority.
        priority_order = {"urgent": 0, "very_high": 1, "high": 2, "normal": 3, "low": 4}
        recs.sort(
            key=lambda r: (
                priority_order.get(r.get("action_priority", "low"), 4),
                r["representative_candidate_key"],
            )
        )

        # Cap actions.
        if config.max_review_session_plan_actions > 0:
            recs = recs[:config.max_review_session_plan_actions]

        # Separate safe batch vs manual vs escalation.
        safe_batch_recs = [r for r in recs if r.get("safe_for_batch_execution") and r.get("recommended_session_action") in ("approve", "reject", "claim_for_review")]
        manual_recs = [r for r in recs if r.get("requires_manual_confirmation")]
        escalation_recs = [r for r in recs if r.get("action_recommendation_type") == "escalate_conflict"]
        other_recs = [r for r in recs if r not in safe_batch_recs and r not in manual_recs and r not in escalation_recs]

        # Build safe batch action groups.
        safe_batch_groups = _build_safe_batch_groups(safe_batch_recs, config)

        # Build manual review groups.
        manual_groups = _build_manual_groups(manual_recs)

        # Build escalation groups.
        escalation_groups = _build_escalation_groups(escalation_recs)

        # Determine plan type.
        plan_type = _determine_plan_type(recs, escalation_recs, safe_batch_recs, manual_recs)

        # Determine plan priority.
        plan_priority = recs[0].get("action_priority", "normal") if recs else "normal"

        # Build recommended action sequence.
        action_sequence = _build_action_sequence(safe_batch_recs, manual_recs, escalation_recs, other_recs)

        # Rationale.
        rationale_parts: list[str] = []
        rationale_parts.append(f"{len(recs)} actions planned")
        if safe_batch_groups:
            rationale_parts.append(f"{len(safe_batch_groups)} safe batch groups")
        if manual_groups:
            rationale_parts.append(f"{len(manual_groups)} manual review groups")
        if escalation_recs:
            rationale_parts.append(f"{len(escalation_recs)} escalations")

        plan = {
            "plan_id": f"plan_{reviewer_id}_{uuid.uuid4().hex[:8]}",
            "reviewer_id": reviewer_id,
            "plan_type": plan_type,
            "plan_priority": plan_priority,
            "estimated_total_actions": len(recs),
            "estimated_safe_batch_actions": len(safe_batch_recs),
            "estimated_manual_actions": len(manual_recs) + len(escalation_recs),
            "recommended_action_sequence": action_sequence,
            "target_reel_keys": [r["representative_candidate_key"] for r in recs],
            "safe_batch_action_groups": safe_batch_groups,
            "manual_review_groups": manual_groups,
            "escalation_groups": escalation_groups,
            "plan_rationale": "; ".join(rationale_parts),
        }
        plans.append(plan)

    # Sort by plan priority.
    priority_order = {"urgent": 0, "very_high": 1, "high": 2, "normal": 3, "low": 4}
    plans.sort(
        key=lambda p: (
            priority_order.get(p.get("plan_priority", "low"), 4),
            p["reviewer_id"],
        )
    )

    # Cap plans.
    if config.max_review_session_plans_per_run > 0:
        plans = plans[:config.max_review_session_plans_per_run]

    return {
        "review_session_plans": plans,
        "blockers": [],
        "summary_stats": {
            "total_plans": len(plans),
            "total_actions_planned": sum(p["estimated_total_actions"] for p in plans),
        },
    }


def _build_safe_batch_groups(recs: list[dict[str, Any]], config: PipelineConfig) -> list[dict[str, Any]]:
    """Group safe batch recommendations by action type."""
    groups: list[dict[str, Any]] = []
    by_action: dict[str, list[str]] = {}
    for r in recs:
        action = r.get("recommended_session_action", "no_action")
        by_action.setdefault(action, []).append(r["representative_candidate_key"])

    action_names = {
        "approve": "approve_all_fast_path",
        "reject": "reject_all_low_confidence_selected",
        "claim_for_review": "claim_all_unassigned_recommended",
    }

    for action, keys in by_action.items():
        name = action_names.get(action, f"batch_{action}")
        groups.append({
            "batch_action_name": name,
            "target_keys": sorted(keys),
            "reason": f"Safe batch {action} for {len(keys)} reels.",
            "safe_to_execute": True,
        })

    return groups


def _build_manual_groups(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group manual-recommendation reels by reason."""
    groups: list[dict[str, Any]] = []
    by_reason: dict[str, list[str]] = {}
    for r in recs:
        ctx = r.get("review_context", "manual_review")
        by_reason.setdefault(ctx, []).append(r["representative_candidate_key"])

    for reason, keys in by_reason.items():
        groups.append({
            "group_type": reason,
            "target_keys": sorted(keys),
            "reason": f"Manual review needed: {reason}.",
            "count": len(keys),
        })

    return groups


def _build_escalation_groups(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group escalation items."""
    if not recs:
        return []
    return [{
        "escalation_type": "conflict_resolution",
        "target_keys": sorted(r["representative_candidate_key"] for r in recs),
        "reason": f"{len(recs)} conflicts requiring manual escalation.",
        "count": len(recs),
    }]


def _determine_plan_type(recs: list[dict[str, Any]], escalation_recs: list[dict[str, Any]], safe_batch_recs: list[dict[str, Any]], manual_recs: list[dict[str, Any]]) -> str:
    """Determine session plan type."""
    if escalation_recs and not safe_batch_recs:
        return "conflict_resolution_session"
    if safe_batch_recs and not manual_recs and not escalation_recs:
        return "fast_path_approval_session"
    if manual_recs and not safe_batch_recs:
        return "high_risk_cleanup_session"
    if safe_batch_recs and manual_recs:
        return "mixed_priority_session"
    if any(r.get("action_recommendation_type") == "claim_then_review" for r in recs):
        return "claim_and_review_session"
    if any(r.get("action_recommendation_type") in ("refresh_claim", "release_claim") for r in recs):
        return "continuity_follow_up_session"
    return "mixed_priority_session"


def _build_action_sequence(safe: list[dict[str, Any]], manual: list[dict[str, Any]], escalation: list[dict[str, Any]], other: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build ordered action sequence."""
    sequence: list[dict[str, Any]] = []
    step = 1

    # 1. Escalations first.
    if escalation:
        keys = [r["representative_candidate_key"] for r in escalation]
        sequence.append({
            "step": step,
            "action": "escalate",
            "target_keys": keys,
            "description": f"Escalate {len(keys)} conflict reels.",
        })
        step += 1

    # 2. Safe batch approvals.
    approve_keys = [r["representative_candidate_key"] for r in safe if r.get("recommended_session_action") == "approve"]
    if approve_keys:
        sequence.append({
            "step": step,
            "action": "approve",
            "target_keys": approve_keys,
            "description": f"Approve {len(approve_keys)} fast-path reels.",
        })
        step += 1

    # 3. Safe batch rejections.
    reject_keys = [r["representative_candidate_key"] for r in safe if r.get("recommended_session_action") == "reject"]
    if reject_keys:
        sequence.append({
            "step": step,
            "action": "reject",
            "target_keys": reject_keys,
            "description": f"Reject {len(reject_keys)} low-confidence reels.",
        })
        step += 1

    # 4. Safe batch claims.
    claim_keys = [r["representative_candidate_key"] for r in safe if r.get("recommended_session_action") == "claim_for_review"]
    if claim_keys:
        sequence.append({
            "step": step,
            "action": "claim",
            "target_keys": claim_keys,
            "description": f"Claim {len(claim_keys)} unassigned reels.",
        })
        step += 1

    # 5. Manual items.
    if manual:
        keys = [r["representative_candidate_key"] for r in manual]
        sequence.append({
            "step": step,
            "action": "manual_review",
            "target_keys": keys,
            "description": f"Manually review {len(keys)} reels.",
        })
        step += 1

    # 6. Other.
    if other:
        keys = [r["representative_candidate_key"] for r in other]
        sequence.append({
            "step": step,
            "action": "other",
            "target_keys": keys,
            "description": f"Process {len(keys)} other reels.",
        })

    return sequence
