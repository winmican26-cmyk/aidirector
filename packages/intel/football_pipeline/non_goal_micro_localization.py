from __future__ import annotations

from typing import Any, Optional

import cv2

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .window_ranking import compute_audio_peak_score, compute_shot_change_density


def _non_goal_micro_window_sizes(config: PipelineConfig, candidate_duration: float) -> list[float]:
    configured = config.non_goal_micro_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [3.0, 4.0, 5.0, 6.0]
    limit = min(candidate_duration, float(config.non_goal_micro_localization_preferred_max_clip_length))
    return [round(size, 3) for size in sizes if 0 < size <= limit + 1e-9]


def generate_non_goal_micro_windows(
    candidate: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    start = float(candidate.get("start_time", 0.0) or 0.0)
    end = float(candidate.get("end_time", start) or start)
    duration = max(0.0, end - start)
    step = float(config.non_goal_micro_window_step_seconds)
    windows: list[dict[str, Any]] = []
    seen: set[tuple[float, float]] = set()
    index = 0
    for size in _non_goal_micro_window_sizes(config, duration):
        current = start
        last_start = max(start, end - size)
        while current <= last_start + 1e-9:
            ws = round(current, 3)
            we = round(min(end, current + size), 3)
            key = (ws, we)
            if key not in seen:
                seen.add(key)
                windows.append(
                    {
                        "micro_window_index": index,
                        "start_time": ws,
                        "end_time": we,
                        "window_duration_seconds": round(we - ws, 3),
                    }
                )
                index += 1
            current += step
    return windows


def _compute_motion_concentration(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    config: PipelineConfig,
) -> dict[str, float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {"motion_concentration_score": 0.0, "motion_intensity": 0.0}

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    timestamps = []
    current = window_start
    step = max(0.4, float(config.window_ranking_frame_sample_step))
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
        frames.append(cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA))
    cap.release()

    if len(frames) < 2:
        return {"motion_concentration_score": 0.0, "motion_intensity": 0.0}

    deltas = []
    for idx in range(1, len(frames)):
        delta = cv2.absdiff(frames[idx], frames[idx - 1])
        deltas.append(float(delta.mean()))

    intensity = sum(deltas) / len(deltas)
    score = min(1.0, intensity / max(0.001, float(config.non_goal_motion_spike_threshold)))
    return {
        "motion_concentration_score": round(score, 4),
        "motion_intensity": round(intensity, 4),
    }


def _replay_support_in_window(
    video_path: str,
    *,
    window_end: float,
    duration_sec: float,
    config: PipelineConfig,
    visual_signal_overrides: Optional[dict[tuple[float, float], dict[str, Any]]] = None,
) -> float:
    support_start = round(min(duration_sec, window_end + 1.5), 3)
    support_end = round(min(duration_sec, support_start + 4.0), 3)
    if support_end <= support_start:
        return 0.0
    override = (visual_signal_overrides or {}).get((support_start, support_end))
    if override and "shot_change_score" in override:
        return round(float(override.get("shot_change_score", 0.0)), 4)
    return round(
        float(
            compute_shot_change_density(
                video_path,
                window_start=support_start,
                window_end=support_end,
                cfg=config,
            ).get("score", 0.0)
        ),
        4,
    )


def _peak_region_proximity_score(
    *,
    window_start: float,
    window_end: float,
    candidate_peak_time: float,
    config: PipelineConfig,
) -> dict[str, float]:
    center = (window_start + window_end) / 2.0
    distance = abs(center - candidate_peak_time)
    score = max(0.0, 1.0 - (distance / max(0.001, float(config.non_goal_micro_localization_proximity_scale_seconds))))
    return {
        "distance_to_candidate_peak_seconds": round(distance, 4),
        "peak_region_proximity_score": round(score, 4),
    }


def _weighted_micro_score(breakdown: dict[str, float], config: PipelineConfig) -> float:
    total = (
        float(config.non_goal_micro_localization_shot_change_weight) * float(breakdown.get("shot_change_score", 0.0))
        + float(config.non_goal_micro_localization_audio_weight) * float(breakdown.get("audio_concentration_score", 0.0))
        + float(config.non_goal_micro_localization_motion_weight) * float(breakdown.get("motion_concentration_score", 0.0))
        + float(config.non_goal_micro_localization_replay_weight) * float(breakdown.get("replay_like_support_score", 0.0))
        + float(config.non_goal_micro_localization_proximity_weight) * float(breakdown.get("peak_region_proximity_score", 0.0))
    )
    weight_sum = (
        float(config.non_goal_micro_localization_shot_change_weight)
        + float(config.non_goal_micro_localization_audio_weight)
        + float(config.non_goal_micro_localization_motion_weight)
        + float(config.non_goal_micro_localization_replay_weight)
        + float(config.non_goal_micro_localization_proximity_weight)
    )
    if weight_sum <= 0:
        return 0.0
    return round(total / weight_sum, 4)


def localize_non_goal_micro_window(
    *,
    video_path: str,
    candidate: dict[str, Any],
    config: PipelineConfig,
    duration_sec: float | None = None,
    audio_signals: Optional[list[Any]] = None,
    visual_signal_overrides: Optional[dict[tuple[float, float], dict[str, Any]]] = None,
) -> dict[str, Any]:
    if audio_signals is None:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
    candidate_duration = max(0.0, float(candidate.get("end_time", 0.0) or 0.0) - float(candidate.get("start_time", 0.0) or 0.0))
    candidate_peak_time = float(candidate.get("center_time", (float(candidate.get("start_time", 0.0) or 0.0) + float(candidate.get("end_time", 0.0) or 0.0)) / 2.0) or 0.0)
    duration_sec = float(duration_sec if duration_sec is not None else candidate.get("end_time", 0.0) or 0.0)

    micro_windows = generate_non_goal_micro_windows(candidate, config=config)
    evaluated: list[dict[str, Any]] = []
    for micro in micro_windows:
        start = float(micro["start_time"])
        end = float(micro["end_time"])
        audio_score, audio_peak = compute_audio_peak_score(audio_signals, start, end, config)
        override = (visual_signal_overrides or {}).get((start, end), {})
        shot_change = compute_shot_change_density(video_path, window_start=start, window_end=end, cfg=config)
        if override:
            shot_change = {
                **shot_change,
                **{key: value for key, value in override.items() if key.startswith("shot_change_")},
            }
            audio_score = float(override.get("audio_peak_score", audio_score))
            audio_peak = float(override.get("audio_peak_zscore", audio_peak))
        motion = _compute_motion_concentration(
            video_path,
            window_start=start,
            window_end=end,
            config=config,
        )
        if override:
            motion = {
                **motion,
                **{key: value for key, value in override.items() if key.startswith("motion_")},
            }
        proximity = _peak_region_proximity_score(
            window_start=start,
            window_end=end,
            candidate_peak_time=candidate_peak_time,
            config=config,
        )
        replay_support = _replay_support_in_window(
            video_path,
            window_end=end,
            duration_sec=duration_sec,
            config=config,
            visual_signal_overrides=visual_signal_overrides,
        )
        breakdown = {
            "shot_change_score": round(float(shot_change.get("score", 0.0)), 4),
            "shot_change_density": round(float(shot_change.get("density", 0.0)), 4),
            "audio_concentration_score": round(float(audio_score), 4),
            "audio_peak_zscore": round(float(audio_peak), 4),
            "motion_concentration_score": round(float(motion.get("motion_concentration_score", 0.0)), 4),
            "motion_intensity": round(float(motion.get("motion_intensity", 0.0)), 4),
            "replay_like_support_score": round(float(replay_support), 4),
            "peak_region_proximity_score": round(float(proximity.get("peak_region_proximity_score", 0.0)), 4),
            "distance_to_candidate_peak_seconds": round(float(proximity.get("distance_to_candidate_peak_seconds", 0.0)), 4),
        }
        final_score = _weighted_micro_score(breakdown, config)
        evaluated.append(
            {
                **micro,
                "final_score": final_score,
                "score_breakdown": breakdown,
                "why_it_scored": (
                    f"non-goal micro-window favored shot-change {breakdown['shot_change_score']:.3f}, "
                    f"audio {breakdown['audio_concentration_score']:.3f}, motion {breakdown['motion_concentration_score']:.3f}, "
                    f"and candidate-peak proximity {breakdown['distance_to_candidate_peak_seconds']:.3f}s"
                ),
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item.get("final_score", 0.0)),
            -float((item.get("score_breakdown") or {}).get("shot_change_score", 0.0)),
            -float((item.get("score_breakdown") or {}).get("audio_concentration_score", 0.0)),
            float((item.get("score_breakdown") or {}).get("distance_to_candidate_peak_seconds", 0.0)),
            float(item.get("start_time", 0.0)),
        )
    )
    for rank, item in enumerate(evaluated, start=1):
        item["rank"] = rank

    winner = evaluated[0] if evaluated else None
    blocker = None
    if not winner:
        blocker = "No valid micro-windows were generated inside the non-goal candidate window."
    elif float(winner.get("window_duration_seconds", 0.0)) >= candidate_duration:
        blocker = "Non-goal micro localization did not shorten the selected candidate window."

    final_window = {
        "start_time": round(float(winner.get("start_time", candidate.get("start_time", 0.0))) if winner else float(candidate.get("start_time", 0.0)), 3),
        "end_time": round(float(winner.get("end_time", candidate.get("end_time", 0.0))) if winner else float(candidate.get("end_time", 0.0)), 3),
        "duration_seconds": round(
            max(
                0.0,
                float(winner.get("end_time", candidate.get("end_time", 0.0))) - float(winner.get("start_time", candidate.get("start_time", 0.0)))
                if winner
                else float(candidate.get("end_time", 0.0)) - float(candidate.get("start_time", 0.0))
            ),
            3,
        ),
        "used_localized_window": bool(winner and not blocker),
    }

    return {
        "original_non_goal_candidate_window": {
            "start_time": round(float(candidate.get("start_time", 0.0) or 0.0), 3),
            "end_time": round(float(candidate.get("end_time", 0.0) or 0.0), 3),
            "duration_seconds": round(candidate_duration, 3),
        },
        "micro_windows_evaluated": evaluated,
        "winning_micro_window": winner,
        "why_it_won": winner.get("why_it_scored") if winner else None,
        "final_render_window": final_window,
        "blocker": blocker,
    }


def build_non_goal_micro_localization_report(
    *,
    asset: str,
    candidate: dict[str, Any],
    localization_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    return {
        "asset": asset,
        "event_index": candidate.get("event_index"),
        "assigned_label": candidate.get("event_type"),
        "original_non_goal_candidate_window": localization_result.get("original_non_goal_candidate_window"),
        "micro_windows_evaluated": localization_result.get("micro_windows_evaluated", []),
        "winning_micro_window": localization_result.get("winning_micro_window"),
        "why_it_won": localization_result.get("why_it_won"),
        "ambiguity_state": candidate.get("ambiguity_state"),
        "label_ambiguous": candidate.get("label_ambiguous"),
        "final_render_window": localization_result.get("final_render_window"),
        "config_used": {
            "non_goal_micro_window_sizes": config.non_goal_micro_window_sizes or [3.0, 4.0, 5.0, 6.0],
            "non_goal_micro_window_step_seconds": config.non_goal_micro_window_step_seconds,
            "non_goal_micro_localization_shot_change_weight": config.non_goal_micro_localization_shot_change_weight,
            "non_goal_micro_localization_audio_weight": config.non_goal_micro_localization_audio_weight,
            "non_goal_micro_localization_motion_weight": config.non_goal_micro_localization_motion_weight,
            "non_goal_micro_localization_replay_weight": config.non_goal_micro_localization_replay_weight,
            "non_goal_micro_localization_proximity_weight": config.non_goal_micro_localization_proximity_weight,
            "non_goal_micro_localization_preferred_max_clip_length": config.non_goal_micro_localization_preferred_max_clip_length,
            "non_goal_micro_localization_proximity_scale_seconds": config.non_goal_micro_localization_proximity_scale_seconds,
        },
        "blocker": localization_result.get("blocker"),
    }
