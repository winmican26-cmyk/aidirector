"""
Reviewer Recommendation Engine — Batch 101

Deterministic recommendations per candidate reel based on fit matrix,
assignment state, conflict surface, queue boosts, and override suggestions.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_recommendations(
    reviewer_fit_matrix_summary: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    review_conflict_surface_summary: dict[str, Any],
    review_queue_boosts_summary: dict[str, Any],
    review_override_suggestions_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic reviewer recommendations per candidate reel."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_recommendation_engine_enabled:
        return {
            "reviewer_recommendations": [],
            "blockers": [{"reason": "reviewer_recommendation_engine_disabled"}],
            "summary_stats": {"total_recommendations": 0},
        }

    # Build fit lookup by candidate key.
    fit_by_key: dict[str, list[dict[str, Any]]] = {}
    for entry in reviewer_fit_matrix_summary.get("reviewer_fit_matrix", []):
        key = str(entry.get("representative_candidate_key") or "")
        fit_by_key.setdefault(key, []).append(entry)

    # Build conflict lookup.
    conflict_by_key: dict[str, list[dict[str, Any]]] = {}
    for c in review_conflict_surface_summary.get("conflict_entries", []):
        key = str(c.get("representative_candidate_key") or "")
        conflict_by_key.setdefault(key, []).append(c)

    # Build boost lookup.
    boost_by_key: dict[str, dict[str, Any]] = {}
    for b in review_queue_boosts_summary.get("boosted_queue_entries", []):
        key = str(b.get("representative_candidate_key") or "")
        boost_by_key[key] = b

    # Build override suggestions lookup.
    override_by_key: dict[str, list[dict[str, Any]]] = {}
    for s in review_override_suggestions_summary.get("assignment_suggestions", []):
        key = str(s.get("representative_candidate_key") or "")
        override_by_key.setdefault(key, []).append(s)

    # Build assignment lookup.
    assigned_by_key: dict[str, dict[str, Any]] = {}
    for group in ("assigned_active", "assigned_released", "assigned_expired", "assigned_overridden", "unassigned"):
        for rec in review_assignment_summary.get(group, []):
            key = str(rec.get("representative_candidate_key") or "")
            assigned_by_key[key] = rec

    # Get all candidate keys from fit matrix.
    all_keys = sorted(fit_by_key.keys())

    recommendations: list[dict[str, Any]] = []

    for key in all_keys:
        fits = fit_by_key.get(key, [])
        conflicts = conflict_by_key.get(key, [])
        boost = boost_by_key.get(key, {})
        overrides = override_by_key.get(key, [])
        assigned_rec = assigned_by_key.get(key, {})

        label = fits[0].get("representative_candidate_label", key) if fits else key
        assigned_reviewer = assigned_rec.get("assigned_reviewer_id")
        assigned_status = assigned_rec.get("assignment_status", "unassigned")

        # Sort fits by score desc.
        sorted_fits = sorted(fits, key=lambda f: -f.get("fit_score", 0.0))
        best_fit = sorted_fits[0] if sorted_fits else None
        second_fit = sorted_fits[1] if len(sorted_fits) > 1 else None

        # Determine recommendation.
        rec_type, rec_reviewer, backup_reviewer, priority, escalation, escalation_reason, next_step = _determine_recommendation(
            key, best_fit, second_fit, assigned_reviewer, assigned_status, conflicts, overrides, config,
        )

        # Compute confidence.
        if best_fit and second_fit:
            fit_gap = best_fit["fit_score"] - second_fit["fit_score"]
            confidence = min(1.0, fit_gap + 0.5)
        elif best_fit:
            confidence = min(1.0, best_fit["fit_score"] + 0.3)
        else:
            confidence = 0.0

        # Supporting factors.
        supporting: list[str] = []
        if best_fit:
            supporting.append(f"best_fit={best_fit['reviewer_id']}({best_fit['fit_score']:.2f})")
        if assigned_reviewer:
            supporting.append(f"current_owner={assigned_reviewer}")
        if conflicts:
            supporting.append(f"{len(conflicts)} conflicts detected")
        if overrides:
            supporting.append(f"{len(overrides)} override suggestions")

        # Blocking factors.
        blocking: list[str] = []
        if best_fit and best_fit.get("hard_blocked"):
            blocking.append(f"hard_block: {best_fit.get('hard_block_reason', 'unknown')}")
        for c in conflicts:
            if c.get("conflict_severity") in ("critical", "high"):
                blocking.append(f"conflict: {c.get('conflict_type', 'unknown')}")

        # Rationale.
        rationale_parts: list[str] = []
        if best_fit:
            rationale_parts.append(f"fit_score={best_fit['fit_score']:.2f}")
        if escalation:
            rationale_parts.append(f"escalation: {escalation_reason}")
        if assigned_reviewer:
            rationale_parts.append(f"current_assignment={assigned_status}")

        rec_entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "recommended_reviewer_id": rec_reviewer,
            "recommended_backup_reviewer_id": backup_reviewer,
            "recommendation_type": rec_type,
            "recommendation_confidence": round(confidence, 4),
            "recommendation_priority": priority,
            "supporting_factors": supporting,
            "blocking_factors": blocking,
            "escalation_required": escalation,
            "escalation_reason": escalation_reason,
            "current_assigned_reviewer_id": assigned_reviewer,
            "recommended_next_step": next_step,
            "recommendation_rationale": "; ".join(rationale_parts),
        }
        recommendations.append(rec_entry)

    # Sort by priority, then key.
    priority_order = {"urgent": 0, "very_high": 1, "high": 2, "normal": 3, "low": 4}
    recommendations.sort(
        key=lambda r: (
            priority_order.get(r.get("recommendation_priority", "low"), 4),
            r["representative_candidate_key"],
        )
    )

    # Apply max cap.
    if config.max_reviewer_recommendations_per_run > 0:
        recommendations = recommendations[:config.max_reviewer_recommendations_per_run]

    return {
        "reviewer_recommendations": recommendations,
        "blockers": [],
        "summary_stats": {
            "total_recommendations": len(recommendations),
        },
    }


def _determine_recommendation(
    key: str, best_fit: dict[str, Any] | None, second_fit: dict[str, Any] | None,
    assigned_reviewer: str | None, assigned_status: str,
    conflicts: list[dict[str, Any]], overrides: list[dict[str, Any]], config: PipelineConfig,
) -> tuple[str, str | None, str | None, str, bool, str | None, str]:
    """Determine recommendation type, reviewer, priority, etc."""
    # 1. Active conflict requiring escalation.
    high_conflicts = [c for c in conflicts if c.get("conflict_severity") in ("critical", "high")]
    if high_conflicts:
        return (
            "escalate_to_manual_resolution",
            assigned_reviewer,
            None,
            "urgent",
            True,
            high_conflicts[0].get("conflict_type", "conflict_detected"),
            "manual_escalation",
        )

    # 2. Continuity-sensitive reel should stay with current reviewer.
    if assigned_reviewer and assigned_status == "assigned_active":
        if config.prefer_current_reviewer_for_overridden_reels:
            # Check if best fit recommends keeping.
            if best_fit and best_fit.get("recommended_action") == "keep_with_current_reviewer":
                return (
                    "keep_with_current_reviewer",
                    assigned_reviewer,
                    None,
                    "high",
                    False,
                    None,
                    "keep_current_claim",
                )

    # 3. Strong fit exists and reel unassigned.
    if best_fit and not assigned_reviewer:
        if best_fit["fit_score"] >= config.minimum_reviewer_fit_score and best_fit.get("recommended_action") == "assign":
            backup = second_fit["reviewer_id"] if second_fit and second_fit["fit_score"] >= config.minimum_reviewer_fit_score else None
            priority = "very_high" if best_fit["fit_band"] == "excellent" else "high"
            return (
                "assign_to_reviewer",
                best_fit["reviewer_id"],
                backup,
                priority,
                False,
                None,
                "claim_for_review",
            )

    # 4. Overloaded current owner with better alternative.
    if assigned_reviewer and best_fit:
        if best_fit["reviewer_id"] != assigned_reviewer and best_fit["fit_score"] >= 0.60:
            return (
                "reassign_to_better_fit",
                best_fit["reviewer_id"],
                assigned_reviewer,
                "high",
                False,
                None,
                "reassign_after_release",
            )

    # 5. Hard blocked — no valid reviewer.
    if best_fit and best_fit.get("hard_blocked"):
        return (
            "no_valid_reviewer_found",
            None,
            None,
            "normal",
            True,
            best_fit.get("hard_block_reason"),
            "wait_for_claim_expiry",
        )

    # 6. Default — keep with current or hold.
    if assigned_reviewer:
        return (
            "keep_with_current_reviewer",
            assigned_reviewer,
            None,
            "normal",
            False,
            None,
            "keep_current_claim",
        )

    if best_fit and best_fit["fit_score"] >= config.minimum_reviewer_fit_score:
        return (
            "assign_to_reviewer",
            best_fit["reviewer_id"],
            None,
            "normal",
            False,
            None,
            "claim_for_review",
        )

    return (
        "hold_due_to_conflict",
        None,
        None,
        "low",
        False,
        None,
        "wait_for_claim_expiry",
    )
