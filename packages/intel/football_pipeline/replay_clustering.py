from __future__ import annotations

from typing import Any, Optional

from .config import PipelineConfig
from .window_ranking import compute_shot_change_density


def _replay_window_sizes(config: PipelineConfig, broad_duration: float) -> list[float]:
    configured = config.replay_clustering_window_sizes
    if configured:
        sizes = [float(size) for size in configured]
    else:
        sizes = [6.0, 8.0, 10.0]
    return [round(size, 3) for size in sizes if 0 < size <= broad_duration + 1e-9]


def generate_replay_candidate_windows(
    broad_reaction_clip: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    start = float(broad_reaction_clip.get("start_time", 0.0))
    end = float(broad_reaction_clip.get("end_time", start))
    duration = max(0.0, end - start)
    step = float(config.replay_clustering_step_seconds)
    windows = []
    idx = 0
    for size in _replay_window_sizes(config, duration):
        current = start
        last_start = max(start, end - size)
        while current <= last_start + 1e-9:
            ws = round(current, 3)
            we = round(min(end, current + size), 3)
            windows.append(
                {
                    "replay_window_index": idx,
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


def _delayed_start_score(
    start_time: float,
    confirmed_score_change: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, float]:
    confirmed_at = float(confirmed_score_change.get("confirmed_at", 0.0) or 0.0)
    delay = max(0.0, start_time - confirmed_at)
    score = min(1.0, delay / float(config.replay_clustering_delay_target_seconds))
    return {
        "delay_from_confirmation_seconds": round(delay, 3),
        "delayed_start_score": round(score, 3),
    }


def _rapid_cut_cluster_score(
    shot_change_density: float,
    active_transitions: int,
    sampled_transitions: int,
    config: PipelineConfig,
) -> float:
    threshold = float(config.replay_clustering_shot_change_burst_threshold)
    if sampled_transitions <= 0:
        return 0.0
    density_component = max(0.0, shot_change_density - threshold) / max(0.001, 1.0 - threshold)
    volume_component = min(1.0, active_transitions / max(1.0, sampled_transitions * 0.6))
    return round(min(1.0, 0.7 * density_component + 0.3 * volume_component), 3)


def _overlap_ratio(
    candidate_start: float,
    candidate_end: float,
    reference_start: float,
    reference_end: float,
) -> float:
    overlap_start = max(candidate_start, reference_start)
    overlap_end = min(candidate_end, reference_end)
    overlap = max(0.0, overlap_end - overlap_start)
    duration = max(0.001, candidate_end - candidate_start)
    return round(overlap / duration, 3)


def _weighted_replay_score(breakdown: dict[str, Any], config: PipelineConfig) -> float:
    total = (
        config.replay_clustering_shot_change_weight * float(breakdown.get("shot_change_score", 0.0))
        + config.replay_clustering_cut_cluster_weight * float(breakdown.get("rapid_cut_cluster_score", 0.0))
        + config.replay_clustering_delayed_start_weight * float(breakdown.get("delayed_start_score", 0.0))
        + config.replay_clustering_aftermath_overlap_weight * float(breakdown.get("aftermath_overlap_score", 0.0))
    )
    denom = (
        config.replay_clustering_shot_change_weight
        + config.replay_clustering_cut_cluster_weight
        + config.replay_clustering_delayed_start_weight
        + config.replay_clustering_aftermath_overlap_weight
    )
    if denom <= 0:
        return 0.0
    return round(total / denom, 3)


def cluster_replay_like_windows(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
    celebration_clip: Optional[dict[str, Any]],
    aftermath_or_replay_clip: Optional[dict[str, Any]],
    config: PipelineConfig,
    shot_change_overrides: Optional[dict[tuple[float, float], dict[str, float]]] = None,
) -> dict[str, Any]:
    shot_change_overrides = shot_change_overrides or {}
    candidate_windows = generate_replay_candidate_windows(broad_reaction_clip, config=config)
    evaluated = []
    aftermath_start = float((aftermath_or_replay_clip or {}).get("start_time", broad_reaction_clip.get("start_time", 0.0)))
    aftermath_end = float((aftermath_or_replay_clip or {}).get("end_time", broad_reaction_clip.get("end_time", 0.0)))
    celebration_start = float((celebration_clip or {}).get("start_time", broad_reaction_clip.get("start_time", 0.0)))
    celebration_end = float((celebration_clip or {}).get("end_time", broad_reaction_clip.get("end_time", 0.0)))

    for window in candidate_windows:
        start_time = float(window["start_time"])
        end_time = float(window["end_time"])
        shot_change = shot_change_overrides.get(
            (start_time, end_time),
            compute_shot_change_density(video_path, window_start=start_time, window_end=end_time, cfg=config),
        )
        delay = _delayed_start_score(start_time, confirmed_score_change, config)
        cluster_score = _rapid_cut_cluster_score(
            float(shot_change.get("density", 0.0)),
            int(shot_change.get("active_transitions", 0)),
            int(shot_change.get("sampled_transitions", 0)),
            config,
        )
        aftermath_overlap = _overlap_ratio(start_time, end_time, aftermath_start, aftermath_end)
        celebration_overlap = _overlap_ratio(start_time, end_time, celebration_start, celebration_end)
        breakdown = {
            "shot_change_score": float(shot_change.get("score", 0.0)),
            "shot_change_density": float(shot_change.get("density", 0.0)),
            "shot_change_active_transitions": int(shot_change.get("active_transitions", 0)),
            "shot_change_sampled_transitions": int(shot_change.get("sampled_transitions", 0)),
            "rapid_cut_cluster_score": cluster_score,
            "delayed_start_score": delay["delayed_start_score"],
            "delay_from_confirmation_seconds": delay["delay_from_confirmation_seconds"],
            "aftermath_overlap_score": aftermath_overlap,
            "celebration_overlap_score": celebration_overlap,
        }
        replay_like_score = _weighted_replay_score(breakdown, config)
        evaluated.append(
            {
                **window,
                "signal_breakdown": breakdown,
                "replay_like_score": replay_like_score,
                "why_it_scored": (
                    f"replay clustering favored cut cluster {cluster_score:.3f}, "
                    f"delay {breakdown['delay_from_confirmation_seconds']:.3f}s, "
                    f"and aftermath overlap {aftermath_overlap:.3f}"
                ),
            }
        )

    evaluated.sort(
        key=lambda item: (
            -float(item["replay_like_score"]),
            -float(item["signal_breakdown"]["rapid_cut_cluster_score"]),
            -float(item["signal_breakdown"]["aftermath_overlap_score"]),
            float(item["start_time"]),
        )
    )
    for rank, item in enumerate(evaluated, start=1):
        item["replay_rank"] = rank

    replay_like_candidate = evaluated[0] if evaluated else None
    blocker = None
    if replay_like_candidate and float(replay_like_candidate["replay_like_score"]) < float(config.replay_clustering_min_score):
        replay_like_candidate = None
        blocker = "Available replay-like clustering signals did not clear the minimum replay score threshold."
    if not evaluated and blocker is None:
        blocker = "No replay candidate windows were generated inside the reaction side."

    return {
        "broad_reaction_clip": broad_reaction_clip,
        "celebration_clip": celebration_clip,
        "aftermath_or_replay_clip": aftermath_or_replay_clip,
        "replay_candidate_windows_evaluated": evaluated,
        "replay_like_candidate": replay_like_candidate,
        "blocker": blocker,
    }


def build_replay_clustering_report(
    *,
    video_path: str,
    confirmed_score_change: dict[str, Any],
    broad_reaction_clip: dict[str, Any],
    celebration_clip: Optional[dict[str, Any]],
    aftermath_or_replay_clip: Optional[dict[str, Any]],
    clustering_result: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    replay_like_candidate = clustering_result.get("replay_like_candidate")
    return {
        "file_used": video_path,
        "confirmed_score_change_used": confirmed_score_change,
        "broad_reaction_clip_used": broad_reaction_clip,
        "refined_reaction_products_used": {
            "celebration_clip": celebration_clip,
            "aftermath_or_replay_clip": aftermath_or_replay_clip,
        },
        "replay_candidate_windows_evaluated": clustering_result.get("replay_candidate_windows_evaluated", []),
        "replay_like_candidate": replay_like_candidate,
        "why_it_was_chosen": replay_like_candidate.get("why_it_scored") if isinstance(replay_like_candidate, dict) else None,
        "config_used": {
            "replay_clustering_window_sizes": config.replay_clustering_window_sizes or [6.0, 8.0, 10.0],
            "replay_clustering_step_seconds": config.replay_clustering_step_seconds,
            "replay_clustering_shot_change_weight": config.replay_clustering_shot_change_weight,
            "replay_clustering_cut_cluster_weight": config.replay_clustering_cut_cluster_weight,
            "replay_clustering_delayed_start_weight": config.replay_clustering_delayed_start_weight,
            "replay_clustering_aftermath_overlap_weight": config.replay_clustering_aftermath_overlap_weight,
            "replay_clustering_shot_change_burst_threshold": config.replay_clustering_shot_change_burst_threshold,
            "replay_clustering_min_score": config.replay_clustering_min_score,
            "replay_clustering_delay_target_seconds": config.replay_clustering_delay_target_seconds,
        },
        "blocker": clustering_result.get("blocker"),
    }
