"""
Final Decision Audit Layer — Batch 85

Merges downstream confidence, ranking, and export summaries into one
concise per-candidate decision view that explains exactly why each
candidate reel was ranked, selected for export, or excluded.

This does NOT redesign scoring. It ONLY unifies existing outputs.
"""
from __future__ import annotations

from typing import Any


def build_final_decision_audit(
    confidence_refinement: dict[str, Any] | None,
    reel_ranking: dict[str, Any],
    final_export: dict[str, Any],
) -> dict[str, Any]:
    """Build a unified final decision audit from downstream summaries.

    Each decision entry includes:
    * representative_candidate_key
    * representative_candidate_label
    * refined_candidate_confidence
    * status_impact (selected_for_export / excluded_by_confidence / excluded_by_ranking / excluded_by_score)
    * downstream_effect (how confidence affected the outcome)
    * final_reel_score
    * final_reel_rank
    * selected_for_export (bool)
    * final_export_path (if selected)
    * exclusion_reason (if excluded)
    * concise_decision_rationale
    * decision_trace (confidence -> ranking -> export)
    """
    # Build confidence lookup
    confidence_lookup: dict[str, dict[str, Any]] = {}
    if confidence_refinement:
        for candidate in confidence_refinement.get("refined_candidates", []):
            key = str(candidate.get("representative_candidate_key") or "")
            if key:
                confidence_lookup[key] = candidate

    # Build ranking lookup
    ranking_lookup: dict[str, dict[str, Any]] = {}
    for reel in reel_ranking.get("ranked_reels", []) + reel_ranking.get("excluded_reels", []):
        key = str(reel.get("representative_candidate_key") or "")
        if key:
            ranking_lookup[key] = reel

    # Build export lookup
    export_lookup: dict[str, dict[str, Any]] = {}
    for reel in final_export.get("selected_reels", []) + final_export.get("excluded_reels", []):
        key = str(reel.get("representative_candidate_key") or "")
        if key:
            export_lookup[key] = reel

    # Build decision entries for all known candidates
    all_keys = set(confidence_lookup.keys()) | set(ranking_lookup.keys()) | set(export_lookup.keys())
    decisions: list[dict[str, Any]] = []

    for key in all_keys:
        confidence_data = confidence_lookup.get(key, {})
        ranking_data = ranking_lookup.get(key, {})
        export_data = export_lookup.get(key, {})

        refined_confidence = float(confidence_data.get("refined_candidate_confidence", 0.0) or 0.0)
        final_reel_score = float(ranking_data.get("final_reel_score", 0.0) or 0.0)
        final_reel_rank = ranking_data.get("final_reel_rank")
        rep_label = str(ranking_data.get("representative_candidate_label") or confidence_data.get("representative_candidate_label") or export_data.get("representative_candidate_label") or key)

        # Determine export status
        selected_for_export = key in [str(r.get("representative_candidate_key")) for r in final_export.get("selected_reels", [])]
        final_export_path = export_data.get("final_export_path") if selected_for_export else None
        exclusion_reason = export_data.get("exclusion_reason") or ranking_data.get("exclusion_reason")

        # Determine status impact
        status_impact = _determine_status_impact(selected_for_export, exclusion_reason, confidence_data, ranking_data)

        # Determine downstream effect
        downstream_effect = _determine_downstream_effect(confidence_data, ranking_data, export_data)

        # Build concise rationale
        concise_rationale = _build_decision_rationale(
            rep_label=rep_label,
            refined_confidence=refined_confidence,
            final_reel_score=final_reel_score,
            final_reel_rank=final_reel_rank,
            selected=selected_for_export,
            status_impact=status_impact,
            exclusion_reason=exclusion_reason,
        )

        # Build decision trace
        decision_trace = _build_decision_trace(confidence_data, ranking_data, export_data)

        decision_entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": rep_label,
            "refined_candidate_confidence": round(refined_confidence, 4),
            "status_impact": status_impact,
            "downstream_effect": downstream_effect,
            "final_reel_score": round(final_reel_score, 4),
            "final_reel_rank": final_reel_rank,
            "selected_for_export": selected_for_export,
            "final_export_path": final_export_path,
            "exclusion_reason": exclusion_reason,
            "concise_decision_rationale": concise_rationale,
            "decision_trace": decision_trace,
        }
        decisions.append(decision_entry)

    # Sort deterministically: selected first, then by rank (asc), then by key (asc)
    def sort_key(entry: dict[str, Any]) -> tuple:
        rank = entry.get("final_reel_rank") or 999
        selected = 0 if entry.get("selected_for_export") else 1
        return (selected, rank, str(entry.get("representative_candidate_key") or ""))

    decisions.sort(key=sort_key)

    return {
        "total_candidates": len(decisions),
        "selected_for_export": [d for d in decisions if d["selected_for_export"]],
        "excluded_from_export": [d for d in decisions if not d["selected_for_export"]],
        "all_decisions": decisions,
        "blockers": [],
    }


def _determine_status_impact(
    selected: bool,
    exclusion_reason: str | None,
    confidence_data: dict[str, Any],
    ranking_data: dict[str, Any],
) -> str:
    """Determine the primary status impact for this candidate."""
    if selected:
        return "selected_for_export"

    # Determine why excluded
    if exclusion_reason:
        reason_lower = exclusion_reason.lower()
        if "confidence" in reason_lower:
            return "excluded_by_confidence"
        if "score" in reason_lower:
            return "excluded_by_score"
        if "rank" in reason_lower or "limit" in reason_lower or "top" in reason_lower:
            return "excluded_by_ranking_limit"
        if "upstream blocker" in reason_lower:
            return "excluded_by_upstream_blocker"

    # Fallback: check if score was too low
    final_score = float(ranking_data.get("final_reel_score", 0.0) or 0.0)
    if final_score < 0.3:
        return "excluded_by_low_score"

    return "excluded_by_ranking"


def _determine_downstream_effect(
    confidence_data: dict[str, Any],
    ranking_data: dict[str, Any],
    export_data: dict[str, Any],
) -> str:
    """Determine how confidence affected the downstream outcome."""
    if not confidence_data:
        return "no_confidence_data_available"

    refined_confidence = float(confidence_data.get("refined_candidate_confidence", 0.0) or 0.0)
    selected_for_export = "final_export_path" in export_data or export_data.get("selected_for_export", False)

    if refined_confidence >= 0.7:
        if selected_for_export:
            return "high_confidence_supported_export"
        return "high_confidence_but_excluded_by_other_factors"
    elif refined_confidence >= 0.5:
        if selected_for_export:
            return "moderate_confidence_supported_export"
        return "moderate_confidence_insufficient_for_export"
    else:
        if selected_for_export:
            return "low_confidence_export_despite_confidence"
        return "low_confidence_contributed_to_exclusion"


def _build_decision_rationale(
    rep_label: str,
    refined_confidence: float,
    final_reel_score: float,
    final_reel_rank: int | None,
    selected: bool,
    status_impact: str,
    exclusion_reason: str | None,
) -> str:
    """Build a concise, human-readable decision rationale."""
    rank_str = f"rank #{final_reel_rank}" if final_reel_rank else "unranked"

    if selected:
        return (
            f"{rep_label} ({rank_str}, score {final_reel_score:.3f}, confidence {refined_confidence:.3f}): "
            f"Selected for export. {status_impact.replace('_', ' ').title()}."
        )
    else:
        reason = exclusion_reason or "No explicit exclusion reason provided"
        return (
            f"{rep_label} ({rank_str}, score {final_reel_score:.3f}, confidence {refined_confidence:.3f}): "
            f"Excluded from export. {reason}"
        )


def _build_decision_trace(
    confidence_data: dict[str, Any],
    ranking_data: dict[str, Any],
    export_data: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build a step-by-step decision trace showing the pipeline path."""
    trace: list[dict[str, Any]] = []

    # Confidence stage
    if confidence_data:
        trace.append({
            "stage": "confidence_refinement",
            "refined_candidate_confidence": round(float(confidence_data.get("refined_candidate_confidence", 0.0) or 0.0), 4),
            "refined_quality_score": round(float(confidence_data.get("refined_quality_score", 0.0) or 0.0), 4),
            "merge_confidence": round(float(confidence_data.get("merge_confidence", 0.0) or 0.0), 4),
            "status": "confidence_computed",
        })
    else:
        trace.append({
            "stage": "confidence_refinement",
            "status": "no_confidence_data",
        })

    # Ranking stage
    if ranking_data:
        trace.append({
            "stage": "reel_ranking",
            "final_reel_score": round(float(ranking_data.get("final_reel_score", 0.0) or 0.0), 4),
            "final_reel_rank": ranking_data.get("final_reel_rank"),
            "score_breakdown": ranking_data.get("score_breakdown", {}),
            "exclusion_reason": ranking_data.get("exclusion_reason"),
            "status": "ranked" if ranking_data.get("exclusion_reason") is None else "excluded_during_ranking",
        })
    else:
        trace.append({
            "stage": "reel_ranking",
            "status": "no_ranking_data",
        })

    # Export stage
    if export_data:
        trace.append({
            "stage": "final_export",
            "selected_for_export": "final_export_path" in export_data or export_data.get("selected_for_export", False),
            "final_export_path": export_data.get("final_export_path"),
            "exclusion_reason": export_data.get("exclusion_reason"),
            "status": "selected_for_export" if export_data.get("final_export_path") else "excluded_from_export",
        })
    else:
        trace.append({
            "stage": "final_export",
            "status": "no_export_data",
        })

    return trace
