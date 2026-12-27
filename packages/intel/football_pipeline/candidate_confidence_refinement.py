from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def refine_candidate_confidence(
    candidates: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Refine downstream candidate confidence by combining multiple signals.

    Takes a list of candidate dicts (each may contain event scores, quality
    refinement, merge confidence, category diversity, clip count, etc.)
    and produces a single refined confidence score per candidate.

    This does NOT add new models or tracking. It only recombines signals
    already available from upstream pipeline layers into a clearer
    downstream confidence signal.
    """
    if not config.candidate_confidence_refinement_enabled:
        return {
            "refined_candidates": [],
            "blockers": [{"reason": "candidate_confidence_refinement_disabled"}],
        }

    if not candidates:
        return {
            "refined_candidates": [],
            "blockers": [{"reason": "no_candidates_available"}],
        }

    weights = _resolve_weights(config)
    min_confidence = float(config.minimum_refined_candidate_confidence or 0.0)
    penalty_mode = str(config.candidate_confidence_penalty_mode or "additive")

    refined: list[dict[str, Any]] = []

    for candidate in candidates:
        rep_key = str(candidate.get("representative_candidate_key") or "")
        rep_label = str(candidate.get("representative_candidate_label") or rep_key)

        if not rep_key:
            continue

        # --- Gather upstream signals ---
        original_score = float(candidate.get("final_score", 0.0) or 0.0)
        refined_quality = float(candidate.get("refined_quality_score", 0.0) or 0.0)
        merge_conf = float(candidate.get("merge_confidence", 0.0) or 0.0)
        categories = candidate.get("included_categories", []) or candidate.get("event_type_mix", [])
        diversity = len(set(str(c) for c in categories))
        clip_count = int(candidate.get("clip_count", 0) or candidate.get("total_clip_count", 0) or 0)
        reel_score = float(candidate.get("final_reel_score", 0.0) or 0.0)

        # --- Compute component scores ---
        # Evidence strength: blend of original score + refined quality
        evidence_strength = min(1.0, (original_score * 0.5) + (refined_quality * 0.5))

        # Cross-asset coherence: merge confidence if available
        cross_asset_coherence = merge_conf if merge_conf > 0 else (0.5 if original_score > 0.3 else 0.0)

        # Category diversity signal
        diversity_score = min(1.0, diversity / 3.0)

        # Clip count saturation (more clips = more evidence, up to a point)
        saturation_score = min(1.0, clip_count / 8.0)

        # Reel completeness (if reel ranking has already happened)
        reel_completeness = min(1.0, reel_score / 0.8) if reel_score > 0 else 0.0

        # --- Weak-signal penalties ---
        weak_signal_penalty = 0.0
        if original_score < 0.2:
            weak_signal_penalty += 0.15
        if refined_quality > 0 and refined_quality < 0.2:
            weak_signal_penalty += 0.15
        if diversity < 2:
            weak_signal_penalty += 0.05
        if saturation_score < 0.25:
            weak_signal_penalty += 0.05

        # --- Weighted combination ---
        raw_confidence = (
            float(weights.get("evidence_strength", 0.25)) * evidence_strength
            + float(weights.get("cross_asset_coherence", 0.25)) * cross_asset_coherence
            + float(weights.get("category_diversity", 0.15)) * diversity_score
            + float(weights.get("clip_count_saturation", 0.15)) * saturation_score
            + float(weights.get("reel_completeness", 0.20)) * reel_completeness
        )

        # Apply penalties.
        if penalty_mode == "additive":
            refined_confidence = max(0.0, raw_confidence - weak_signal_penalty)
        else:  # multiplicative
            penalty_factor = max(0.0, 1.0 - weak_signal_penalty)
            refined_confidence = raw_confidence * penalty_factor

        refined_confidence = round(max(0.0, min(1.0, refined_confidence)), 4)

        # --- Status impact ---
        status_impact = "unchanged"
        downstream_effect = "none"
        if refined_confidence < min_confidence:
            status_impact = "demoted"
            downstream_effect = "excluded_from_shortlist"
        elif refined_confidence < original_score * 0.7 and original_score > 0:
            status_impact = "ranked_lower"
            downstream_effect = "re_ranked_with_lower_priority"
        elif refined_confidence > original_score * 1.1 and original_score > 0:
            status_impact = "promoted"
            downstream_effect = "re_ranked_with_higher_priority"

        # If config says confidence affects reel ranking or export.
        if config.candidate_confidence_affects_reel_ranking and status_impact != "unchanged":
            downstream_effect = f"reel_ranking_affected_{downstream_effect}"
        if config.candidate_confidence_affects_final_export and status_impact != "unchanged":
            downstream_effect = f"export_affected_{downstream_effect}"

        # --- Rationale ---
        rationale = (
            f"Candidate confidence refined to {refined_confidence:.3f}. "
            f"Evidence strength {evidence_strength:.3f}, "
            f"cross-asset coherence {cross_asset_coherence:.3f}, "
            f"diversity {diversity_score:.3f}, "
            f"clip saturation {saturation_score:.3f}."
        )
        if reel_completeness > 0:
            rationale += f" Reel completeness {reel_completeness:.3f}."
        if weak_signal_penalty > 0:
            rationale += f" Weak-signal penalty −{weak_signal_penalty:.3f}."
        if status_impact != "unchanged":
            rationale += f" Status: {status_impact}."

        refined.append({
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "original_upstream_scores": {
                "final_score": round(original_score, 4),
                "refined_quality_score": round(refined_quality, 4) if refined_quality > 0 else None,
                "merge_confidence": round(merge_conf, 4) if merge_conf > 0 else None,
                "final_reel_score": round(reel_score, 4) if reel_score > 0 else None,
            },
            "refined_candidate_confidence": refined_confidence,
            "confidence_breakdown": {
                "evidence_strength": round(evidence_strength, 4),
                "cross_asset_coherence": round(cross_asset_coherence, 4),
                "category_diversity": round(diversity_score, 4),
                "clip_count_saturation": round(saturation_score, 4),
                "reel_completeness": round(reel_completeness, 4),
                "weak_signal_penalty": round(weak_signal_penalty, 4),
            },
            "confidence_rationale": rationale,
            "status_impact": status_impact,
            "downstream_effect": downstream_effect,
        })

    # Sort by refined confidence (desc), then key (asc).
    refined.sort(
        key=lambda item: (
            -float(item.get("refined_candidate_confidence", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )

    return {
        "refined_candidates": refined,
        "blockers": [],
    }


def _resolve_weights(config: PipelineConfig) -> dict[str, float]:
    """Resolve confidence refinement weights from config."""
    default_weights = {
        "evidence_strength": 0.25,
        "cross_asset_coherence": 0.25,
        "category_diversity": 0.15,
        "clip_count_saturation": 0.15,
        "reel_completeness": 0.20,
    }

    configured = config.candidate_confidence_refinement_weights or {}
    if configured:
        weights = dict(default_weights)
        weights.update(configured)
        return weights
    return default_weights
