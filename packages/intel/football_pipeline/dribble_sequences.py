from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def _clip_window(start_time: float, end_time: float) -> dict[str, float]:
    return {
        "start_time": round(start_time, 3),
        "end_time": round(end_time, 3),
        "duration_seconds": round(max(0.0, end_time - start_time), 3),
    }


def package_dribble_sequence(
    *,
    candidate: dict[str, Any],
    video_duration: float,
    config: PipelineConfig,
) -> dict[str, Any]:
    peak_window = candidate.get("candidate_window") or {
        "start_time": float(candidate.get("start_time", 0.0) or 0.0),
        "end_time": float(candidate.get("end_time", 0.0) or 0.0),
        "duration_seconds": float(candidate.get("duration_seconds", 0.0) or 0.0),
    }
    peak_start = float(peak_window.get("start_time", 0.0) or 0.0)
    peak_end = float(peak_window.get("end_time", peak_start) or peak_start)
    peak_duration = max(0.0, peak_end - peak_start)

    lead_target = min(float(config.dribble_sequence_lead_in_seconds), peak_start)
    aftermath_target = min(float(config.dribble_sequence_aftermath_seconds), max(0.0, video_duration - peak_end))

    available_budget = max(0.0, float(config.dribble_sequence_max_duration) - peak_duration)
    desired_budget = lead_target + aftermath_target
    scale = min(1.0, available_budget / desired_budget) if desired_budget > 0 else 0.0
    lead_duration = round(lead_target * scale, 3)
    aftermath_duration = round(aftermath_target * scale, 3)

    lead_window = None
    if lead_duration > 0:
        lead_window = _clip_window(max(0.0, peak_start - lead_duration), peak_start)
    aftermath_window = None
    if aftermath_duration > 0:
        aftermath_window = _clip_window(peak_end, min(video_duration, peak_end + aftermath_duration))

    peak_window = _clip_window(peak_start, peak_end)
    final_duration = round(
        peak_window["duration_seconds"]
        + (lead_window["duration_seconds"] if lead_window else 0.0)
        + (aftermath_window["duration_seconds"] if aftermath_window else 0.0),
        3,
    )
    partial_penalty = 0.0
    if lead_window is None:
        partial_penalty += 0.08
    if aftermath_window is None:
        partial_penalty += 0.08
    duration_fitness = max(0.0, 1.0 - abs(final_duration - float(config.dribble_sequence_max_duration)) / max(0.001, float(config.dribble_sequence_max_duration)))
    peak_strength = float(candidate.get("final_score", 0.0) or 0.0)
    context_fill = 0.0
    if lead_window:
        context_fill += 0.5
    if aftermath_window:
        context_fill += 0.5
    coherence = round(max(0.0, min(1.0, (0.55 * peak_strength) + (0.25 * duration_fitness) + (0.20 * context_fill) - partial_penalty)), 4)

    blocker = None
    if not config.allow_partial_dribble_sequences and (lead_window is None or aftermath_window is None):
        blocker = "partial_dribble_sequence_not_allowed"
    elif coherence < float(config.dribble_sequence_min_coherence_score):
        blocker = "dribble_sequence_coherence_below_threshold"

    rationale = (
        f"Packaged dribble sequence with peak score {peak_strength:.3f}, "
        f"duration fitness {duration_fitness:.3f}, context fill {context_fill:.3f}, and coherence {coherence:.3f}."
    )

    return {
        "asset": candidate.get("asset"),
        "event_index": candidate.get("event_index"),
        "event_type": "dribble_sequence_candidate",
        "lead_in_window": lead_window,
        "peak_window": peak_window,
        "aftermath_window": aftermath_window,
        "final_sequence_duration": final_duration,
        "coherence_score": coherence,
        "score_breakdown": {
            "peak_strength": round(peak_strength, 4),
            "duration_fitness": round(duration_fitness, 4),
            "context_fill": round(context_fill, 4),
            "partial_penalty": round(partial_penalty, 4),
        },
        "rationale": rationale,
        "trust_class": "dribble_sequence_candidate",
        "source_dribble_candidate": candidate,
        "blocker": blocker,
    }
