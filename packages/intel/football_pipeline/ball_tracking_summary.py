"""
Ball Tracking Summary — Batch FI-1

Compact artifact summaries for ball tracking results and per-event ball context.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def summarize_ball_tracking(
    ball_tracking_result: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Compact artifact summary of ball tracking results."""
    if config is None:
        config = PipelineConfig()
    if not config.ball_tracking_enabled:
        return {"ball_tracking_summary": {"enabled": False}, "blockers": [{"reason": "ball_tracking_disabled"}]}

    tracks = ball_tracking_result.get("tracks", [])
    primary_track_id = ball_tracking_result.get("primary_track_id")

    # Find primary track
    primary_track = None
    for t in tracks:
        if t.get("track_id") == primary_track_id:
            primary_track = t
            break

    summary = {
        "total_tracks": len(tracks),
        "primary_track_id": primary_track_id,
        "primary_track_confidence": primary_track.get("track_confidence", 0.0) if primary_track else 0.0,
        "primary_track_classification": primary_track.get("track_classification", "none") if primary_track else "none",
        "primary_track_coverage_ratio": primary_track.get("coverage_ratio", 0.0) if primary_track else 0.0,
        "tracks": [
            {
                "track_id": t.get("track_id"),
                "start_frame": t.get("start_frame"),
                "end_frame": t.get("end_frame"),
                "frames_covered": t.get("frames_covered"),
                "coverage_ratio": t.get("coverage_ratio"),
                "track_confidence": t.get("track_confidence"),
                "track_classification": t.get("track_classification"),
            }
            for t in tracks
        ],
    }

    return {"ball_tracking_summary": summary, "blockers": []}


def summarize_ball_context_for_events(
    events: list[dict[str, Any]],
    ball_tracking_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Per-event ball context summary for downstream use."""
    if config is None:
        config = PipelineConfig()
    if not config.ball_tracking_event_context_enabled:
        return {"event_contexts": [], "blockers": [{"reason": "ball_tracking_event_context_disabled"}]}

    from .ball_tracking import build_ball_context_for_event

    ball_result = {"tracks": ball_tracking_summary.get("ball_tracking_summary", {}).get("tracks", [])}
    event_contexts = []
    for event in events:
        ctx = build_ball_context_for_event(event, ball_result, config=config)
        event_contexts.append(ctx)

    # Summary stats
    strong_count = sum(1 for e in event_contexts if e.get("ball_context", {}).get("ball_context_label") == "strong_ball_presence")
    moderate_count = sum(1 for e in event_contexts if e.get("ball_context", {}).get("ball_context_label") == "moderate_ball_presence")
    weak_count = sum(1 for e in event_contexts if e.get("ball_context", {}).get("ball_context_label") == "weak_ball_presence")
    missing_count = sum(1 for e in event_contexts if e.get("ball_context", {}).get("ball_context_label") == "ball_missing_or_unclear")

    return {
        "event_contexts": event_contexts,
        "summary_stats": {
            "total_events": len(event_contexts),
            "strong_ball_presence": strong_count,
            "moderate_ball_presence": moderate_count,
            "weak_ball_presence": weak_count,
            "ball_missing_or_unclear": missing_count,
        },
        "blockers": [],
    }
