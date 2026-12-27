from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def rank_candidate_reels(
    presented_reels: list[dict[str, Any]],
    *,
    config: PipelineConfig,
    confidence_refinement: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rank presented candidate reels deterministically.

    Takes presented candidate reels and produces a ranked shortlist using
    deterministic signals such as:
    * underlying candidate rank/score
    * reel clip count
    * included category diversity
    * total reel duration fitness
    * presence of dribble clips
    * presence of build-up clips
    * presentation completeness
    * refined candidate confidence (when enabled)

    Reels below the minimum score threshold are explicitly excluded.

    This does NOT claim named-player ranking. It only ranks weak-identity
    reels by evidence strength.
    """
    if not config.candidate_reel_ranking_enabled:
        return {
            "ranked_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "candidate_reel_ranking_disabled"}],
        }

    if not presented_reels:
        return {
            "ranked_reels": [],
            "excluded_reels": [],
            "blockers": [{"reason": "no_presented_reels_available"}],
        }

    weights = _resolve_weights(config)
    min_score = float(config.minimum_candidate_reel_score or 0.0)
    max_reels = int(config.max_ranked_candidate_reels or 0)
    prefer_diversity = bool(config.prefer_category_diversity_in_candidate_reel_ranking)
    affects_ranking = bool(config.candidate_confidence_affects_reel_ranking)

    # Build confidence lookup.
    confidence_lookup: dict[str, float] = {}
    for rc in (confidence_refinement or {}).get("refined_candidates", []):
        key = str(rc.get("representative_candidate_key") or "")
        confidence_lookup[key] = float(rc.get("refined_candidate_confidence", 0.0) or 0.0)

    scored: list[dict[str, Any]] = []

    for reel in presented_reels:
        rep_key = str(reel.get("representative_candidate_key") or "")
        rep_label = str(reel.get("representative_candidate_label") or rep_key)
        rank = reel.get("rank")
        raw_path = str(reel.get("raw_reel_path") or "")
        presented_path = str(reel.get("presented_reel_output_path") or "")
        blocker = reel.get("blocker")

        if not rep_key:
            continue

        # Compute score with optional confidence integration.
        score, breakdown = _compute_reel_score(
            reel, weights=weights, prefer_diversity=prefer_diversity,
            confidence=confidence_lookup.get(rep_key) if affects_ranking else None,
        )

        # Build ranked entry.
        ranked_entry: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "upstream_rank": rank,
            "raw_reel_path": raw_path,
            "presented_reel_path": presented_path,
            "final_reel_score": score,
            "score_breakdown": breakdown,
            "rationale": _build_reel_ranking_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=rank,
                score=score,
                breakdown=breakdown,
            ),
            "blocker": blocker,
        }

        # Determine exclusion.
        if blocker:
            ranked_entry["exclusion_reason"] = f"Upstream blocker: {blocker}"
        elif score < min_score:
            ranked_entry["exclusion_reason"] = (
                f"Score {score:.3f} is below minimum threshold {min_score:.3f}."
            )
        else:
            ranked_entry["exclusion_reason"] = None

        scored.append(ranked_entry)

    # Separate ranked vs excluded.
    ranked = [e for e in scored if e["exclusion_reason"] is None]
    excluded = [e for e in scored if e["exclusion_reason"] is not None]

    # Sort ranked by final score (desc), then by key (asc).
    ranked.sort(
        key=lambda item: (
            -float(item.get("final_reel_score", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )

    # Assign final ranks.
    for idx, entry in enumerate(ranked, start=1):
        entry["final_reel_rank"] = idx

    # Trim to max.
    if max_reels > 0 and len(ranked) > max_reels:
        trimmed = ranked[max_reels:]
        for entry in trimmed:
            entry["exclusion_reason"] = (
                f"Ranked {entry['final_reel_rank']} but limited to top {max_reels}."
            )
            excluded.append(entry)
        ranked = ranked[:max_reels]

    # Sort excluded by score (desc) then key (asc).
    excluded.sort(
        key=lambda item: (
            -float(item.get("final_reel_score", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )

    return {
        "ranked_reels": ranked,
        "excluded_reels": excluded,
        "blockers": [],
    }


def _resolve_weights(config: PipelineConfig) -> dict[str, float]:
    """Resolve ranking weights from config."""
    default_weights = {
        "underlying_candidate_rank": 0.20,
        "reel_clip_count": 0.15,
        "category_diversity": 0.15,
        "duration_fitness": 0.10,
        "dribble_presence": 0.15,
        "build_up_presence": 0.10,
        "presentation_completeness": 0.15,
    }

    configured = config.candidate_reel_ranking_weights or {}
    if configured:
        weights = dict(default_weights)
        weights.update(configured)
        return weights
    return default_weights


def _compute_reel_score(
    reel: dict[str, Any],
    *,
    weights: dict[str, float],
    prefer_diversity: bool,
    confidence: float | None = None,
) -> tuple[float, dict[str, float]]:
    """Compute a ranking score for a presented candidate reel.

    Returns (total_score, breakdown_dict).
    Score is a weighted sum of normalized signals (0.0-1.0 scale).
    """
    breakdown: dict[str, float] = {}

    # Upstream candidate rank signal (lower rank = better).
    upstream_rank = reel.get("upstream_rank")
    if upstream_rank is not None and upstream_rank > 0:
        rank_score = max(0.0, 1.0 - (float(upstream_rank) - 1.0) * 0.2)
    else:
        rank_score = 0.5  # Default for unranked.
    breakdown["underlying_candidate_rank"] = round(rank_score * weights["underlying_candidate_rank"], 4)

    # Reel clip count (from presented reel's component order if available).
    component_order = reel.get("reel_component_order", [])
    clip_count = len(component_order)
    clip_score = min(1.0, clip_count / 6.0)
    breakdown["reel_clip_count"] = round(clip_score * weights["reel_clip_count"], 4)

    # Category diversity (from included_categories).
    categories = reel.get("included_categories", [])
    diversity = len(categories)
    diversity_score = min(1.0, diversity / 3.0)
    breakdown["category_diversity"] = round(diversity_score * weights["category_diversity"], 4)

    # Duration fitness (prefer reels in a "sweet spot" range, e.g., 10-60s).
    duration = float(reel.get("total_reel_duration", 0.0) or 0.0)
    if duration <= 0:
        duration_score = 0.0
    elif 10.0 <= duration <= 60.0:
        duration_score = 1.0
    elif duration < 10.0:
        duration_score = duration / 10.0
    else:
        duration_score = max(0.0, 1.0 - (duration - 60.0) / 60.0)
    breakdown["duration_fitness"] = round(duration_score * weights["duration_fitness"], 4)

    # Dribble presence (binary).
    has_dribble = "dribble" in categories or "dribble_sequence_candidate" in categories
    breakdown["dribble_presence"] = round(
        (1.0 if has_dribble else 0.0) * weights["dribble_presence"], 4
    )

    # Build-up presence (binary).
    has_build_up = "build_up" in categories or "build_up_candidate" in categories
    breakdown["build_up_presence"] = round(
        (1.0 if has_build_up else 0.0) * weights["build_up_presence"], 4
    )

    # Presentation completeness (based on presentation elements).
    opening = bool(reel.get("opening_card_applied"))
    end_card = bool(reel.get("end_card_applied"))
    overlay = bool(reel.get("overlay_text_used"))
    presentation_score = (int(opening) + int(end_card) + int(overlay)) / 3.0
    breakdown["presentation_completeness"] = round(
        presentation_score * weights["presentation_completeness"], 4
    )

    # Diversity bonus (optional).
    if prefer_diversity and diversity >= 2:
        breakdown["diversity_bonus"] = round(weights.get("category_diversity", 0.0) * 0.10, 4)
    else:
        breakdown["diversity_bonus"] = 0.0

    # Refined candidate confidence integration (when available).
    # When provided, it acts as a 0.5 weight on the base score.
    # This means confidence can significantly raise or lower the final score.
    if confidence is not None and confidence > 0:
        base_total = sum(breakdown.values())
        confidence_contribution = round(confidence * 0.5, 4)
        adjusted_total = round(min(1.0, base_total * 0.5 + confidence_contribution), 4)
        breakdown["confidence_contribution"] = confidence_contribution
        breakdown["base_score_before_confidence"] = round(base_total, 4)
        total = adjusted_total
    else:
        total = sum(breakdown.values())

    return round(min(1.0, total), 4), breakdown


def _build_reel_ranking_rationale(
    rep_key: str,
    rep_label: str,
    rank: int | None,
    score: float,
    breakdown: dict[str, float],
) -> str:
    """Build a human-readable rationale for the reel ranking."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    top_signals = sorted(
        [(k, v) for k, v in breakdown.items() if v > 0],
        key=lambda item: -item[1],
    )
    top_signal_names = [k for k, _ in top_signals[:3]]
    signals_str = ", ".join(top_signal_names) if top_signal_names else "none"

    return (
        f"Ranked reel for '{rep_label}' ({rep_key}) at {rank_str} "
        f"with final score {score:.3f}. Top signals: {signals_str}."
    )
