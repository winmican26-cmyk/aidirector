from __future__ import annotations

from typing import Any, Optional

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .scoreboard import build_score_change_context
from .window_ranking import compute_audio_peak_score, compute_shot_change_density, get_window_value


def _tightening_window_sizes(config: PipelineConfig, broad_duration: float) -> list[float]:
    configured = config.action_tightening_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [8.0, 10.0, 12.0, 14.0, 16.0]
    limit = min(broad_duration, float(config.action_tightening_max_final_clip_length))
    return [round(size, 3) for size in sizes if 0 < size <= limit + 1e-9]


def generate_action_sub_windows(
    broad_goal_action_candidate: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    broad_start = float(get_window_value(broad_goal_action_candidate, "start_time", 0.0))
    broad_end = float(get_window_value(broad_goal_action_candidate, "end_time", broad_start))
    broad_duration = max(0.0, broad_end - broad_start)
    step = float(config.action_tightening_step_seconds)

    sub_windows: list[dict[str, Any]] = []
    sub_index = 0
    for window_size in _tightening_window_sizes(config, broad_duration):
        current = broad_start
        last_start = max(broad_start, broad_end - window_size)
        while current <= last_start + 1e-9:
            start_time = round(current, 3)
            end_time = round(min(broad_end, current + window_size), 3)
            sub_windows.append(
                {
                    "sub_window_index": sub_index,
                    "start_time": start_time,
                    "end_time": end_time,
                    "window_duration_seconds": round(end_time - start_time, 3),
                }
            )
            sub_index += 1
            current += step

    deduped = []
    seen = set()
    for item in sub_windows:
        key = (item["start_time"], item["end_time"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _distance_to_change_score(window_start: float, window_end: float, change: dict[str, Any], config: PipelineConfig) -> dict[str, float]:
    detected_at = float(change.get("detected_at", 0.0) or 0.0)
    confirmed_at = float(change.get("confirmed_at", detected_at) or detected_at)
    center = (window_start + window_end) / 2.0
    target = (detected_at + confirmed_at) / 2.0
    distance = abs(center - target)
    score = max(0.0, 1.0 - (distance / float(config.action_tightening_distance_scale_seconds)))
    return {
        "distance_to_change_seconds": round(distance, 3),
        "distance_to_change_score": round(score, 3),
    }


def _weighted_tightening_score(breakdown: dict[str, Any], config: PipelineConfig) -> float:
    total = (
        config.action_tightening_audio_weight * float(breakdown.get("audio_peak_score", 0.0))
        + config.action_tightening_score_context_weight * float(breakdown.get("score_context_score", 0.0))
        + config.action_tightening_shot_change_weight * float(breakdown.get("shot_change_score", 0.0))
        + config.action_tightening_distance_to_change_weight * float(breakdown.get("distance_to_change_score", 0.0))
    )
    weight_sum = (
        config.action_tightening_audio_weight
        + config.action_tightening_score_context_weight
        + config.action_tightening_shot_change_weight
        + config.action_tightening_distance_to_change_weight
    )
    if weight_sum <= 0:
        return 0.0
    return round(total / weight_sum, 3)


def tighten_goal_action_window(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_goal_action_candidate: dict[str, Any],
    config: PipelineConfig,
    audio_signals: Optional[list[Any]] = None,
    shot_change_overrides: Optional[dict[tuple[float, float], dict[str, float]]] = None,
) -> dict[str, Any]:
    if audio_signals is None:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
    shot_change_overrides = shot_change_overrides or {}

    sub_windows = generate_action_sub_windows(broad_goal_action_candidate, config=config)
    evaluated = []
    for sub_window in sub_windows:
        start_time = float(sub_window["start_time"])
        end_time = float(sub_window["end_time"])
        audio_score, audio_peak = compute_audio_peak_score(audio_signals, start_time, end_time, config)
        shot_change = shot_change_overrides.get(
            (start_time, end_time),
            compute_shot_change_density(video_path, window_start=start_time, window_end=end_time, cfg=config),
        )
        context = build_score_change_context(confirmed_score_change, window_start=start_time, window_end=end_time)
        distance = _distance_to_change_score(start_time, end_time, confirmed_score_change, config)
        breakdown = {
            "audio_peak_score": audio_score,
            "audio_peak_zscore": audio_peak,
            "score_context_score": context["context_score"],
            "score_context_breakdown": context,
            "shot_change_score": float(shot_change.get("score", 0.0)),
            "shot_change_density": float(shot_change.get("density", 0.0)),
            "shot_change_active_transitions": int(shot_change.get("active_transitions", 0)),
            "shot_change_sampled_transitions": int(shot_change.get("sampled_transitions", 0)),
            "distance_to_change_score": distance["distance_to_change_score"],
            "distance_to_change_seconds": distance["distance_to_change_seconds"],
        }
        final_score = _weighted_tightening_score(breakdown, config)
        explanation = (
            f"tightened window favored score-context {breakdown['score_context_score']:.3f}, "
            f"shot-change {breakdown['shot_change_density']:.3f}, "
            f"and distance-to-change {breakdown['distance_to_change_seconds']:.3f}s"
        )
        evaluated.append(
            {
                **sub_window,
                "final_score": final_score,
                "signal_breakdown": breakdown,
                "why_it_scored": explanation,
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item["final_score"]),
            -float(item["signal_breakdown"]["score_context_score"]),
            float(item["signal_breakdown"]["distance_to_change_seconds"]),
            float(item["start_time"]),
        )
    )
    for rank, item in enumerate(evaluated, start=1):
        item["rank"] = rank

    tightened = evaluated[0] if evaluated else None
    blocker = None
    if tightened and float(tightened["window_duration_seconds"]) >= float(get_window_value(broad_goal_action_candidate, "end_time", 0.0)) - float(get_window_value(broad_goal_action_candidate, "start_time", 0.0)):
        blocker = "Tightening did not reduce the broad goal-action candidate."
    if not tightened:
        blocker = "No valid sub-windows were generated inside the broad goal-action candidate."

    return {
        "broad_goal_action_candidate": broad_goal_action_candidate,
        "sub_windows_evaluated": evaluated,
        "tightened_goal_action_candidate": tightened,
        "blocker": blocker,
    }


def build_action_tightening_report(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_goal_action_candidate: dict[str, Any],
    tightening_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    tightened = tightening_result.get("tightened_goal_action_candidate")
    return {
        "file_used": video_path,
        "confirmed_score_change_used": confirmed_score_change,
        "broad_goal_action_candidate": broad_goal_action_candidate,
        "sub_windows_evaluated": tightening_result.get("sub_windows_evaluated", []),
        "tightened_goal_action_candidate": tightened,
        "why_it_won": tightened.get("why_it_scored") if isinstance(tightened, dict) else None,
        "config_used": {
            "action_tightening_window_sizes": config.action_tightening_window_sizes or [8.0, 10.0, 12.0, 14.0, 16.0],
            "action_tightening_step_seconds": config.action_tightening_step_seconds,
            "action_tightening_audio_weight": config.action_tightening_audio_weight,
            "action_tightening_score_context_weight": config.action_tightening_score_context_weight,
            "action_tightening_shot_change_weight": config.action_tightening_shot_change_weight,
            "action_tightening_distance_to_change_weight": config.action_tightening_distance_to_change_weight,
            "action_tightening_max_final_clip_length": config.action_tightening_max_final_clip_length,
            "action_tightening_distance_scale_seconds": config.action_tightening_distance_scale_seconds,
        },
        "blocker": tightening_result.get("blocker"),
    }
