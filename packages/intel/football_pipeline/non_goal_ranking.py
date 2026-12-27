from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def _ranking_components(candidate: dict[str, Any]) -> dict[str, float]:
    evidence = candidate.get("evidence_breakdown") or {}
    return {
        "audio": float(evidence.get("audio_peak_score", 0.0) or 0.0),
        "motion": float(evidence.get("motion_spike_score", 0.0) or 0.0),
        "shot_change": float(evidence.get("shot_change_score", 0.0) or 0.0),
        "replay_like_support": float(evidence.get("replay_like_support_score", 0.0) or 0.0),
        "confidence": float(candidate.get("raw_confidence_score", candidate.get("raw_score", 0.0)) or 0.0),
    }


def _class_specific_bonus(candidate: dict[str, Any], config: PipelineConfig) -> float:
    event_type = str(candidate.get("event_type") or "")
    margin = float(candidate.get("label_margin", 0.0) or 0.0)
    if event_type == "save_candidate":
        return float(config.non_goal_save_ranking_bonus) + (margin * 0.05)
    if event_type == "near_miss_candidate":
        return float(config.non_goal_near_miss_ranking_bonus) + (margin * 0.05)
    if event_type == "blocked_shot_candidate":
        return float(config.non_goal_blocked_shot_ranking_bonus) + (margin * 0.05)
    return 0.0


def non_goal_render_threshold(*, event_type: str, config: PipelineConfig) -> float:
    if not config.non_goal_use_type_specific_thresholds:
        return float(config.non_goal_min_render_threshold)
    if event_type == "save_candidate":
        return float(config.save_candidate_min_render_threshold)
    if event_type == "near_miss_candidate":
        return float(config.near_miss_candidate_min_render_threshold)
    if event_type == "blocked_shot_candidate":
        return float(config.blocked_shot_candidate_min_render_threshold)
    return float(config.non_goal_min_render_threshold)


def rank_non_goal_candidates(
    *,
    candidates: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    ranked_candidates: list[dict[str, Any]] = []

    weights = {
        "audio": float(config.non_goal_ranking_audio_weight),
        "motion": float(config.non_goal_ranking_motion_weight),
        "shot_change": float(config.non_goal_ranking_shot_change_weight),
        "replay_like_support": float(config.non_goal_ranking_replay_like_support_weight),
        "confidence": float(config.non_goal_ranking_confidence_weight),
    }
    weight_total = sum(abs(value) for value in weights.values()) or 1.0

    for candidate in candidates:
        components = _ranking_components(candidate)
        ambiguity_penalty = float(config.non_goal_ambiguity_render_penalty) if candidate.get("label_ambiguous") else 0.0
        ranking_score = (
            (sum(weights[key] * components[key] for key in weights) / weight_total)
            + _class_specific_bonus(candidate, config)
            - ambiguity_penalty
        )
        threshold = non_goal_render_threshold(
            event_type=str(candidate.get("event_type") or ""),
            config=config,
        )
        enriched = {
            **candidate,
            "ranking_score": round(max(0.0, min(1.0, ranking_score)), 4),
            "ranking_components": {key: round(value, 4) for key, value in components.items()},
            "render_threshold_applied": round(threshold, 4),
            "ambiguity_penalty_applied": round(ambiguity_penalty, 4),
            "ranking_rationale": (
                f"audio={components['audio']:.3f}, motion={components['motion']:.3f}, "
                f"shot_change={components['shot_change']:.3f}, replay_like_support={components['replay_like_support']:.3f}, "
                f"confidence={components['confidence']:.3f}, label_margin={float(candidate.get('label_margin', 0.0)):.3f}, "
                f"label_ambiguous={bool(candidate.get('label_ambiguous'))}, ambiguity_penalty={ambiguity_penalty:.3f}"
            ),
        }
        ranked_candidates.append(enriched)

    ranked_candidates.sort(
        key=lambda item: (
            -float(item.get("ranking_score", 0.0)),
            0 if item.get("event_type") == "save_candidate" else 1,
            -float(item.get("raw_confidence_score", item.get("raw_score", 0.0)) or 0.0),
            float(item.get("start_time", 0.0) or 0.0),
        )
    )

    rendered = 0
    for order, candidate in enumerate(ranked_candidates, start=1):
        is_ambiguous = bool(candidate.get("label_ambiguous"))
        ranking_score = float(candidate.get("ranking_score", 0.0))
        threshold = float(candidate.get("render_threshold_applied", 0.0))
        candidate["ranking_order"] = order
        candidate["render_selected"] = False
        candidate["render_suppressed_reason"] = None
        candidate["review_selected"] = False
        candidate["review_reason"] = None
        candidate["ambiguity_policy_applied"] = (
            "clear_case_default_render_policy" if not is_ambiguous else "ambiguity_penalty_applied"
        )
        candidate["final_status"] = "suppressed"
        candidate["final_status_reason"] = None

        if is_ambiguous:
            if ranking_score < threshold:
                if (
                    bool(config.non_goal_ambiguous_events_default_to_review)
                    and ranking_score >= float(config.non_goal_ambiguity_review_threshold)
                ):
                    candidate["review_selected"] = True
                    candidate["review_reason"] = "ambiguous_non_goal_review_threshold_met"
                    candidate["ambiguity_policy_applied"] = "ambiguity_review_first_route"
                    candidate["final_status"] = "review"
                    candidate["final_status_reason"] = candidate["review_reason"]
                else:
                    candidate["render_suppressed_reason"] = "ambiguous_below_non_goal_render_threshold"
                    candidate["ambiguity_policy_applied"] = "ambiguity_suppressed_after_penalty"
                    candidate["final_status"] = "suppressed"
                    candidate["final_status_reason"] = candidate["render_suppressed_reason"]
                continue
            if not bool(config.non_goal_render_ambiguous_events):
                if bool(config.non_goal_ambiguous_events_default_to_review):
                    candidate["review_selected"] = True
                    candidate["review_reason"] = "ambiguous_non_goal_default_review_route"
                    candidate["ambiguity_policy_applied"] = "ambiguity_review_first_route"
                    candidate["final_status"] = "review"
                    candidate["final_status_reason"] = candidate["review_reason"]
                else:
                    candidate["render_suppressed_reason"] = "ambiguous_non_goal_render_disabled"
                    candidate["ambiguity_policy_applied"] = "ambiguity_render_blocked"
                    candidate["final_status"] = "suppressed"
                    candidate["final_status_reason"] = candidate["render_suppressed_reason"]
                continue

        if ranking_score < threshold:
            candidate["render_suppressed_reason"] = "below_non_goal_render_threshold"
            candidate["final_status"] = "suppressed"
            candidate["final_status_reason"] = candidate["render_suppressed_reason"]
            continue
        if rendered >= int(config.max_non_goal_outputs):
            candidate["render_suppressed_reason"] = "max_non_goal_outputs_reached"
            candidate["final_status"] = "suppressed"
            candidate["final_status_reason"] = candidate["render_suppressed_reason"]
            continue
        candidate["render_selected"] = True
        candidate["final_status"] = "rendered"
        candidate["final_status_reason"] = (
            "ambiguous_non_goal_render_allowed"
            if is_ambiguous
            else "passed_non_goal_render_policy"
        )
        if is_ambiguous:
            candidate["ambiguity_policy_applied"] = "ambiguity_render_allowed"
        rendered += 1

    return {
        "ranked_candidates": ranked_candidates,
        "ranking_config_used": {
            "max_non_goal_outputs": config.max_non_goal_outputs,
            "non_goal_min_render_threshold": config.non_goal_min_render_threshold,
            "non_goal_use_type_specific_thresholds": config.non_goal_use_type_specific_thresholds,
            "save_candidate_min_render_threshold": config.save_candidate_min_render_threshold,
            "near_miss_candidate_min_render_threshold": config.near_miss_candidate_min_render_threshold,
            "blocked_shot_candidate_min_render_threshold": config.blocked_shot_candidate_min_render_threshold,
            "non_goal_ranking_audio_weight": config.non_goal_ranking_audio_weight,
            "non_goal_ranking_motion_weight": config.non_goal_ranking_motion_weight,
            "non_goal_ranking_shot_change_weight": config.non_goal_ranking_shot_change_weight,
            "non_goal_ranking_replay_like_support_weight": config.non_goal_ranking_replay_like_support_weight,
            "non_goal_ranking_confidence_weight": config.non_goal_ranking_confidence_weight,
            "non_goal_save_ranking_bonus": config.non_goal_save_ranking_bonus,
            "non_goal_near_miss_ranking_bonus": config.non_goal_near_miss_ranking_bonus,
            "non_goal_blocked_shot_ranking_bonus": config.non_goal_blocked_shot_ranking_bonus,
            "non_goal_ambiguity_render_penalty": config.non_goal_ambiguity_render_penalty,
            "non_goal_ambiguity_review_threshold": config.non_goal_ambiguity_review_threshold,
            "non_goal_render_ambiguous_events": config.non_goal_render_ambiguous_events,
            "non_goal_ambiguous_events_default_to_review": config.non_goal_ambiguous_events_default_to_review,
        },
    }
