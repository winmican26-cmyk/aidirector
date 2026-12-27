from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def _clip_score(payload: dict[str, Any] | None, key: str = "final_score") -> float:
    if not isinstance(payload, dict):
        return 0.0
    value = payload.get(key)
    return 0.0 if value is None else float(value)


def score_event_confidence(
    *,
    confirmed_score_change: dict[str, Any],
    clip_products: dict[str, Any],
    reaction_refinement: dict[str, Any],
    replay_clustering: dict[str, Any],
    blockers: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    score_change_component = float(confirmed_score_change.get("confidence_score", 0.0) or 0.0)
    action_component = _clip_score((clip_products or {}).get("localized_action_clip"))
    celebration_component = _clip_score((reaction_refinement or {}).get("celebration_clip_selected"))
    replay_component = _clip_score((replay_clustering or {}).get("replay_like_candidate"), key="replay_like_score")

    blocker_count = sum(1 for value in (blockers or {}).values() if value)
    blocker_penalty = min(1.0, blocker_count * float(config.confidence_blocker_penalty_per_issue))
    reaction_collapse_penalty = 0.0
    reaction_blocker = str((reaction_refinement or {}).get("blocker") or "")
    if "collapsed to the same reaction sub-window" in reaction_blocker.lower():
        reaction_collapse_penalty = float(config.confidence_reaction_collapse_penalty)

    total = (
        config.confidence_score_change_weight * score_change_component
        + config.confidence_action_weight * action_component
        + config.confidence_reaction_weight * celebration_component
        + config.confidence_replay_weight * replay_component
    )
    denom = (
        config.confidence_score_change_weight
        + config.confidence_action_weight
        + config.confidence_reaction_weight
        + config.confidence_replay_weight
    )
    raw_score = 0.0 if denom <= 0 else max(0.0, min(1.0, (total / denom) - blocker_penalty - reaction_collapse_penalty))

    if raw_score >= float(config.high_confidence_threshold):
        tier = config.confidence_tier_high_label
    elif raw_score >= float(config.medium_confidence_threshold):
        tier = config.confidence_tier_medium_label
    elif raw_score >= float(config.review_confidence_threshold):
        tier = config.confidence_tier_review_label
    else:
        tier = config.confidence_tier_reject_label

    rationale_parts = [
        f"score_change={score_change_component:.3f}",
        f"action={action_component:.3f}",
        f"reaction={celebration_component:.3f}",
        f"replay={replay_component:.3f}",
    ]
    if blocker_count:
        rationale_parts.append(f"blockers={blocker_count}")
    if reaction_collapse_penalty > 0:
        rationale_parts.append("reaction_refinement_collapsed")

    return {
        "raw_confidence_score": round(raw_score, 4),
        "confidence_tier": tier,
        "confidence_rationale": ", ".join(rationale_parts),
        "component_breakdown": {
            "score_change_confirmation_strength": round(score_change_component, 4),
            "action_localization_quality": round(action_component, 4),
            "reaction_refinement_quality": round(celebration_component, 4),
            "replay_like_support": round(replay_component, 4),
            "blocker_count": blocker_count,
            "blocker_penalty": round(blocker_penalty, 4),
            "reaction_collapse_penalty": round(reaction_collapse_penalty, 4),
        },
    }


def resolve_render_policy(
    *,
    confidence_tier: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    if confidence_tier == config.confidence_tier_high_label:
        should_render = bool(config.render_high_confidence_events)
        policy = "high_confidence_auto_render" if should_render else "high_confidence_skip_override"
    elif confidence_tier == config.confidence_tier_medium_label:
        should_render = bool(config.render_medium_confidence_events)
        policy = "medium_confidence_render" if should_render else "medium_confidence_skip"
    elif confidence_tier == config.confidence_tier_review_label:
        should_render = bool(config.render_review_tier_events)
        policy = "review_only_render" if should_render else "review_only_skip"
    else:
        should_render = bool(config.force_render_reject_tier_events or config.render_reject_tier_events)
        policy = "reject_forced_render" if should_render else "reject_default_skip"

    return {
        "render_policy_applied": policy,
        "final_render_status": config.render_status_rendered_label if should_render else config.render_status_skipped_label,
        "skip_reason": None if should_render else f"Skipped by tier policy: {confidence_tier}",
    }


def score_weighted_signal_confidence(
    *,
    components: dict[str, float],
    weights: dict[str, float],
    config: PipelineConfig,
    rationale_order: list[str] | None = None,
    rationale_labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    total = 0.0
    denom = 0.0
    for key, weight in weights.items():
        total += float(weight) * float(components.get(key, 0.0))
        denom += abs(float(weight))
    raw_score = 0.0 if denom <= 0 else max(0.0, min(1.0, total / denom))

    if raw_score >= float(config.high_confidence_threshold):
        tier = config.confidence_tier_high_label
    elif raw_score >= float(config.medium_confidence_threshold):
        tier = config.confidence_tier_medium_label
    elif raw_score >= float(config.review_confidence_threshold):
        tier = config.confidence_tier_review_label
    else:
        tier = config.confidence_tier_reject_label

    rationale_parts = []
    labels = rationale_labels or {}
    for key in (rationale_order or list(components.keys())):
        if key not in components:
            continue
        rationale_parts.append(f"{labels.get(key, key)}={float(components[key]):.3f}")

    return {
        "raw_confidence_score": round(raw_score, 4),
        "confidence_tier": tier,
        "confidence_rationale": ", ".join(rationale_parts),
        "component_breakdown": {key: round(float(value), 4) for key, value in components.items()},
    }
