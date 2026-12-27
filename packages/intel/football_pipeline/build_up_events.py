from __future__ import annotations

from typing import Any, Optional

import cv2

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .window_ranking import compute_audio_peak_score, compute_shot_change_density


def _candidate_sizes(config: PipelineConfig, search_back_window: float) -> list[float]:
    configured = config.build_up_candidate_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [4.0, 5.0, 6.0]
    return [round(size, 3) for size in sizes if 0 < size <= search_back_window + 1e-9]


def generate_build_up_candidate_windows(
    *,
    downstream_event_start: float,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    search_start = max(0.0, downstream_event_start - float(config.build_up_search_back_window_seconds))
    search_back_window = max(0.0, downstream_event_start - search_start)
    step = float(config.build_up_candidate_step_seconds)
    windows: list[dict[str, Any]] = []
    seen: set[tuple[float, float]] = set()
    index = 0
    for size in _candidate_sizes(config, search_back_window):
        current = search_start
        last_start = max(search_start, downstream_event_start - size)
        while current <= last_start + 1e-9:
            ws = round(current, 3)
            we = round(min(downstream_event_start, current + size), 3)
            key = (ws, we)
            if key not in seen:
                seen.add(key)
                windows.append(
                    {
                        "candidate_window_index": index,
                        "start_time": ws,
                        "end_time": we,
                        "window_duration_seconds": round(we - ws, 3),
                        "gap_to_downstream_seconds": round(max(0.0, downstream_event_start - we), 3),
                    }
                )
                index += 1
            current += step
    return windows


def _motion_score(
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


def _proximity_score(*, downstream_event_start: float, window_end: float, config: PipelineConfig) -> dict[str, float]:
    gap = max(0.0, downstream_event_start - window_end)
    score = max(0.0, 1.0 - (gap / max(0.001, float(config.build_up_search_back_window_seconds))))
    return {
        "gap_to_downstream_seconds": round(gap, 4),
        "proximity_to_downstream_score": round(score, 4),
    }


def _event_structure_score(*, downstream_event_start: float, window_start: float, window_end: float, config: PipelineConfig) -> float:
    gap = max(0.0, downstream_event_start - window_end)
    duration = max(0.0, window_end - window_start)
    gap_score = max(0.0, 1.0 - abs(gap - 0.75) / max(0.75, float(config.build_up_candidate_step_seconds) * 2.0))
    duration_sizes = _candidate_sizes(config, float(config.build_up_search_back_window_seconds))
    preferred = duration_sizes[0] if duration_sizes else duration
    duration_score = max(0.0, 1.0 - abs(duration - preferred) / max(0.001, preferred))
    return round((gap_score * 0.6) + (duration_score * 0.4), 4)


def _weighted_score(breakdown: dict[str, float], config: PipelineConfig) -> float:
    total = (
        float(config.build_up_motion_weight) * float(breakdown.get("motion_concentration_score", 0.0))
        + float(config.build_up_shot_change_weight) * float(breakdown.get("shot_change_score", 0.0))
        + float(config.build_up_proximity_weight) * float(breakdown.get("proximity_to_downstream_score", 0.0))
        + float(config.build_up_event_structure_weight) * float(breakdown.get("event_structure_score", 0.0))
        + float(config.build_up_audio_weight) * float(breakdown.get("audio_build_score", 0.0))
    )
    weight_sum = (
        float(config.build_up_motion_weight)
        + float(config.build_up_shot_change_weight)
        + float(config.build_up_proximity_weight)
        + float(config.build_up_event_structure_weight)
        + float(config.build_up_audio_weight)
    )
    if weight_sum <= 0:
        return 0.0
    return round(total / weight_sum, 4)


def select_build_up_candidate(
    *,
    video_path: str,
    downstream_event: dict[str, Any],
    config: PipelineConfig,
    audio_signals: Optional[list[Any]] = None,
    visual_signal_overrides: Optional[dict[tuple[float, float], dict[str, Any]]] = None,
) -> dict[str, Any]:
    if audio_signals is None:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
    downstream_event_start = float(downstream_event.get("start_time", 0.0) or 0.0)
    search_start = max(0.0, downstream_event_start - float(config.build_up_search_back_window_seconds))
    windows = generate_build_up_candidate_windows(
        downstream_event_start=downstream_event_start,
        config=config,
    )
    evaluated = []
    for candidate in windows:
        start = float(candidate["start_time"])
        end = float(candidate["end_time"])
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
        motion = _motion_score(video_path, window_start=start, window_end=end, config=config)
        proximity = _proximity_score(
            downstream_event_start=downstream_event_start,
            window_end=end,
            config=config,
        )
        event_structure = _event_structure_score(
            downstream_event_start=downstream_event_start,
            window_start=start,
            window_end=end,
            config=config,
        )
        breakdown = {
            "motion_concentration_score": round(float(motion.get("motion_concentration_score", 0.0)), 4),
            "motion_intensity": round(float(motion.get("motion_intensity", 0.0)), 4),
            "shot_change_score": round(float(shot_change.get("score", 0.0)), 4),
            "shot_change_density": round(float(shot_change.get("density", 0.0)), 4),
            "proximity_to_downstream_score": round(float(proximity.get("proximity_to_downstream_score", 0.0)), 4),
            "gap_to_downstream_seconds": round(float(proximity.get("gap_to_downstream_seconds", 0.0)), 4),
            "event_structure_score": round(float(event_structure), 4),
            "audio_build_score": round(float(audio_score), 4),
            "audio_peak_zscore": round(float(audio_peak), 4),
        }
        final_score = _weighted_score(breakdown, config)
        evaluated.append(
            {
                **candidate,
                "final_score": final_score,
                "score_breakdown": breakdown,
                "why_it_scored": (
                    f"build-up window favored motion {breakdown['motion_concentration_score']:.3f}, "
                    f"shot-change {breakdown['shot_change_score']:.3f}, downstream proximity {breakdown['gap_to_downstream_seconds']:.3f}s, "
                    f"and event structure {breakdown['event_structure_score']:.3f}"
                ),
            }
        )
    evaluated.sort(
        key=lambda item: (
            -float(item.get("final_score", 0.0)),
            -float((item.get("score_breakdown") or {}).get("proximity_to_downstream_score", 0.0)),
            -float((item.get("score_breakdown") or {}).get("motion_concentration_score", 0.0)),
            float(item.get("start_time", 0.0)),
        )
    )
    for rank, item in enumerate(evaluated, start=1):
        item["rank"] = rank
    winner = evaluated[0] if evaluated else None
    blocker = None if winner else "No valid build-up candidate windows were generated."
    return {
        "downstream_event_used": downstream_event,
        "search_back_range": {
            "start_time": round(search_start, 3),
            "end_time": round(downstream_event_start, 3),
            "duration_seconds": round(max(0.0, downstream_event_start - search_start), 3),
        },
        "candidate_windows_considered": evaluated,
        "winning_build_up_candidate": winner,
        "why_it_won": winner.get("why_it_scored") if winner else None,
        "blocker": blocker,
    }


def build_build_up_event_report(
    *,
    asset: str,
    downstream_event: dict[str, Any],
    selection_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    return {
        "asset": asset,
        "downstream_event_used": downstream_event,
        "search_back_range": selection_result.get("search_back_range"),
        "candidate_windows_considered": selection_result.get("candidate_windows_considered", []),
        "winning_build_up_candidate": selection_result.get("winning_build_up_candidate"),
        "score_breakdown": (
            (selection_result.get("winning_build_up_candidate") or {}).get("score_breakdown")
            if isinstance(selection_result.get("winning_build_up_candidate"), dict)
            else None
        ),
        "why_it_won": selection_result.get("why_it_won"),
        "trust_class": "build_up_candidate",
        "config_used": {
            "enable_build_up_candidate_detection": config.enable_build_up_candidate_detection,
            "build_up_search_back_window_seconds": config.build_up_search_back_window_seconds,
            "build_up_candidate_window_sizes": config.build_up_candidate_window_sizes or [4.0, 5.0, 6.0],
            "build_up_candidate_step_seconds": config.build_up_candidate_step_seconds,
            "build_up_motion_weight": config.build_up_motion_weight,
            "build_up_shot_change_weight": config.build_up_shot_change_weight,
            "build_up_proximity_weight": config.build_up_proximity_weight,
            "build_up_event_structure_weight": config.build_up_event_structure_weight,
            "build_up_audio_weight": config.build_up_audio_weight,
            "build_up_include_non_goal_events": config.build_up_include_non_goal_events,
            "max_build_up_outputs": config.max_build_up_outputs,
        },
        "blocker": selection_result.get("blocker"),
    }
