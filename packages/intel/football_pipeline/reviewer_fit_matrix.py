"""
Reviewer Fit Matrix — Batch 101

For each (candidate reel, reviewer) pair, compute a deterministic fit score
and routing rationale from workload, analytics, consistency, annotations,
evidence, queue, and conflicts.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_fit_matrix(
    reviewer_workload_summary: dict[str, Any],
    reviewer_performance_analytics_summary: dict[str, Any],
    reviewer_decision_consistency_summary: dict[str, Any],
    reviewer_pattern_insights_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    review_annotations_summary: dict[str, Any],
    review_evidence_cards_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build fit matrix for each (candidate, reviewer) pair."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_fit_matrix_enabled:
        return {
            "reviewer_fit_matrix": [],
            "blockers": [{"reason": "reviewer_fit_matrix_disabled"}],
            "summary_stats": {"total_entries": 0, "total_reviewers": 0, "total_candidates": 0},
        }

    # Collect reviewer IDs from workloads and analytics.
    reviewer_ids: set[str] = set()
    for wl in reviewer_workload_summary.get("reviewer_workloads", []):
        reviewer_ids.add(wl["reviewer_id"])
    for a in reviewer_performance_analytics_summary.get("reviewer_analytics", []):
        reviewer_ids.add(a["reviewer_id"])

    # Build lookups.
    workload_by_reviewer: dict[str, dict[str, Any]] = {}
    for wl in reviewer_workload_summary.get("reviewer_workloads", []):
        workload_by_reviewer[wl["reviewer_id"]] = wl

    analytics_by_reviewer: dict[str, dict[str, Any]] = {}
    for a in reviewer_performance_analytics_summary.get("reviewer_analytics", []):
        analytics_by_reviewer[a["reviewer_id"]] = a

    consistency_by_reviewer: dict[str, dict[str, Any]] = {}
    for c in reviewer_decision_consistency_summary.get("reviewer_consistency", []):
        consistency_by_reviewer[c["reviewer_id"]] = c

    insights_by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for i in reviewer_pattern_insights_summary.get("reviewer_pattern_insights", []):
        insights_by_reviewer.setdefault(i["reviewer_id"], []).append(i)

    annotations_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_annotations_summary.get("annotation_records", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            annotations_by_key[key] = rec

    cards_by_key: dict[str, dict[str, Any]] = {}
    for card in review_evidence_cards_summary.get("evidence_cards", []):
        key = str(card.get("representative_candidate_key") or "")
        if key:
            cards_by_key[key] = card

    # Collect candidate reels.
    candidates: list[dict[str, Any]] = []
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            candidates.append(entry)

    candidates.sort(key=lambda e: str(e.get("representative_candidate_key", "")))
    sorted_reviewers = sorted(reviewer_ids)

    fit_entries: list[dict[str, Any]] = []

    for candidate in candidates:
        key = str(candidate.get("representative_candidate_key") or "")
        label = str(candidate.get("representative_candidate_label") or key)
        changed = bool(candidate.get("changed_since_last_run", False))
        review_state = str(candidate.get("review_state", "unreviewed"))
        confidence = float(candidate.get("confidence", 0.0) or 0.0)
        delta_reasons = candidate.get("delta_reasons", [])
        assigned_reviewer = candidate.get("assigned_reviewer_id")

        ann = annotations_by_key.get(key, {})
        card = cards_by_key.get(key, {})
        tags = ann.get("annotation_tags", [])

        for reviewer_id in sorted_reviewers:
            workload = workload_by_reviewer.get(reviewer_id, {})
            analytics = analytics_by_reviewer.get(reviewer_id, {})
            consistency = consistency_by_reviewer.get(reviewer_id, {})
            reviewer_insights = insights_by_reviewer.get(reviewer_id, [])

            # Compute fit components (each 0-1).
            workload_suitability = _workload_suitability(workload, config)
            consistency_score = consistency.get("consistency_score", 0.0)
            continuity_suitability = _continuity_suitability(reviewer_id, assigned_reviewer, review_state, analytics, config)
            behavior_suitability = _behavior_suitability(analytics, reviewer_id, tags, confidence, config)
            annotation_affinity = _annotation_affinity(reviewer_id, tags, reviewer_insights)
            conflict_penalty = _conflict_penalty(reviewer_insights, reviewer_id, key)

            # Weighted fit score.
            total_weight = sum([
                config.reviewer_fit_workload_weight,
                config.reviewer_fit_consistency_weight,
                config.reviewer_fit_continuity_weight,
                config.reviewer_fit_behavior_weight,
                config.reviewer_fit_annotation_affinity_weight,
                config.reviewer_fit_conflict_penalty_weight,
            ])
            if total_weight > 0:
                fit_score = (
                    workload_suitability * config.reviewer_fit_workload_weight
                    + consistency_score * config.reviewer_fit_consistency_weight
                    + continuity_suitability * config.reviewer_fit_continuity_weight
                    + behavior_suitability * config.reviewer_fit_behavior_weight
                    + annotation_affinity * config.reviewer_fit_annotation_affinity_weight
                    + conflict_penalty * config.reviewer_fit_conflict_penalty_weight
                ) / total_weight
            else:
                fit_score = 0.0
            fit_score = max(0.0, min(1.0, fit_score))

            # Determine band.
            if fit_score >= 0.80:
                fit_band = "excellent"
            elif fit_score >= 0.60:
                fit_band = "good"
            elif fit_score >= 0.40:
                fit_band = "moderate"
            elif fit_score >= 0.20:
                fit_band = "weak"
            else:
                fit_band = "avoid"

            # Recommended action.
            hard_blocked, hard_block_reason = _check_hard_blocks(
                reviewer_id, assigned_reviewer, review_state, analytics, config,
            )

            if hard_blocked:
                recommended_action = "avoid_assignment"
            elif fit_band in ("excellent", "good") and not assigned_reviewer:
                recommended_action = "assign"
            elif reviewer_id == assigned_reviewer:
                recommended_action = "keep_with_current_reviewer"
            elif fit_band == "avoid":
                recommended_action = "avoid_assignment"
            else:
                recommended_action = "assign"

            # Routing rationale.
            rationale_parts: list[str] = []
            rationale_parts.append(f"workload={workload_suitability:.2f}")
            rationale_parts.append(f"consistency={consistency_score:.2f}")
            rationale_parts.append(f"continuity={continuity_suitability:.2f}")
            rationale_parts.append(f"behavior={behavior_suitability:.2f}")

            entry = {
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "reviewer_id": reviewer_id,
                "fit_score": round(fit_score, 4),
                "fit_band": fit_band,
                "fit_breakdown": {
                    "workload_suitability": round(workload_suitability, 4),
                    "consistency_score": round(consistency_score, 4),
                    "continuity_suitability": round(continuity_suitability, 4),
                    "behavior_suitability": round(behavior_suitability, 4),
                    "annotation_affinity": round(annotation_affinity, 4),
                    "conflict_penalty": round(conflict_penalty, 4),
                },
                "routing_rationale": "; ".join(rationale_parts),
                "recommended_action": recommended_action,
                "hard_blocked": hard_blocked,
                "hard_block_reason": hard_block_reason,
            }
            fit_entries.append(entry)

    # Sort deterministically: candidate key asc, fit score desc, reviewer_id asc.
    fit_entries.sort(
        key=lambda e: (
            e["representative_candidate_key"],
            -e["fit_score"],
            e["reviewer_id"],
        )
    )

    total_reviewers = len(sorted_reviewers)
    total_candidates = len(candidates)

    return {
        "reviewer_fit_matrix": fit_entries,
        "blockers": [],
        "summary_stats": {
            "total_entries": len(fit_entries),
            "total_reviewers": total_reviewers,
            "total_candidates": total_candidates,
        },
    }


def _workload_suitability(workload: dict[str, Any], config: PipelineConfig) -> float:
    """1.0 for idle/low, 0.0 for very_high."""
    band = workload.get("workload_band", "medium")
    band_scores = {"idle": 1.0, "low": 0.8, "medium": 0.5, "high": 0.2, "very_high": 0.0}
    return band_scores.get(band, 0.5)


def _continuity_suitability(
    reviewer_id: str, assigned_reviewer: str | None, review_state: str,
    analytics: dict[str, Any], config: PipelineConfig,
) -> float:
    """High if reviewer is current owner, moderate otherwise."""
    if assigned_reviewer and reviewer_id == assigned_reviewer:
        return 0.9
    if assigned_reviewer and reviewer_id != assigned_reviewer:
        return 0.3
    return 0.5


def _behavior_suitability(
    analytics: dict[str, Any], reviewer_id: str, tags: list[str],
    confidence: float, config: PipelineConfig,
) -> float:
    """Score based on behavior profile and reel characteristics."""
    profile = analytics.get("reviewer_behavior_profile", "insufficient_data")
    profile_scores = {
        "machine_aligned": 0.7,
        "selective_overrider": 0.6,
        "aggressive_overrider": 0.3,
        "conservative_rejector": 0.4,
        "balanced_reviewer": 0.6,
        "insufficient_data": 0.5,
    }
    base = profile_scores.get(profile, 0.5)

    # Boost for high-confidence reels if machine-aligned.
    if confidence >= config.reviewer_high_confidence_threshold and config.prefer_machine_aligned_reviewers_for_high_confidence_reels:
        if profile == "machine_aligned":
            base = min(1.0, base + 0.15)

    # Boost for excluded high-interest if selective_overrider.
    if "high_interest" in tags and config.prefer_selective_overriders_for_excluded_high_interest_reels:
        if profile == "selective_overrider":
            base = min(1.0, base + 0.15)

    return base


def _annotation_affinity(reviewer_id: str, tags: list[str], reviewer_insights: list[dict[str, Any]]) -> float:
    """Score based on whether reviewer has positive response to reel tags."""
    if not tags:
        return 0.5
    # Check insights for annotation-sensitive patterns.
    positive_patterns = []
    for insight in reviewer_insights:
        if insight.get("insight_type") == "annotation_sensitive_pattern":
            evidence = insight.get("pattern_evidence", [])
            for ev in evidence:
                if "action=approves" in str(ev):
                    positive_patterns.append(ev)
    if positive_patterns:
        return 0.8
    return 0.5


def _conflict_penalty(reviewer_insights: list[dict[str, Any]], reviewer_id: str, key: str) -> float:
    """1.0 means no penalty, 0.0 means full penalty."""
    high_severity = sum(1 for i in reviewer_insights if i.get("insight_severity") == "high")
    if high_severity >= 2:
        return 0.2
    elif high_severity >= 1:
        return 0.5
    return 1.0


def _check_hard_blocks(
    reviewer_id: str, assigned_reviewer: str | None, review_state: str,
    analytics: dict[str, Any], config: PipelineConfig,
) -> tuple[bool, str | None]:
    """Check if reviewer is hard-blocked from this reel."""
    # Insufficient data.
    if analytics.get("reviewer_behavior_profile") == "insufficient_data":
        return True, "insufficient_reviewer_data"
    return False, None
