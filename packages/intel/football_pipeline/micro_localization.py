from __future__ import annotations

from typing import Any, Optional

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .scoreboard import build_score_change_context
from .window_ranking import (
    compute_audio_peak_score,
    compute_burst_density_score,
    compute_shot_change_density,
    get_window_value,
)


def _micro_window_sizes(config: PipelineConfig, tightened_duration: float) -> list[float]:
    configured = config.micro_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [4.0, 5.0, 6.0, 7.0, 8.0]
    limit = min(tightened_duration, float(config.micro_localization_preferred_max_clip_length))
    return [round(size, 3) for size in sizes if 0 < size <= limit + 1e-9]


def generate_micro_windows(
    tightened_goal_action_candidate: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    start = float(get_window_value(tightened_goal_action_candidate, "start_time", 0.0))
    end = float(get_window_value(tightened_goal_action_candidate, "end_time", start))
    duration = max(0.0, end - start)
    step = float(config.micro_window_step_seconds)
    windows = []
    idx = 0
    for size in _micro_window_sizes(config, duration):
        current = start
        last_start = max(start, end - size)
        while current <= last_start + 1e-9:
            ws = round(current, 3)
            we = round(min(end, current + size), 3)
            windows.append(
                {
                    "micro_window_index": idx,
                    "start_time": ws,
                    "end_time": we,
                    "window_duration_seconds": round(we - ws, 3),
                }
            )
            idx += 1
            current += step
    deduped = []
    seen = set()
    for item in windows:
        key = (item["start_time"], item["end_time"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _proximity_to_detection_score(window_start: float, window_end: float, change: dict[str, Any], config: PipelineConfig) -> dict[str, float]:
    detected_at = float(change.get("detected_at", 0.0) or 0.0)
    center = (window_start + window_end) / 2.0
    distance = abs(center - detected_at)
    score = max(0.0, 1.0 - (distance / float(config.micro_localization_proximity_scale_seconds)))
    return {
        "distance_to_detection_seconds": round(distance, 3),
        "proximity_to_detection_score": round(score, 3),
    }


def _weighted_micro_score(breakdown: dict[str, Any], config: PipelineConfig) -> float:
    total = (
        config.micro_localization_audio_weight * float(breakdown.get("audio_peak_score", 0.0))
        + config.micro_localization_score_context_weight * float(breakdown.get("score_context_score", 0.0))
        + config.micro_localization_shot_change_weight * float(breakdown.get("shot_change_score", 0.0))
        + config.micro_localization_proximity_weight * float(breakdown.get("proximity_to_detection_score", 0.0))
        + config.micro_localization_burst_weight * float(breakdown.get("burst_density_score", 0.0))
    )
    weight_sum = (
        config.micro_localization_audio_weight
        + config.micro_localization_score_context_weight
        + config.micro_localization_shot_change_weight
        + config.micro_localization_proximity_weight
        + config.micro_localization_burst_weight
    )
    if weight_sum <= 0:
        return 0.0
    return round(total / weight_sum, 3)


def localize_micro_action_window(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    tightened_goal_action_candidate: dict[str, Any],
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

    micro_windows = generate_micro_windows(tightened_goal_action_candidate, config=config)
    evaluated = []
    for micro in micro_windows:
        start = float(micro["start_time"])
        end = float(micro["end_time"])
        audio_score, audio_peak = compute_audio_peak_score(audio_signals, start, end, config)
        shot_change = shot_change_overrides.get(
            (start, end),
            compute_shot_change_density(video_path, window_start=start, window_end=end, cfg=config),
        )
        context = build_score_change_context(confirmed_score_change, window_start=start, window_end=end)
        proximity = _proximity_to_detection_score(start, end, confirmed_score_change, config)
        burst = compute_burst_density_score(
            shot_change_density=float(shot_change.get("density", 0.0)),
            audio_peak_score=audio_score,
        )
        breakdown = {
            "audio_peak_score": audio_score,
            "audio_peak_zscore": audio_peak,
            "score_context_score": context["context_score"],
            "score_context_breakdown": context,
            "shot_change_score": float(shot_change.get("score", 0.0)),
            "shot_change_density": float(shot_change.get("density", 0.0)),
            "shot_change_active_transitions": int(shot_change.get("active_transitions", 0)),
            "shot_change_sampled_transitions": int(shot_change.get("sampled_transitions", 0)),
            "proximity_to_detection_score": proximity["proximity_to_detection_score"],
            "distance_to_detection_seconds": proximity["distance_to_detection_seconds"],
            "burst_density_score": burst,
        }
        final_score = _weighted_micro_score(breakdown, config)
        why = (
            f"localized micro-window favored burst {burst:.3f}, "
            f"shot-change {breakdown['shot_change_density']:.3f}, "
            f"and detection proximity {breakdown['distance_to_detection_seconds']:.3f}s"
        )
        evaluated.append(
            {
                **micro,
                "final_score": final_score,
                "signal_breakdown": breakdown,
                "why_it_scored": why,
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item["final_score"]),
            -float(item["signal_breakdown"]["burst_density_score"]),
            float(item["signal_breakdown"]["distance_to_detection_seconds"]),
            float(item["start_time"]),
        )
    )
    for rank, item in enumerate(evaluated, start=1):
        item["rank"] = rank

    localized = evaluated[0] if evaluated else None
    blocker = None
    tightened_duration = float(get_window_value(tightened_goal_action_candidate, "end_time", 0.0)) - float(get_window_value(tightened_goal_action_candidate, "start_time", 0.0))
    if localized and float(localized["window_duration_seconds"]) >= tightened_duration:
        blocker = "Micro localization did not reduce the tightened action window."
    if not localized:
        blocker = "No valid micro-windows were generated inside the tightened action window."

    return {
        "tightened_goal_action_candidate": tightened_goal_action_candidate,
        "micro_windows_evaluated": evaluated,
        "localized_micro_action_candidate": localized,
        "blocker": blocker,
    }


def build_micro_localization_report(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    tightened_goal_action_candidate: dict[str, Any],
    localization_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    localized = localization_result.get("localized_micro_action_candidate")
    return {
        "file_used": video_path,
        "confirmed_score_change_used": confirmed_score_change,
        "tightened_action_window_used": tightened_goal_action_candidate,
        "micro_windows_evaluated": localization_result.get("micro_windows_evaluated", []),
        "localized_micro_action_candidate": localized,
        "why_it_won": localized.get("why_it_scored") if isinstance(localized, dict) else None,
        "config_used": {
            "micro_window_sizes": config.micro_window_sizes or [4.0, 5.0, 6.0, 7.0, 8.0],
            "micro_window_step_seconds": config.micro_window_step_seconds,
            "micro_localization_audio_weight": config.micro_localization_audio_weight,
            "micro_localization_score_context_weight": config.micro_localization_score_context_weight,
            "micro_localization_shot_change_weight": config.micro_localization_shot_change_weight,
            "micro_localization_proximity_weight": config.micro_localization_proximity_weight,
            "micro_localization_burst_weight": config.micro_localization_burst_weight,
            "micro_localization_preferred_max_clip_length": config.micro_localization_preferred_max_clip_length,
            "micro_localization_proximity_scale_seconds": config.micro_localization_proximity_scale_seconds,
        },
        "blocker": localization_result.get("blocker"),
    }


def build_localized_action_clip_product(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    tightened_goal_action_candidate: dict[str, Any],
    localized_micro_action_candidate: dict[str, Any],
    exported_path: Optional[str] = None,
    metadata_path: Optional[str] = None,
    blocker: Optional[str] = None,
) -> dict[str, Any]:
    start_time = round(float(localized_micro_action_candidate.get("start_time", 0.0)), 3)
    end_time = round(float(localized_micro_action_candidate.get("end_time", start_time)), 3)
    duration = round(max(0.0, end_time - start_time), 3)
    rationale = localized_micro_action_candidate.get("why_it_scored")
    return {
        "product_type": "localized_action_clip",
        "file_used": video_path,
        "change_index": int(localized_micro_action_candidate.get("change_index", 0) or 0),
        "start_time": start_time,
        "end_time": end_time,
        "duration_seconds": duration,
        "confirmed_score_change_used": confirmed_score_change,
        "tightened_action_window_used": tightened_goal_action_candidate,
        "final_score": localized_micro_action_candidate.get("final_score"),
        "signal_breakdown": localized_micro_action_candidate.get("signal_breakdown"),
        "rationale": rationale,
        "exported_path": exported_path,
        "metadata_path": metadata_path,
        "blocker": blocker,
    }
