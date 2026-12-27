from __future__ import annotations

from typing import Any, Optional

from .audio import AudioAnalyzer
from .config import PipelineConfig
from .window_ranking import compute_audio_peak_score, compute_shot_change_density


def _reaction_window_sizes(config: PipelineConfig, broad_duration: float) -> list[float]:
    configured = config.reaction_refinement_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [6.0, 8.0, 10.0, 12.0]
    limit = min(broad_duration, float(config.reaction_refinement_max_clip_length))
    return [round(size, 3) for size in sizes if 0 < size <= limit + 1e-9]


def generate_reaction_sub_windows(
    broad_reaction_clip: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    start = float(broad_reaction_clip.get("start_time", 0.0))
    end = float(broad_reaction_clip.get("end_time", start))
    duration = max(0.0, end - start)
    step = float(config.reaction_refinement_step_seconds)

    windows = []
    idx = 0
    for size in _reaction_window_sizes(config, duration):
        current = start
        last_start = max(start, end - size)
        while current <= last_start + 1e-9:
            ws = round(current, 3)
            we = round(min(end, current + size), 3)
            windows.append(
                {
                    "reaction_window_index": idx,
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


def _audio_persistence_score(
    audio_signals: list[Any],
    start_time: float,
    end_time: float,
    config: PipelineConfig,
) -> dict[str, float]:
    hits = []
    for signal in audio_signals:
        t = float(getattr(signal, "t", -1.0))
        zscore = float(getattr(signal, "zscore", 0.0))
        if start_time <= t <= end_time and zscore > 0:
            hits.append(zscore)
    if not hits:
        return {"audio_persistence_score": 0.0, "audio_signal_count": 0}
    normalized = [min(1.0, score / max(0.001, float(config.audio_peak_z))) for score in hits]
    score = min(1.0, (sum(normalized) / len(normalized)) * min(1.0, len(hits) / 3.0))
    return {
        "audio_persistence_score": round(score, 3),
        "audio_signal_count": len(hits),
    }


def _tail_coverage_score(
    start_time: float,
    end_time: float,
    confirmed_score_change: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, float]:
    confirmed_at = float(confirmed_score_change.get("confirmed_at", 0.0) or 0.0)
    tail_seconds = max(0.0, end_time - max(start_time, confirmed_at))
    score = min(1.0, tail_seconds / max(0.001, float(config.reaction_refinement_max_clip_length)))
    return {
        "tail_seconds_after_confirmation": round(tail_seconds, 3),
        "post_confirmation_tail_score": round(score, 3),
    }


def _confirmation_proximity_score(
    start_time: float,
    end_time: float,
    confirmed_score_change: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, float]:
    confirmed_at = float(confirmed_score_change.get("confirmed_at", 0.0) or 0.0)
    center = (start_time + end_time) / 2.0
    distance = abs(center - confirmed_at)
    score = max(0.0, 1.0 - (distance / float(config.reaction_refinement_distance_scale_seconds)))
    return {
        "distance_from_confirmation_seconds": round(distance, 3),
        "celebration_confirmation_proximity_score": round(score, 3),
    }


def _aftermath_distance_score(
    start_time: float,
    end_time: float,
    confirmed_score_change: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, float]:
    confirmed_at = float(confirmed_score_change.get("confirmed_at", 0.0) or 0.0)
    center = (start_time + end_time) / 2.0
    lag = max(0.0, center - confirmed_at)
    target = float(config.reaction_refinement_aftermath_target_seconds)
    score = min(1.0, lag / target)
    return {
        "lag_from_confirmation_seconds": round(lag, 3),
        "aftermath_confirmation_distance_score": round(score, 3),
    }


def _weighted_reaction_score(intent: str, breakdown: dict[str, Any], config: PipelineConfig) -> float:
    if intent == "celebration":
        total = (
            config.celebration_audio_weight * float(breakdown.get("audio_persistence_score", 0.0))
            + config.celebration_tail_weight * float(breakdown.get("post_confirmation_tail_score", 0.0))
            + config.celebration_shot_change_weight * float(breakdown.get("shot_change_score", 0.0))
            + config.celebration_confirmation_proximity_weight * float(breakdown.get("celebration_confirmation_proximity_score", 0.0))
        )
        denom = (
            config.celebration_audio_weight
            + config.celebration_tail_weight
            + config.celebration_shot_change_weight
            + config.celebration_confirmation_proximity_weight
        )
    else:
        total = (
            config.aftermath_audio_weight * float(breakdown.get("audio_persistence_score", 0.0))
            + config.aftermath_tail_weight * float(breakdown.get("post_confirmation_tail_score", 0.0))
            + config.aftermath_shot_change_weight * float(breakdown.get("shot_change_score", 0.0))
            + config.aftermath_confirmation_distance_weight * float(breakdown.get("aftermath_confirmation_distance_score", 0.0))
        )
        denom = (
            config.aftermath_audio_weight
            + config.aftermath_tail_weight
            + config.aftermath_shot_change_weight
            + config.aftermath_confirmation_distance_weight
        )
    if denom <= 0:
        return 0.0
    return round(total / denom, 3)


def _sort_key(intent: str, item: dict[str, Any]) -> tuple[Any, ...]:
    breakdown = item["signal_breakdown"]
    if intent == "celebration":
        return (
            -float(item["celebration_score"]),
            -float(breakdown["celebration_confirmation_proximity_score"]),
            -float(breakdown["audio_persistence_score"]),
            float(item["start_time"]),
        )
    return (
        -float(item["aftermath_or_replay_score"]),
        -float(breakdown["aftermath_confirmation_distance_score"]),
        -float(breakdown["post_confirmation_tail_score"]),
        float(item["start_time"]),
    )


def _build_product(
    *,
    product_type: str,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
    selected_window: dict[str, Any],
    score_field: str,
    rationale_field: str,
    exported_path: Optional[str] = None,
    metadata_path: Optional[str] = None,
    blocker: Optional[str] = None,
) -> dict[str, Any]:
    return {
        "product_type": product_type,
        "file_used": video_path,
        "change_index": int(broad_reaction_clip.get("change_index", 0) or 0),
        "start_time": float(selected_window.get("start_time", 0.0)),
        "end_time": float(selected_window.get("end_time", 0.0)),
        "duration_seconds": float(selected_window.get("window_duration_seconds", 0.0)),
        "confirmed_score_change_used": confirmed_score_change,
        "broad_reaction_clip_used": broad_reaction_clip,
        "final_score": float(selected_window.get(score_field, 0.0)),
        "signal_breakdown": selected_window.get("signal_breakdown"),
        "rationale": selected_window.get(rationale_field),
        "exported_path": exported_path,
        "metadata_path": metadata_path,
        "blocker": blocker,
    }


def refine_reaction_products(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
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

    sub_windows = generate_reaction_sub_windows(broad_reaction_clip, config=config)
    evaluated = []
    for sub_window in sub_windows:
        start_time = float(sub_window["start_time"])
        end_time = float(sub_window["end_time"])
        audio_peak_score, audio_peak_zscore = compute_audio_peak_score(audio_signals, start_time, end_time, config)
        persistence = _audio_persistence_score(audio_signals, start_time, end_time, config)
        shot_change = shot_change_overrides.get(
            (start_time, end_time),
            compute_shot_change_density(video_path, window_start=start_time, window_end=end_time, cfg=config),
        )
        tail = _tail_coverage_score(start_time, end_time, confirmed_score_change, config)
        proximity = _confirmation_proximity_score(start_time, end_time, confirmed_score_change, config)
        aftermath = _aftermath_distance_score(start_time, end_time, confirmed_score_change, config)
        breakdown = {
            "audio_peak_score": audio_peak_score,
            "audio_peak_zscore": audio_peak_zscore,
            "audio_persistence_score": persistence["audio_persistence_score"],
            "audio_signal_count": persistence["audio_signal_count"],
            "post_confirmation_tail_score": tail["post_confirmation_tail_score"],
            "tail_seconds_after_confirmation": tail["tail_seconds_after_confirmation"],
            "shot_change_score": float(shot_change.get("score", 0.0)),
            "shot_change_density": float(shot_change.get("density", 0.0)),
            "shot_change_active_transitions": int(shot_change.get("active_transitions", 0)),
            "shot_change_sampled_transitions": int(shot_change.get("sampled_transitions", 0)),
            "celebration_confirmation_proximity_score": proximity["celebration_confirmation_proximity_score"],
            "distance_from_confirmation_seconds": proximity["distance_from_confirmation_seconds"],
            "aftermath_confirmation_distance_score": aftermath["aftermath_confirmation_distance_score"],
            "lag_from_confirmation_seconds": aftermath["lag_from_confirmation_seconds"],
        }
        celebration_score = _weighted_reaction_score("celebration", breakdown, config)
        aftermath_score = _weighted_reaction_score("aftermath_or_replay", breakdown, config)
        evaluated.append(
            {
                **sub_window,
                "signal_breakdown": breakdown,
                "celebration_score": celebration_score,
                "aftermath_or_replay_score": aftermath_score,
                "celebration_reason": (
                    f"celebration favored tail {breakdown['tail_seconds_after_confirmation']:.3f}s, "
                    f"audio persistence {breakdown['audio_persistence_score']:.3f}, "
                    f"and confirmation proximity {breakdown['distance_from_confirmation_seconds']:.3f}s"
                ),
                "aftermath_or_replay_reason": (
                    f"aftermath_or_replay favored lag {breakdown['lag_from_confirmation_seconds']:.3f}s, "
                    f"tail {breakdown['tail_seconds_after_confirmation']:.3f}s, "
                    f"and shot-change {breakdown['shot_change_density']:.3f}"
                ),
            }
        )

    celebration_ranked = sorted(evaluated, key=lambda item: _sort_key("celebration", item))
    aftermath_ranked = sorted(evaluated, key=lambda item: _sort_key("aftermath_or_replay", item))
    for rank, item in enumerate(celebration_ranked, start=1):
        item["celebration_rank"] = rank
    for rank, item in enumerate(aftermath_ranked, start=1):
        item["aftermath_or_replay_rank"] = rank

    celebration_clip = celebration_ranked[0] if celebration_ranked else None
    aftermath_clip = aftermath_ranked[0] if aftermath_ranked else None
    blocker = None
    broad_duration = float(broad_reaction_clip.get("duration_seconds", 0.0) or 0.0)
    if celebration_clip and float(celebration_clip["window_duration_seconds"]) >= broad_duration and broad_duration > 0:
        blocker = "Celebration refinement did not reduce the broad reaction clip."
    if not celebration_clip or not aftermath_clip:
        blocker = "No valid reaction sub-windows were generated inside the broad reaction clip."
    elif (
        celebration_clip["start_time"] == aftermath_clip["start_time"]
        and celebration_clip["end_time"] == aftermath_clip["end_time"]
    ):
        blocker = "Celebration and aftermath_or_replay still collapsed to the same reaction sub-window."

    return {
        "broad_reaction_clip": broad_reaction_clip,
        "reaction_sub_windows_evaluated": evaluated,
        "celebration_clip_candidate": celebration_clip,
        "aftermath_or_replay_clip_candidate": aftermath_clip,
        "blocker": blocker,
    }


def build_reaction_refinement_report(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
    refinement_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    celebration = refinement_result.get("celebration_clip_candidate")
    aftermath = refinement_result.get("aftermath_or_replay_clip_candidate")
    return {
        "file_used": video_path,
        "confirmed_score_change_used": confirmed_score_change,
        "broad_reaction_clip_used": broad_reaction_clip,
        "reaction_sub_windows_evaluated": refinement_result.get("reaction_sub_windows_evaluated", []),
        "celebration_clip_selected": celebration,
        "aftermath_or_replay_clip_selected": aftermath,
        "why_celebration_won": celebration.get("celebration_reason") if isinstance(celebration, dict) else None,
        "why_aftermath_or_replay_won": aftermath.get("aftermath_or_replay_reason") if isinstance(aftermath, dict) else None,
        "config_used": {
            "reaction_refinement_window_sizes": config.reaction_refinement_window_sizes or [6.0, 8.0, 10.0, 12.0],
            "reaction_refinement_step_seconds": config.reaction_refinement_step_seconds,
            "reaction_refinement_max_clip_length": config.reaction_refinement_max_clip_length,
            "reaction_refinement_distance_scale_seconds": config.reaction_refinement_distance_scale_seconds,
            "reaction_refinement_aftermath_target_seconds": config.reaction_refinement_aftermath_target_seconds,
            "celebration_audio_weight": config.celebration_audio_weight,
            "celebration_tail_weight": config.celebration_tail_weight,
            "celebration_shot_change_weight": config.celebration_shot_change_weight,
            "celebration_confirmation_proximity_weight": config.celebration_confirmation_proximity_weight,
            "aftermath_audio_weight": config.aftermath_audio_weight,
            "aftermath_tail_weight": config.aftermath_tail_weight,
            "aftermath_shot_change_weight": config.aftermath_shot_change_weight,
            "aftermath_confirmation_distance_weight": config.aftermath_confirmation_distance_weight,
        },
        "blocker": refinement_result.get("blocker"),
    }


def build_refined_reaction_clip_product(
    *,
    product_type: str,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
    selected_window: dict[str, Any],
    exported_path: Optional[str] = None,
    metadata_path: Optional[str] = None,
    blocker: Optional[str] = None,
) -> dict[str, Any]:
    score_field = "celebration_score" if product_type == "celebration_clip" else "aftermath_or_replay_score"
    rationale_field = "celebration_reason" if product_type == "celebration_clip" else "aftermath_or_replay_reason"
    return _build_product(
        product_type=product_type,
        video_path=video_path,
        confirmed_score_change=confirmed_score_change,
        broad_reaction_clip=broad_reaction_clip,
        selected_window=selected_window,
        score_field=score_field,
        rationale_field=rationale_field,
        exported_path=exported_path,
        metadata_path=metadata_path,
        blocker=blocker,
    )
