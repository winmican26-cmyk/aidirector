from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def rank_cross_asset_candidates(
    cross_asset_profiles: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Rank consolidated cross-asset candidate entities deterministically.

    Takes cross-asset candidate profiles and produces a ranked shortlist
    using signals such as:
    * total clip count
    * number of assets covered
    * event-type diversity
    * merge confidence
    * dribble/build-up presence
    * confidence context

    Candidates below the minimum score threshold are explicitly excluded
    with stated reasons.

    This does NOT claim named-player ranking. It only ranks weak-identity
    entities by evidence strength.
    """
    if not config.cross_asset_candidate_ranking_enabled:
        return {
            "ranked_candidates": [],
            "excluded_candidates": [],
            "blockers": [{"reason": "cross_asset_candidate_ranking_disabled"}],
        }

    if not cross_asset_profiles:
        return {
            "ranked_candidates": [],
            "excluded_candidates": [],
            "blockers": [{"reason": "no_cross_asset_profiles_available"}],
        }

    weights = _resolve_weights(config)
    min_score = float(config.minimum_cross_asset_candidate_score or 0.0)
    max_candidates = int(config.max_ranked_cross_asset_candidates or 0)
    prefer_event_diversity = bool(config.prefer_event_diversity_in_candidate_ranking)

    scored: list[dict[str, Any]] = []

    for profile in cross_asset_profiles:
        score, breakdown = _compute_candidate_score(
            profile, weights=weights, prefer_event_diversity=prefer_event_diversity,
        )

        ranked_entry: dict[str, Any] = {
            "representative_candidate_key": profile.get("representative_candidate_key"),
            "representative_candidate_label": profile.get("representative_candidate_label"),
            "source_assets": profile.get("source_assets", []),
            "total_clip_count": profile.get("total_clip_count", 0),
            "final_candidate_score": score,
            "score_breakdown": breakdown,
            "rationale": _build_ranking_rationale(profile, score, breakdown),
        }

        if score < min_score:
            ranked_entry["exclusion_reason"] = (
                f"Score {score:.3f} is below minimum threshold {min_score:.3f}."
            )
        else:
            ranked_entry["exclusion_reason"] = None

        scored.append(ranked_entry)

    # Separate ranked vs excluded.
    ranked = [e for e in scored if e["exclusion_reason"] is None]
    excluded = [e for e in scored if e["exclusion_reason"] is not None]

    # Sort ranked by final score (desc), then by key (asc) for determinism.
    ranked.sort(
        key=lambda item: (
            -float(item.get("final_candidate_score", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )

    # Assign ranks.
    for idx, entry in enumerate(ranked, start=1):
        entry["rank"] = idx

    # Trim to max.
    if max_candidates > 0 and len(ranked) > max_candidates:
        trimmed = ranked[max_candidates:]
        for entry in trimmed:
            entry["exclusion_reason"] = (
                f"Ranked {entry['rank']} but limited to top {max_candidates}."
            )
            excluded.append(entry)
        ranked = ranked[:max_candidates]

    # Sort excluded by score (desc) then key (asc).
    excluded.sort(
        key=lambda item: (
            -float(item.get("final_candidate_score", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )

    return {
        "ranked_candidates": ranked,
        "excluded_candidates": excluded,
        "blockers": [],
    }


def _resolve_weights(config: PipelineConfig) -> dict[str, float]:
    """Resolve ranking weights from config."""
    default_weights = {
        "clip_count": 0.20,
        "asset_count": 0.15,
        "event_type_diversity": 0.15,
        "merge_confidence": 0.25,
        "dribble_presence": 0.10,
        "build_up_presence": 0.10,
        "avg_confidence_context": 0.05,
    }

    configured = config.cross_asset_candidate_ranking_weights or {}
    if configured:
        # Use configured weights, fill missing from defaults.
        weights = dict(default_weights)
        weights.update(configured)
        return weights
    return default_weights


def _compute_candidate_score(
    profile: dict[str, Any],
    *,
    weights: dict[str, float],
    prefer_event_diversity: bool,
) -> tuple[float, dict[str, float]]:
    """Compute a ranking score for a cross-asset candidate profile.

    Returns (total_score, breakdown_dict).
    Score is a weighted sum of normalized signals (0.0-1.0 scale).
    """
    breakdown: dict[str, float] = {}

    # Clip count signal (normalized: 10+ clips = 1.0).
    clip_count = int(profile.get("total_clip_count", 0) or 0)
    clip_score = min(1.0, clip_count / 10.0)
    breakdown["clip_count"] = round(clip_score * weights["clip_count"], 4)

    # Asset count signal (normalized: 3+ assets = 1.0).
    asset_count = len(profile.get("source_assets", []))
    asset_score = min(1.0, asset_count / 3.0)
    breakdown["asset_count"] = round(asset_score * weights["asset_count"], 4)

    # Event-type diversity signal (normalized: 3+ event types = 1.0).
    event_types = profile.get("event_type_mix", [])
    diversity = len(event_types)
    diversity_score = min(1.0, diversity / 3.0)
    breakdown["event_type_diversity"] = round(diversity_score * weights["event_type_diversity"], 4)

    # Merge confidence signal (already 0.0-1.0).
    merge_confidence = float(profile.get("merge_confidence", 0.0) or 0.0)
    breakdown["merge_confidence"] = round(merge_confidence * weights["merge_confidence"], 4)

    # Dribble presence signal (binary: has dribble_sequence_candidate = 1.0).
    has_dribble = "dribble_sequence_candidate" in event_types
    breakdown["dribble_presence"] = round(
        (1.0 if has_dribble else 0.0) * weights["dribble_presence"], 4
    )

    # Build-up presence signal (binary: has build_up_candidate = 1.0).
    has_build_up = "build_up_candidate" in event_types
    breakdown["build_up_presence"] = round(
        (1.0 if has_build_up else 0.0) * weights["build_up_presence"], 4
    )

    # Average confidence context signal.
    strongest = profile.get("strongest_examples", {})
    all_confidences: list[float] = []
    for event_type, examples in strongest.items():
        for ex in examples:
            ctx = ex.get("clip_confidence_context", {}) or {}
            side = float(ctx.get("side_confidence", 0.0) or 0.0)
            jersey = float(ctx.get("jersey_cue_confidence", 0.0) or 0.0)
            if side > 0:
                all_confidences.append(side)
            if jersey > 0:
                all_confidences.append(jersey)
    avg_confidence = sum(all_confidences) / len(all_confidences) if all_confidences else 0.0
    breakdown["avg_confidence_context"] = round(avg_confidence * weights["avg_confidence_context"], 4)

    # Event diversity bonus (optional).
    if prefer_event_diversity and diversity >= 2:
        breakdown["event_diversity_bonus"] = round(weights.get("event_type_diversity", 0.0) * 0.10, 4)
    else:
        breakdown["event_diversity_bonus"] = 0.0

    total = sum(breakdown.values())
    return round(min(1.0, total), 4), breakdown


def _build_ranking_rationale(
    profile: dict[str, Any],
    score: float,
    breakdown: dict[str, float],
) -> str:
    """Build a human-readable rationale for the ranking."""
    key = profile.get("representative_candidate_key", "unknown")
    label = profile.get("representative_candidate_label", key)
    assets = len(profile.get("source_assets", []))
    clips = profile.get("total_clip_count", 0)

    top_signals = sorted(
        [(k, v) for k, v in breakdown.items() if v > 0],
        key=lambda item: -item[1],
    )
    top_signal_names = [k for k, _ in top_signals[:3]]

    return (
        f"Ranked '{label}' ({key}) with score {score:.3f} "
        f"({clips} clips across {assets} asset(s)). "
        f"Top scoring signals: {', '.join(top_signal_names)}."
    )
