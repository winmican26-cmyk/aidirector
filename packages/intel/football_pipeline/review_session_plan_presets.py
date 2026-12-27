"""
Review Session Plan Presets — Batch 102

Reusable preset templates the UI can show as one-click planning options.
Advisory only in Batch 102.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_session_plan_presets(
    review_session_plans_summary: dict[str, Any],
    reviewer_action_recommendations_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build reusable session plan presets from plans and recommendations."""
    if config is None:
        config = PipelineConfig()
    if not config.review_session_plan_presets_enabled:
        return {
            "session_plan_presets": [],
            "blockers": [{"reason": "review_session_plan_presets_disabled"}],
            "summary_stats": {"total_presets": 0},
        }

    plans = review_session_plans_summary.get("review_session_plans", [])
    recs = reviewer_action_recommendations_summary.get("reviewer_action_recommendations", [])

    # Group plans and recommendations by type/pattern.
    plan_by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for plan in plans:
        rid = plan.get("reviewer_id", "unknown")
        plan_by_reviewer.setdefault(rid, []).append(plan)

    recs_by_type: dict[str, list[dict[str, Any]]] = {}
    for r in recs:
        action_type = r.get("action_recommendation_type", "hold_no_action")
        recs_by_type.setdefault(action_type, []).append(r)

    presets: list[dict[str, Any]] = []

    # 1. fast_path_selected_reels
    fast_path_recs = [r for r in recs if r.get("action_recommendation_type") == "approve_reel"]
    if fast_path_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in fast_path_recs])))
        presets.append({
            "preset_id": "preset_fast_path",
            "preset_type": "fast_path_selected_reels",
            "preset_title": "Fast-Path Selected Reels",
            "preset_description": f"Batch approve {len(fast_path_recs)} high-confidence selected reels.",
            "target_reviewer_id": fast_path_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(fast_path_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in fast_path_recs],
            "execution_mode": "safe_batch_only",
            "safe_to_apply_directly": all(r.get("safe_for_batch_execution") for r in fast_path_recs),
            "preset_rationale": "High confidence selected reels with no risk factors.",
        })

    # 2. review_new_high_confidence_candidates
    high_conf_recs = [r for r in recs if r.get("action_recommendation_type") == "claim_then_review" and r.get("action_priority") in ("high", "very_high")]
    if high_conf_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in high_conf_recs])))
        presets.append({
            "preset_id": "preset_high_conf_new",
            "preset_type": "review_new_high_confidence_candidates",
            "preset_title": "Review New High-Confidence Candidates",
            "preset_description": f"Claim and review {len(high_conf_recs)} high-priority unassigned reels.",
            "target_reviewer_id": high_conf_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(high_conf_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in high_conf_recs],
            "execution_mode": "claim_then_review",
            "safe_to_apply_directly": all(r.get("safe_for_batch_execution") for r in high_conf_recs),
            "preset_rationale": "High-priority unassigned reels recommended for review.",
        })

    # 3. cleanup_low_confidence_selected
    low_conf_recs = [r for r in recs if r.get("action_recommendation_type") == "reject_reel"]
    if low_conf_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in low_conf_recs])))
        presets.append({
            "preset_id": "preset_low_conf_cleanup",
            "preset_type": "cleanup_low_confidence_selected",
            "preset_title": "Cleanup Low-Confidence Selected",
            "preset_description": f"Batch reject {len(low_conf_recs)} low-confidence selected reels.",
            "target_reviewer_id": low_conf_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(low_conf_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in low_conf_recs],
            "execution_mode": "safe_batch_only",
            "safe_to_apply_directly": all(r.get("safe_for_batch_execution") for r in low_conf_recs),
            "preset_rationale": "Low confidence selected reels recommended for rejection.",
        })

    # 4. resolve_material_changes
    material_recs = [r for r in recs if r.get("review_context") == "material_change"]
    if material_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in material_recs])))
        presets.append({
            "preset_id": "preset_material_changes",
            "preset_type": "resolve_material_changes",
            "preset_title": "Resolve Material Changes",
            "preset_description": f"Review {len(material_recs)} reels with material changes.",
            "target_reviewer_id": material_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(material_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in material_recs],
            "execution_mode": "manual_only",
            "safe_to_apply_directly": False,
            "preset_rationale": "Material changes require careful manual review.",
        })

    # 5. handle_conflicts_only
    conflict_recs = [r for r in recs if r.get("action_recommendation_type") == "escalate_conflict"]
    if conflict_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in conflict_recs])))
        presets.append({
            "preset_id": "preset_conflicts",
            "preset_type": "handle_conflicts_only",
            "preset_title": "Handle Conflicts Only",
            "preset_description": f"Escalate {len(conflict_recs)} conflict reels.",
            "target_reviewer_id": conflict_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(conflict_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in conflict_recs],
            "execution_mode": "escalation_only",
            "safe_to_apply_directly": False,
            "preset_rationale": "Conflicts require manual escalation — no batch execution.",
        })

    # 6. refresh_expiring_claims
    refresh_recs = [r for r in recs if r.get("action_recommendation_type") == "refresh_claim"]
    if refresh_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in refresh_recs])))
        presets.append({
            "preset_id": "preset_refresh_claims",
            "preset_type": "refresh_expiring_claims",
            "preset_title": "Refresh Expiring Claims",
            "preset_description": f"Refresh {len(refresh_recs)} expiring claims.",
            "target_reviewer_id": refresh_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(refresh_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in refresh_recs],
            "execution_mode": "safe_batch_only",
            "safe_to_apply_directly": all(r.get("safe_for_batch_execution") for r in refresh_recs),
            "preset_rationale": "Claims expiring soon — refresh to maintain ownership.",
        })

    # 7. balanced_next_10_actions
    top_recs = recs[:10]
    if top_recs:
        plan_ids = list(set(p["plan_id"] for p in plans if any(k in p.get("target_reel_keys", []) for k in [r["representative_candidate_key"] for r in top_recs])))
        presets.append({
            "preset_id": "preset_balanced_10",
            "preset_type": "balanced_next_10_actions",
            "preset_title": "Balanced Next 10 Actions",
            "preset_description": f"Process top {len(top_recs)} recommended actions across all priorities.",
            "target_reviewer_id": top_recs[0].get("recommended_reviewer_id"),
            "recommended_action_count": len(top_recs),
            "included_plan_ids": plan_ids[:3],
            "included_reel_keys": [r["representative_candidate_key"] for r in top_recs],
            "execution_mode": "batch_first_then_manual",
            "safe_to_apply_directly": all(r.get("safe_for_batch_execution") for r in top_recs),
            "preset_rationale": "Balanced mix of safe batch and manual actions.",
        })

    # Sort deterministically.
    preset_order = {
        "fast_path_selected_reels": 0,
        "review_new_high_confidence_candidates": 1,
        "cleanup_low_confidence_selected": 2,
        "resolve_material_changes": 3,
        "handle_conflicts_only": 4,
        "refresh_expiring_claims": 5,
        "balanced_next_10_actions": 6,
    }
    presets.sort(key=lambda p: (preset_order.get(p.get("preset_type"), 99), p["preset_id"]))

    # Cap presets.
    if config.max_review_session_plan_presets_per_run > 0:
        presets = presets[:config.max_review_session_plan_presets_per_run]

    return {
        "session_plan_presets": presets,
        "blockers": [],
        "summary_stats": {
            "total_presets": len(presets),
        },
    }
