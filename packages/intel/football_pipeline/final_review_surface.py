"""
Final Review Surface Data Layer — Batch 86

Merges final decision audit, export, and ranking summaries into one
compact review-ready structure per candidate reel. Designed for direct
consumption by the review UI without additional joins or lookups.

This does NOT change scoring, ranking, or export logic.
"""
from __future__ import annotations

from typing import Any


def build_final_review_surface(
    reel_ranking: dict[str, Any],
    final_export: dict[str, Any],
    final_decision_audit: dict[str, Any],
    review_actions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact, UI-ready review summary from final artifacts.

    Each review entry includes:
    * representative_candidate_key
    * representative_candidate_label
    * selected_for_export
    * final_export_path (if selected)
    * presented_reel_path (if available)
    * raw_reel_path (if available)
    * final_reel_rank
    * final_reel_score
    * refined_candidate_confidence
    * status_impact
    * downstream_effect
    * exclusion_reason (if excluded)
    * concise_decision_rationale
    * review_priority (highest / high / medium / low)
    * review_badges (list of simple labels)
    * review_revision (from review actions, if available)
    * review_state_hash (from review actions, if available)
    """
    # Build decision lookup (already merged confidence + ranking + export)
    decision_lookup: dict[str, dict[str, Any]] = {}
    for decision in final_decision_audit.get("all_decisions", []):
        key = str(decision.get("representative_candidate_key") or "")
        if key:
            decision_lookup[key] = decision

    # Build ranking lookup for reel paths
    ranking_lookup: dict[str, dict[str, Any]] = {}
    for reel in reel_ranking.get("ranked_reels", []) + reel_ranking.get("excluded_reels", []):
        key = str(reel.get("representative_candidate_key") or "")
        if key:
            ranking_lookup[key] = reel

    # Build export lookup for export paths
    export_lookup: dict[str, dict[str, Any]] = {}
    for reel in final_export.get("selected_reels", []) + final_export.get("excluded_reels", []):
        key = str(reel.get("representative_candidate_key") or "")
        if key:
            export_lookup[key] = reel

    # Build review actions lookup for concurrency metadata
    actions_lookup: dict[str, dict[str, Any]] = {}
    if review_actions:
        for record in review_actions.get("all_review_actions", []):
            key = str(record.get("representative_candidate_key") or "")
            if key:
                actions_lookup[key] = record

    # Build review entries from all known candidates
    all_keys = set(decision_lookup.keys()) | set(ranking_lookup.keys()) | set(export_lookup.keys())
    review_entries: list[dict[str, Any]] = []

    for key in all_keys:
        decision = decision_lookup.get(key, {})
        ranking = ranking_lookup.get(key, {})
        export = export_lookup.get(key, {})

        rep_label = str(
            decision.get("representative_candidate_label")
            or ranking.get("representative_candidate_label")
            or export.get("representative_candidate_label")
            or key
        )
        selected = bool(decision.get("selected_for_export", False))
        final_export_path = decision.get("final_export_path") or export.get("final_export_path")
        presented_reel_path = ranking.get("presented_reel_path")
        raw_reel_path = ranking.get("raw_reel_path")
        final_reel_rank = decision.get("final_reel_rank") or ranking.get("final_reel_rank")
        final_reel_score = float(decision.get("final_reel_score", 0.0) or 0.0)
        refined_candidate_confidence = float(decision.get("refined_candidate_confidence", 0.0) or 0.0)
        status_impact = decision.get("status_impact", "unknown")
        downstream_effect = decision.get("downstream_effect", "unknown")
        exclusion_reason = decision.get("exclusion_reason") or export.get("exclusion_reason")
        concise_rationale = decision.get("concise_decision_rationale", "")

        # Generate review badges
        review_badges = _generate_review_badges(selected, status_impact, refined_candidate_confidence, final_reel_rank)

        # Determine review priority
        review_priority = _determine_review_priority(selected, final_reel_rank, refined_candidate_confidence, status_impact)

        review_entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": rep_label,
            "selected_for_export": selected,
            "final_export_path": final_export_path,
            "presented_reel_path": presented_reel_path,
            "raw_reel_path": raw_reel_path,
            "final_reel_rank": final_reel_rank,
            "final_reel_score": round(final_reel_score, 4),
            "refined_candidate_confidence": round(refined_candidate_confidence, 4),
            "status_impact": status_impact,
            "downstream_effect": downstream_effect,
            "exclusion_reason": exclusion_reason,
            "concise_decision_rationale": concise_rationale,
            "review_priority": review_priority,
            "review_badges": review_badges,
            "review_revision": actions_lookup.get(key, {}).get("review_revision"),
            "review_state_hash": actions_lookup.get(key, {}).get("review_state_hash"),
        }
        review_entries.append(review_entry)

    # Sort deterministically by review priority then rank then key
    priority_order = {"highest": 0, "high": 1, "medium": 2, "low": 3}
    review_entries.sort(
        key=lambda e: (
            priority_order.get(e["review_priority"], 99),
            e["final_reel_rank"] or 999,
            str(e["representative_candidate_key"]),
        )
    )

    # Separate by selection status
    selected_reels = [e for e in review_entries if e["selected_for_export"]]
    excluded_reels = [e for e in review_entries if not e["selected_for_export"]]

    return {
        "total_reels": len(review_entries),
        "selected_for_export": selected_reels,
        "excluded_from_export": excluded_reels,
        "all_review_entries": review_entries,
        "blockers": [],
    }


def _generate_review_badges(
    selected: bool,
    status_impact: str,
    confidence: float,
    rank: int | None,
) -> list[str]:
    """Generate simple review badge labels for a reel."""
    badges: list[str] = []

    # Selection badge
    if selected:
        badges.append("selected")
    else:
        badges.append("excluded")

    # Confidence badges
    if confidence >= 0.7:
        badges.append("high_confidence")
    elif confidence < 0.5:
        badges.append("low_confidence")

    # Ranking badge
    if rank is not None and rank == 1:
        badges.append("top_ranked")

    # Status-specific badges
    if "confidence" in status_impact.lower() and "excluded" in status_impact.lower():
        badges.append("confidence_blocked")
    elif "limit" in status_impact.lower() or "rank" in status_impact.lower():
        if not selected:
            badges.append("ranking_limited")

    return badges


def _determine_review_priority(
    selected: bool,
    rank: int | None,
    confidence: float,
    status_impact: str,
) -> str:
    """Determine review priority for deterministic ordering.

    Priority levels:
    - highest: selected + top-ranked
    - high: selected + lower-ranked
    - medium: excluded + high-confidence
    - low: excluded + low-confidence
    """
    if selected:
        if rank is not None and rank <= 1:
            return "highest"
        return "high"
    else:
        # Excluded reels
        if confidence >= 0.5:
            return "medium"  # Excluded but had decent confidence — worth reviewing
        return "low"  # Low confidence exclusion — lowest review priority
