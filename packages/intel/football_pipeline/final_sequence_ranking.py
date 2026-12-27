from __future__ import annotations

from typing import Any

from .config import PipelineConfig


DEFAULT_FINAL_SEQUENCE_RANKING_WEIGHTS = {
    "payoff_strength": 0.30,
    "sequence_coherence": 0.20,
    "duration_fitness": 0.18,
    "replay_value": 0.08,
    "trust_signal": 0.16,
    "ambiguity_penalty": 0.08,
}


def _weights(config: PipelineConfig) -> dict[str, float]:
    return dict(config.final_sequence_ranking_weights or DEFAULT_FINAL_SEQUENCE_RANKING_WEIGHTS)


def _payoff_strength(item: dict[str, Any]) -> float:
    downstream = item.get("downstream_event_used") or {}
    event_type = str(downstream.get("downstream_event_type") or "")
    payoff = item.get("payoff_component_used") or {}
    product_type = str(payoff.get("product_type") or "")
    if event_type == "goal_event" or product_type == "localized_action_clip":
        return 1.0
    if "near_miss_candidate" in product_type or event_type == "near_miss_candidate":
        return 0.78
    if "save_candidate" in product_type or event_type == "save_candidate":
        return 0.74
    if "blocked_shot_candidate" in product_type or event_type == "blocked_shot_candidate":
        return 0.70
    return 0.62


def _sequence_coherence(item: dict[str, Any]) -> float:
    setup = 1.0 if item.get("setup_component_used") else 0.0
    payoff = 1.0 if item.get("payoff_component_used") else 0.0
    reactions = item.get("reaction_components_used") or []
    reaction_component = 1.0 if reactions else 0.0
    suppressed = item.get("suppressed_components") or []
    blocker_penalty = 0.2 if item.get("blocker") else 0.0
    suppression_penalty = min(0.15, 0.05 * len(suppressed))
    return max(0.0, min(1.0, (0.25 * setup) + (0.5 * payoff) + (0.25 * reaction_component) - blocker_penalty - suppression_penalty))


def _duration_fitness(item: dict[str, Any], config: PipelineConfig) -> float:
    target = max(0.5, float(config.target_merged_sequence_duration))
    duration = float(item.get("merged_duration_seconds") or 0.0)
    if duration <= 0:
        return 0.0
    distance = abs(duration - target)
    return max(0.0, min(1.0, 1.0 - (distance / target)))


def _replay_value(item: dict[str, Any]) -> float:
    if item.get("replay_like_included"):
        return 1.0
    reason = str(item.get("replay_like_reason") or "")
    if reason in {"reaction_budget_exhausted", "replay_like_below_inclusion_threshold"}:
        return 0.45
    if reason == "replay_like_disabled_by_config":
        return 0.35
    return 0.25


def _trust_signal(item: dict[str, Any], config: PipelineConfig) -> float:
    if not config.trust_tier_affects_final_sequence_ranking:
        return 0.5
    trust_classes = set(item.get("trust_class_summary") or [])
    score = 0.5
    if "trusted_baseline" in trust_classes:
        score += 0.35
    if "review_promoted" in trust_classes:
        score += 0.18
        if config.review_promoted_sequences_rank_below_trusted_baseline and "trusted_baseline" not in trust_classes:
            score -= 0.12
    if "non_goal_candidate" in trust_classes:
        score -= 0.05
    if "build_up_candidate" in trust_classes:
        score += 0.03
    review_decision = str(item.get("review_decision_summary") or "")
    if review_decision and review_decision not in {"approved_for_render", "approved"}:
        score -= 0.05
    return max(0.0, min(1.0, score))


def _ambiguity_penalty(item: dict[str, Any]) -> float:
    trust_classes = set(item.get("trust_class_summary") or [])
    review_decision = str(item.get("review_decision_summary") or "")
    blocker = str(item.get("blocker") or "")
    penalty = 0.0
    if "non_goal_candidate" in trust_classes:
        penalty += 0.08
    if review_decision and "review" in review_decision and review_decision not in {"approved_for_render"}:
        penalty += 0.05
    if blocker:
        penalty += 0.15
    return min(1.0, penalty)


def score_final_sequence(
    item: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    weights = _weights(config)
    payoff_strength = _payoff_strength(item)
    sequence_coherence = _sequence_coherence(item)
    duration_fitness = _duration_fitness(item, config)
    replay_value = _replay_value(item)
    trust_signal = _trust_signal(item, config)
    ambiguity_penalty = _ambiguity_penalty(item)

    score = (
        weights["payoff_strength"] * payoff_strength
        + weights["sequence_coherence"] * sequence_coherence
        + weights["duration_fitness"] * duration_fitness
        + weights["replay_value"] * replay_value
        + weights["trust_signal"] * trust_signal
        - weights["ambiguity_penalty"] * ambiguity_penalty
    )
    return {
        "final_sequence_score": round(max(0.0, score), 4),
        "score_breakdown": {
            "payoff_strength": round(payoff_strength, 4),
            "sequence_coherence": round(sequence_coherence, 4),
            "duration_fitness": round(duration_fitness, 4),
            "replay_value": round(replay_value, 4),
            "trust_signal": round(trust_signal, 4),
            "ambiguity_penalty": round(ambiguity_penalty, 4),
            "weights_used": weights,
        },
    }


def rank_final_sequences(
    merged_sequences: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    ranked_items: list[dict[str, Any]] = []
    for item in merged_sequences:
        scored = {**item, **score_final_sequence(item, config=config)}
        ranked_items.append(scored)

    eligible = [
        item for item in ranked_items
        if item.get("merged_output_path") and float(item.get("final_sequence_score", 0.0) or 0.0) >= float(config.minimum_final_sequence_score)
    ]
    eligible.sort(
        key=lambda item: (
            -float(item.get("final_sequence_score", 0.0) or 0.0),
            str(item.get("asset") or ""),
            int(item.get("sequence_index", 0) or 0),
        )
    )

    output: list[dict[str, Any]] = []
    for rank_index, item in enumerate(eligible[: config.max_final_sequence_outputs], start=1):
        output.append({**item, "ranking_order": rank_index})
    return output

