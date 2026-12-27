from __future__ import annotations

from typing import Any, Optional

import cv2

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .window_ranking import compute_audio_peak_score, compute_shot_change_density


def _candidate_sizes(config: PipelineConfig) -> list[float]:
    configured = config.dribble_candidate_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [4.0, 5.0, 6.0]
    return [round(size, 3) for size in sizes if size > 0]


def generate_dribble_candidate_windows(
    *,
    duration_sec: float,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    step = float(config.dribble_candidate_step_seconds)
    windows: list[dict[str, Any]] = []
    seen: set[tuple[float, float]] = set()
    index = 0
    for size in _candidate_sizes(config):
        current = 0.0
        last_start = max(0.0, duration_sec - size)
        while current <= last_start + 1e-9:
            start_time = round(current, 3)
            end_time = round(min(duration_sec, current + size), 3)
            key = (start_time, end_time)
            if key not in seen:
                seen.add(key)
                windows.append(
                    {
                        "event_index": index,
                        "start_time": start_time,
                        "end_time": end_time,
                        "duration_seconds": round(end_time - start_time, 3),
                    }
                )
                index += 1
            current += step
    return windows


def _sample_motion_deltas(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    config: PipelineConfig,
) -> list[float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    timestamps = []
    current = window_start
    step = max(0.25, float(config.window_ranking_frame_sample_step))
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
        frames.append(cv2.resize(gray, (96, 54), interpolation=cv2.INTER_AREA))
    cap.release()
    if len(frames) < 2:
        return []
    deltas = []
    for idx in range(1, len(frames)):
        delta = cv2.absdiff(frames[idx], frames[idx - 1])
        deltas.append(float(delta.mean()))
    return deltas


def _sustained_motion_features(
    video_path: str,
    *,
    window_start: float,
    window_end: float,
    config: PipelineConfig,
) -> dict[str, float]:
    deltas = _sample_motion_deltas(
        video_path,
        window_start=window_start,
        window_end=window_end,
        config=config,
    )
    if not deltas:
        return {
            "sustained_motion_score": 0.0,
            "motion_intensity": 0.0,
            "motion_stability_score": 0.0,
            "directional_continuity_score": 0.0,
        }
    mean_motion = sum(deltas) / len(deltas)
    threshold = max(0.001, float(config.dribble_sustained_motion_threshold))
    sustained_motion_score = min(1.0, mean_motion / threshold)
    stability = 1.0 - (max(deltas) - min(deltas)) / max(0.001, max(deltas))
    over_threshold = sum(1 for value in deltas if value >= threshold)
    continuity = over_threshold / len(deltas)
    return {
        "sustained_motion_score": round(max(0.0, sustained_motion_score), 4),
        "motion_intensity": round(mean_motion, 4),
        "motion_stability_score": round(max(0.0, min(1.0, stability)), 4),
        "directional_continuity_score": round(max(0.0, min(1.0, continuity)), 4),
    }


def _attack_phase_build_score(
    *,
    window_start: float,
    window_end: float,
    duration_sec: float,
) -> float:
    if duration_sec <= 0:
        return 0.0
    center = (window_start + window_end) / 2.0
    normalized = max(0.0, min(1.0, center / duration_sec))
    preferred = 0.55
    return round(max(0.0, 1.0 - abs(normalized - preferred) / preferred), 4)


def _weighted_score(breakdown: dict[str, float], config: PipelineConfig) -> float:
    total = (
        float(config.dribble_sustained_motion_weight) * float(breakdown.get("sustained_motion_score", 0.0))
        + float(config.dribble_directional_continuity_weight) * float(breakdown.get("directional_continuity_score", 0.0))
        + float(config.dribble_low_cut_density_weight) * float(breakdown.get("low_cut_density_score", 0.0))
        + float(config.dribble_attack_phase_weight) * float(breakdown.get("attack_phase_build_score", 0.0))
        + float(config.dribble_audio_support_weight) * float(breakdown.get("audio_support_score", 0.0))
    )
    weight_sum = (
        float(config.dribble_sustained_motion_weight)
        + float(config.dribble_directional_continuity_weight)
        + float(config.dribble_low_cut_density_weight)
        + float(config.dribble_attack_phase_weight)
        + float(config.dribble_audio_support_weight)
    )
    if weight_sum <= 0:
        return 0.0
    return round(total / weight_sum, 4)


def detect_dribble_candidates(
    *,
    video_path: str,
    asset_path: str,
    config: PipelineConfig,
    duration_sec: float,
    audio_signals: Optional[list[Any]] = None,
) -> dict[str, Any]:
    if not config.enable_dribble_candidate_detection:
        return {
            "asset_used": asset_path,
            "candidate_events_found": [],
            "candidate_event_count": 0,
            "trust_class": "dribble_candidate",
            "config_used": {"enable_dribble_candidate_detection": False},
            "blockers": ["dribble_candidate_detection_disabled"],
        }

    blockers: list[str] = []
    if audio_signals is None:
        try:
            audio_signals = AudioAnalyzer(config.audio_window_sec).analyze(video_path, step_sec=config.audio_step_sec)
        except Exception:
            audio_signals = []
            blockers.append("audio_analysis_failed_for_dribble_detection")

    evaluated: list[dict[str, Any]] = []
    for window in generate_dribble_candidate_windows(duration_sec=duration_sec, config=config):
        start_time = float(window["start_time"])
        end_time = float(window["end_time"])
        motion = _sustained_motion_features(
            video_path,
            window_start=start_time,
            window_end=end_time,
            config=config,
        )
        shot_change = compute_shot_change_density(video_path, window_start=start_time, window_end=end_time, cfg=config)
        audio_score, audio_peak = compute_audio_peak_score(audio_signals, start_time, end_time, config)
        low_cut_density_score = max(0.0, 1.0 - min(1.0, float(shot_change.get("score", 0.0))))
        attack_phase_build_score = _attack_phase_build_score(
            window_start=start_time,
            window_end=end_time,
            duration_sec=duration_sec,
        )
        breakdown = {
            "sustained_motion_score": float(motion.get("sustained_motion_score", 0.0)),
            "motion_intensity": float(motion.get("motion_intensity", 0.0)),
            "motion_stability_score": float(motion.get("motion_stability_score", 0.0)),
            "directional_continuity_score": float(motion.get("directional_continuity_score", 0.0)),
            "low_cut_density_score": round(low_cut_density_score, 4),
            "shot_change_score": round(float(shot_change.get("score", 0.0)), 4),
            "shot_change_density": round(float(shot_change.get("density", 0.0)), 4),
            "attack_phase_build_score": attack_phase_build_score,
            "audio_support_score": round(float(audio_score), 4),
            "audio_peak_zscore": round(float(audio_peak), 4),
        }
        final_score = _weighted_score(breakdown, config)
        if breakdown["sustained_motion_score"] < float(config.dribble_sustained_motion_threshold_score):
            continue
        if final_score < float(config.dribble_candidate_score_threshold):
            continue
        rationale = (
            f"Surfaced dribble_candidate because sustained motion {breakdown['sustained_motion_score']:.3f}, "
            f"directional continuity {breakdown['directional_continuity_score']:.3f}, low cut density {breakdown['low_cut_density_score']:.3f}, "
            f"and attack-phase structure {breakdown['attack_phase_build_score']:.3f} outweighed payoff-style cut density."
        )
        evaluated.append(
            {
                "asset": asset_path,
                "event_index": int(window["event_index"]),
                "event_type": "dribble_candidate",
                "assigned_label": "dribble_candidate",
                "candidate_window": {
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_seconds": float(window["duration_seconds"]),
                },
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": float(window["duration_seconds"]),
                "final_score": final_score,
                "score_breakdown": breakdown,
                "rationale": rationale,
                "trust_class": "dribble_candidate",
                "blocker": None,
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item.get("final_score", 0.0)),
            -float((item.get("score_breakdown") or {}).get("sustained_motion_score", 0.0)),
            float((item.get("candidate_window") or {}).get("start_time", 0.0)),
        )
    )
    for idx, item in enumerate(evaluated):
        item["event_index"] = idx
    rendered = evaluated[: int(config.max_dribble_outputs)]
    return {
        "asset_used": asset_path,
        "candidate_events_found": evaluated,
        "candidate_event_count": len(evaluated),
        "dribble_outputs_rendered": rendered,
        "trust_class": "dribble_candidate",
        "config_used": {
            "enable_dribble_candidate_detection": config.enable_dribble_candidate_detection,
            "dribble_candidate_window_sizes": config.dribble_candidate_window_sizes or [4.0, 5.0, 6.0],
            "dribble_candidate_step_seconds": config.dribble_candidate_step_seconds,
            "dribble_sustained_motion_threshold": config.dribble_sustained_motion_threshold,
            "dribble_sustained_motion_threshold_score": config.dribble_sustained_motion_threshold_score,
            "dribble_sustained_motion_weight": config.dribble_sustained_motion_weight,
            "dribble_directional_continuity_weight": config.dribble_directional_continuity_weight,
            "dribble_low_cut_density_weight": config.dribble_low_cut_density_weight,
            "dribble_attack_phase_weight": config.dribble_attack_phase_weight,
            "dribble_audio_support_weight": config.dribble_audio_support_weight,
            "max_dribble_outputs": config.max_dribble_outputs,
            "dribble_candidate_score_threshold": config.dribble_candidate_score_threshold,
        },
        "blockers": blockers if evaluated else blockers + ["no_dribble_candidates_found"],
    }
