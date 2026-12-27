from __future__ import annotations

from typing import Any

from .config import PipelineConfig


DEFAULT_DRIBBLE_SEQUENCE_RANKING_WEIGHTS = {
    "peak_strength": 0.22,
    "coherence_score": 0.20,
    "duration_fitness": 0.14,
    "context_fill": 0.12,
    "motion_continuity": 0.14,
    "low_cut_density_consistency": 0.10,
    "caption_readiness": 0.08,
}


def _weights(config: PipelineConfig) -> dict[str, float]:
    return dict(config.dribble_sequence_ranking_weights or DEFAULT_DRIBBLE_SEQUENCE_RANKING_WEIGHTS)


def _component(sequence: dict[str, Any], key: str) -> float:
    return float((sequence.get("score_breakdown") or {}).get(key, 0.0) or 0.0)


def _source_component(sequence: dict[str, Any], key: str) -> float:
    source = ((sequence.get("source_dribble_candidate") or {}).get("rendered_output_metadata") or {})
    return float((source.get("score_breakdown") or {}).get(key, 0.0) or 0.0)


def _caption_readiness(sequence: dict[str, Any]) -> float:
    rendered = sequence.get("rendered_output_metadata") or {}
    lines = list(rendered.get("selected_caption_copy") or [])
    if not lines:
        return 0.35
    banned = {"SOURCE", "MATCH", "ASSET", "VIDEO", "CLIP"}
    if any(str(line).strip().upper() in banned for line in lines):
        return 0.25
    return 1.0


def score_dribble_sequence(
    sequence: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    weights = _weights(config)
    peak_strength = max(_component(sequence, "peak_strength"), _source_component(sequence, "sustained_motion_score"))
    coherence_score = float(sequence.get("coherence_score", 0.0) or 0.0)
    duration_fitness = _component(sequence, "duration_fitness")
    context_fill = _component(sequence, "context_fill")
    motion_continuity = _source_component(sequence, "directional_continuity_score")
    low_cut_density_consistency = _source_component(sequence, "low_cut_density_score")
    caption_readiness = _caption_readiness(sequence)

    score = (
        weights["peak_strength"] * peak_strength
        + weights["coherence_score"] * coherence_score
        + weights["duration_fitness"] * duration_fitness
        + weights["context_fill"] * context_fill
        + weights["motion_continuity"] * motion_continuity
        + weights["low_cut_density_consistency"] * low_cut_density_consistency
        + weights["caption_readiness"] * caption_readiness
    )
    return {
        "dribble_sequence_score": round(max(0.0, score), 4),
        "score_breakdown": {
            "peak_strength": round(peak_strength, 4),
            "coherence_score": round(coherence_score, 4),
            "duration_fitness": round(duration_fitness, 4),
            "context_fill": round(context_fill, 4),
            "motion_continuity": round(motion_continuity, 4),
            "low_cut_density_consistency": round(low_cut_density_consistency, 4),
            "caption_readiness": round(caption_readiness, 4),
            "weights_used": weights,
        },
    }


def rank_dribble_sequences(
    sequences: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    ranked_items: list[dict[str, Any]] = []
    for sequence in sequences:
        scored = {**sequence, **score_dribble_sequence(sequence, config=config)}
        export_eligible = (
            bool(config.dribble_sequence_export_eligible)
            and bool(scored.get("rendered_output_metadata"))
            and not scored.get("blocker")
            and float(scored.get("dribble_sequence_score", 0.0) or 0.0) >= float(config.minimum_dribble_sequence_score)
        )
        exclusion_reason = None
        if not config.dribble_sequence_export_eligible:
            exclusion_reason = "dribble_sequence_export_disabled_by_config"
        elif not scored.get("rendered_output_metadata"):
            exclusion_reason = "dribble_sequence_not_rendered"
        elif scored.get("blocker"):
            exclusion_reason = str(scored.get("blocker"))
        elif float(scored.get("dribble_sequence_score", 0.0) or 0.0) < float(config.minimum_dribble_sequence_score):
            exclusion_reason = "dribble_sequence_score_below_threshold"
        ranked_items.append(
            {
                **scored,
                "export_eligible": export_eligible,
                "exclusion_reason": exclusion_reason,
            }
        )

    ranked_items.sort(
        key=lambda item: (
            -float(item.get("dribble_sequence_score", 0.0) or 0.0),
            str(item.get("asset") or ""),
            int(item.get("event_index", 0) or 0),
        )
    )
    return ranked_items
