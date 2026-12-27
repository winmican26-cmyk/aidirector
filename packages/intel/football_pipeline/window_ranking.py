from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import cv2

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .scoreboard import build_score_change_context


RANKING_INTENTS = ("goal_action", "reaction")


@dataclass
class RankedGoalWindow:
    change_index: int
    variant_rank: int
    window_type: str
    start_time: float
    end_time: float
    rank_score: float
    rank: int
    signal_breakdown: dict[str, Any]
    rationale: str
    source_previous_score: str
    source_new_score: str
    top_reason: str
    ranking_intent: str


def _window_value(window: Any, field_name: str, default: Any = None) -> Any:
    if isinstance(window, dict):
        return window.get(field_name, default)
    return getattr(window, field_name, default)


def get_window_value(window: Any, field_name: str, default: Any = None) -> Any:
    return _window_value(window, field_name, default)


def _normalize_audio_peak(peak_zscore: float, cfg: PipelineConfig) -> float:
    threshold = max(0.001, float(cfg.audio_peak_z))
    return round(max(0.0, min(1.0, peak_zscore / threshold)), 3)


def _compute_audio_peak_score(
    audio_signals: list[Any],
    window_start: float,
    window_end: float,
    cfg: PipelineConfig,
) -> tuple[float, float]:
    peak = max(
        (
            float(getattr(signal, "zscore", 0.0))
            for signal in audio_signals
            if window_start <= float(getattr(signal, "t", -1.0)) <= window_end
        ),
        default=0.0,
    )
    return _normalize_audio_peak(peak, cfg), round(peak, 3)


def compute_audio_peak_score(
    audio_signals: list[Any],
    window_start: float,
    window_end: float,
    cfg: PipelineConfig,
) -> tuple[float, float]:
    return _compute_audio_peak_score(audio_signals, window_start, window_end, cfg)


def _compute_shot_change_density(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    cfg: PipelineConfig,
) -> dict[str, float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"score": 0.0, "density": 0.0, "active_transitions": 0, "sampled_transitions": 0}

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    timestamps = []
    current = window_start
    step = float(cfg.window_ranking_frame_sample_step)
    while current <= window_end + 1e-9:
        timestamps.append(round(current, 3))
        current += step

    frames = []
    for ts in timestamps:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(ts * fps)))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA)
        frames.append(small)
    cap.release()

    if len(frames) < 2:
        return {"score": 0.0, "density": 0.0, "active_transitions": 0, "sampled_transitions": 0}

    active = 0
    sampled = 0
    for idx in range(1, len(frames)):
        delta = cv2.absdiff(frames[idx], frames[idx - 1])
        diff_score = float(delta.mean())
        sampled += 1
        if diff_score >= cfg.window_ranking_shot_change_threshold:
            active += 1

    density = active / sampled if sampled else 0.0
    return {
        "score": round(min(1.0, density / 0.5), 3),
        "density": round(density, 3),
        "active_transitions": active,
        "sampled_transitions": sampled,
    }


def compute_shot_change_density(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    cfg: PipelineConfig,
) -> dict[str, float]:
    return _compute_shot_change_density(
        video_path,
        window_start=window_start,
        window_end=window_end,
        cfg=cfg,
    )


def compute_burst_density_score(
    *,
    shot_change_density: float,
    audio_peak_score: float,
) -> float:
    return round(min(1.0, (0.6 * float(shot_change_density)) + (0.4 * float(audio_peak_score))), 3)


def _compute_reaction_score(
    window_start: float,
    window_end: float,
    change: dict[str, Any] | Any,
    cfg: PipelineConfig,
) -> dict[str, float]:
    confirmed_at = float(change.get("confirmed_at", 0.0) if isinstance(change, dict) else getattr(change, "confirmed_at", 0.0))
    tail = max(0.0, window_end - max(window_start, confirmed_at))
    score = min(1.0, tail / max(0.001, float(cfg.goal_candidate_post_window_seconds)))
    return {"score": round(score, 3), "tail_seconds_after_confirmation": round(tail, 3)}


def _compute_tightness_score(window_start: float, window_end: float, cfg: PipelineConfig) -> dict[str, float]:
    duration = max(0.001, window_end - window_start)
    target = max(0.001, float(cfg.goal_candidate_tight_window_seconds))
    score = min(1.0, target / duration)
    return {"score": round(score, 3), "duration_seconds": round(duration, 3)}


def _compute_goal_action_tail_penalty(
    tail_seconds_after_confirmation: float,
    cfg: PipelineConfig,
) -> float:
    excess = max(0.0, tail_seconds_after_confirmation - float(cfg.goal_candidate_tight_window_seconds))
    penalty = min(1.0, excess / max(0.001, float(cfg.goal_candidate_post_window_seconds)))
    return round(penalty, 3)


def _build_intent_weights(intent: str, cfg: PipelineConfig) -> dict[str, float]:
    if intent == "goal_action":
        return {
            "audio_peak_score": cfg.goal_action_audio_weight,
            "score_context_score": cfg.goal_action_score_context_weight,
            "shot_change_score": cfg.goal_action_shot_change_weight,
            "reaction_score": cfg.goal_action_reaction_weight,
            "tight_window_score": cfg.goal_action_tight_window_weight,
            "goal_action_tail_penalty": -cfg.goal_action_post_confirmation_tail_penalty_weight,
        }
    if intent == "reaction":
        return {
            "audio_peak_score": cfg.reaction_audio_weight,
            "score_context_score": cfg.reaction_score_context_weight,
            "shot_change_score": cfg.reaction_shot_change_weight,
            "reaction_score": cfg.reaction_reaction_weight,
            "reaction_bonus_score": cfg.reaction_post_confirmation_bonus_weight,
        }
    raise ValueError(f"Unsupported ranking intent: {intent}")


def _weighted_rank_score(breakdown: dict[str, Any], weights: dict[str, float]) -> float:
    total = 0.0
    weight_sum = 0.0
    for key, weight in weights.items():
        if weight == 0:
            continue
        total += weight * float(breakdown.get(key, 0.0))
        weight_sum += abs(weight)
    if weight_sum <= 0:
        return 0.0
    return round(max(0.0, total / weight_sum), 3)


def _build_ranking_explanation(intent: str, breakdown: dict[str, Any], weights: dict[str, float]) -> str:
    labels = {
        "audio_peak_score": f"audio peak {breakdown.get('audio_peak_zscore', 0.0):.3f}",
        "score_context_score": f"score-context {breakdown.get('score_context_score', 0.0):.3f}",
        "shot_change_score": f"shot-change {breakdown.get('shot_change_density', 0.0):.3f}",
        "reaction_score": f"reaction-tail {breakdown.get('tail_seconds_after_confirmation', 0.0):.3f}s",
        "tight_window_score": f"tightness {breakdown.get('tight_window_score', 0.0):.3f}",
        "reaction_bonus_score": f"reaction bonus {breakdown.get('reaction_bonus_score', 0.0):.3f}",
        "goal_action_tail_penalty": f"tail penalty {breakdown.get('goal_action_tail_penalty', 0.0):.3f}",
    }
    positive = sorted(
        ((weight * float(breakdown.get(key, 0.0)), labels[key]) for key, weight in weights.items() if weight > 0),
        key=lambda item: item[0],
        reverse=True,
    )
    negative = sorted(
        ((abs(weight) * float(breakdown.get(key, 0.0)), labels[key]) for key, weight in weights.items() if weight < 0),
        key=lambda item: item[0],
        reverse=True,
    )
    top_positive = [label for score, label in positive if score > 0][:2]
    message = f"{intent} ranking favored " + (" and ".join(top_positive) if top_positive else "no strong positive signals")
    if negative and negative[0][0] > 0:
        message += f", while suppressing {negative[0][1]}"
    return message


def _sort_key(item: RankedGoalWindow, config: PipelineConfig, intent: str) -> tuple[Any, ...]:
    if config.window_ranking_tie_break_behavior == "earlier_start":
        return (-item.rank_score, item.start_time, item.variant_rank)
    if intent == "goal_action":
        return (
            -item.rank_score,
            -float(item.signal_breakdown.get("score_context_score", 0.0)),
            -float(item.signal_breakdown.get("tight_window_score", 0.0)),
            item.start_time,
            item.variant_rank,
        )
    return (
        -item.rank_score,
        -float(item.signal_breakdown.get("reaction_score", 0.0)),
        -float(item.signal_breakdown.get("audio_peak_score", 0.0)),
        item.start_time,
        item.variant_rank,
    )


def _build_signal_breakdown(
    *,
    window: Any,
    change: dict[str, Any],
    video_path: str,
    config: PipelineConfig,
    audio_signals: list[Any],
    shot_change_overrides: dict[tuple[int, int], dict[str, float]],
) -> dict[str, Any]:
    change_index = int(_window_value(window, "change_index", 0))
    variant_rank = int(_window_value(window, "variant_rank", 0))
    window_start = float(_window_value(window, "start_time", 0.0))
    window_end = float(_window_value(window, "end_time", 0.0))

    context = build_score_change_context(change, window_start=window_start, window_end=window_end)
    audio_score, audio_peak = _compute_audio_peak_score(audio_signals, window_start, window_end, config)
    shot_change = shot_change_overrides.get(
        (change_index, variant_rank),
        _compute_shot_change_density(video_path, window_start=window_start, window_end=window_end, cfg=config)
        if config.window_ranking_use_shot_change
        else {"score": 0.0, "density": 0.0, "active_transitions": 0, "sampled_transitions": 0},
    )
    reaction = _compute_reaction_score(window_start, window_end, change, config)
    tightness = _compute_tightness_score(window_start, window_end, config)
    goal_action_tail_penalty = _compute_goal_action_tail_penalty(reaction["tail_seconds_after_confirmation"], config)

    return {
        "audio_peak_score": audio_score,
        "audio_peak_zscore": audio_peak,
        "score_context_score": context["context_score"],
        "score_context_breakdown": context,
        "shot_change_score": float(shot_change.get("score", 0.0)),
        "shot_change_density": float(shot_change.get("density", 0.0)),
        "shot_change_active_transitions": int(shot_change.get("active_transitions", 0)),
        "shot_change_sampled_transitions": int(shot_change.get("sampled_transitions", 0)),
        "reaction_score": reaction["score"],
        "tail_seconds_after_confirmation": reaction["tail_seconds_after_confirmation"],
        "tight_window_score": tightness["score"],
        "window_duration_seconds": tightness["duration_seconds"],
        "goal_action_tail_penalty": goal_action_tail_penalty,
        "reaction_bonus_score": reaction["score"],
    }


def rank_goal_candidate_windows_for_intent(
    *,
    ranking_intent: str,
    video_path: str,
    confirmed_score_changes: list[dict[str, Any]],
    candidate_windows: list[dict[str, Any]] | list[Any],
    config: PipelineConfig,
    audio_signals: Optional[list[Any]] = None,
    shot_change_overrides: Optional[dict[tuple[int, int], dict[str, float]]] = None,
) -> dict[str, Any]:
    if ranking_intent not in RANKING_INTENTS:
        raise ValueError(f"Unsupported ranking intent: {ranking_intent}")

    shot_change_overrides = shot_change_overrides or {}
    if audio_signals is None and config.window_ranking_use_audio:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
    else:
        audio_signals = audio_signals or []

    weights = _build_intent_weights(ranking_intent, config)
    ranked_items: list[RankedGoalWindow] = []
    blocker: Optional[str] = None

    for window in candidate_windows:
        change_index = int(_window_value(window, "change_index", 0))
        change = confirmed_score_changes[change_index]
        breakdown = _build_signal_breakdown(
            window=window,
            change=change,
            video_path=video_path,
            config=config,
            audio_signals=audio_signals,
            shot_change_overrides=shot_change_overrides,
        )
        rank_score = _weighted_rank_score(breakdown, weights)
        ranked_items.append(
            RankedGoalWindow(
                change_index=change_index,
                variant_rank=int(_window_value(window, "variant_rank", 0)),
                window_type=str(_window_value(window, "window_type", "unknown")),
                start_time=round(float(_window_value(window, "start_time", 0.0)), 3),
                end_time=round(float(_window_value(window, "end_time", 0.0)), 3),
                rank_score=rank_score,
                rank=0,
                signal_breakdown=breakdown,
                rationale=str(_window_value(window, "rationale", "")),
                source_previous_score=str(_window_value(window, "source_previous_score", change.get("previous_score", "unknown"))),
                source_new_score=str(_window_value(window, "source_new_score", change.get("new_score", "unknown"))),
                top_reason=_build_ranking_explanation(ranking_intent, breakdown, weights),
                ranking_intent=ranking_intent,
            )
        )

    if ranked_items and max(item.rank_score for item in ranked_items) < config.window_ranking_min_evidence_threshold:
        blocker = f"{ranking_intent} ranking remained weak because available in-window signals did not clear the evidence threshold."

    ranked_items.sort(key=lambda item: _sort_key(item, config, ranking_intent))
    for index, item in enumerate(ranked_items, start=1):
        item.rank = index

    report_windows = [
        {
            "rank": item.rank,
            "ranking_intent": item.ranking_intent,
            "change_index": item.change_index,
            "variant_rank": item.variant_rank,
            "window_type": item.window_type,
            "start_time": item.start_time,
            "end_time": item.end_time,
            "source_previous_score": item.source_previous_score,
            "source_new_score": item.source_new_score,
            "rank_score": item.rank_score,
            "signal_breakdown": item.signal_breakdown,
            "ranking_explanation": item.top_reason,
            "rationale": item.rationale,
        }
        for item in ranked_items
    ]
    top_ranked = report_windows[0] if report_windows else None
    return {
        "ranking_intent": ranking_intent,
        "candidate_windows_evaluated": report_windows,
        "ranked_order": [
            {
                "rank": item["rank"],
                "window_type": item["window_type"],
                "variant_rank": item["variant_rank"],
                "rank_score": item["rank_score"],
            }
            for item in report_windows
        ],
        "top_ranked_window": top_ranked,
        "blocker": blocker,
    }


def rank_goal_candidate_windows(
    *,
    video_path: str,
    confirmed_score_changes: list[dict[str, Any]],
    candidate_windows: list[dict[str, Any]] | list[Any],
    config: PipelineConfig,
    audio_signals: Optional[list[Any]] = None,
    shot_change_overrides: Optional[dict[tuple[int, int], dict[str, float]]] = None,
) -> dict[str, Any]:
    goal_action = rank_goal_candidate_windows_for_intent(
        ranking_intent="goal_action",
        video_path=video_path,
        confirmed_score_changes=confirmed_score_changes,
        candidate_windows=candidate_windows,
        config=config,
        audio_signals=audio_signals,
        shot_change_overrides=shot_change_overrides,
    )
    reaction = rank_goal_candidate_windows_for_intent(
        ranking_intent="reaction",
        video_path=video_path,
        confirmed_score_changes=confirmed_score_changes,
        candidate_windows=candidate_windows,
        config=config,
        audio_signals=audio_signals,
        shot_change_overrides=shot_change_overrides,
    )

    top_goal = goal_action.get("top_ranked_window")
    top_reaction = reaction.get("top_ranked_window")
    same_winner = (
        isinstance(top_goal, dict)
        and isinstance(top_reaction, dict)
        and top_goal.get("window_type") == top_reaction.get("window_type")
        and top_goal.get("variant_rank") == top_reaction.get("variant_rank")
    )
    blocker = None
    if same_winner:
        blocker = "goal_action and reaction still collapse to the same winner under the current evidence and weights."

    return {
        "goal_action": goal_action,
        "reaction": reaction,
        "top_goal_action_candidate": top_goal,
        "top_reaction_candidate": top_reaction,
        "explanation_for_difference": (
            "goal_action favored tighter score-context coverage with less post-confirmation drift, while reaction favored longer aftermath coverage and reaction-tail support."
            if not same_winner and top_goal and top_reaction
            else "Both intents converged on the same candidate because the current evidence did not separate action and reaction strongly enough."
        ),
        "blocker": blocker,
    }


def build_goal_window_ranking_report(
    *,
    video_path: str,
    confirmed_score_changes: list[dict[str, Any]],
    goal_candidate_report: dict[str, Any],
    ranking_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    return {
        "file_used": video_path,
        "confirmed_score_change_used": confirmed_score_changes,
        "candidate_windows_evaluated": goal_candidate_report.get("candidate_windows_generated", []),
        "goal_action": {
            "ranking_intent": "goal_action",
            "candidate_windows_evaluated": ranking_result.get("goal_action", {}).get("candidate_windows_evaluated", []),
            "ranked_order": ranking_result.get("goal_action", {}).get("ranked_order", []),
        },
        "reaction": {
            "ranking_intent": "reaction",
            "candidate_windows_evaluated": ranking_result.get("reaction", {}).get("candidate_windows_evaluated", []),
            "ranked_order": ranking_result.get("reaction", {}).get("ranked_order", []),
        },
        "top_goal_action_candidate": ranking_result.get("top_goal_action_candidate"),
        "top_reaction_candidate": ranking_result.get("top_reaction_candidate"),
        "explanation_for_difference": ranking_result.get("explanation_for_difference"),
        "config_used": {
            "goal_action_audio_weight": config.goal_action_audio_weight,
            "goal_action_score_context_weight": config.goal_action_score_context_weight,
            "goal_action_shot_change_weight": config.goal_action_shot_change_weight,
            "goal_action_reaction_weight": config.goal_action_reaction_weight,
            "goal_action_tight_window_weight": config.goal_action_tight_window_weight,
            "goal_action_post_confirmation_tail_penalty_weight": config.goal_action_post_confirmation_tail_penalty_weight,
            "reaction_audio_weight": config.reaction_audio_weight,
            "reaction_score_context_weight": config.reaction_score_context_weight,
            "reaction_shot_change_weight": config.reaction_shot_change_weight,
            "reaction_reaction_weight": config.reaction_reaction_weight,
            "reaction_post_confirmation_bonus_weight": config.reaction_post_confirmation_bonus_weight,
            "window_ranking_min_evidence_threshold": config.window_ranking_min_evidence_threshold,
            "window_ranking_tie_break_behavior": config.window_ranking_tie_break_behavior,
        },
        "goal_candidate_report_summary": goal_candidate_report.get("summary", {}),
        "blocker": ranking_result.get("blocker"),
    }
