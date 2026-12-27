"""
Ball Tracking Upgrade Summary — Batch FI-10

Produces upgraded tracking summaries and frame-level action center stream
for downstream crop control and event anchoring.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_ball_tracking_upgrade(upgrade_result: dict[str, Any]) -> dict[str, Any]:
    """Produce compact summary from ball tracking upgrade output."""
    tracks = upgrade_result.get("tracks", [])
    summary = upgrade_result.get("summary", {})
    primary = upgrade_result.get("primary_track")

    track_details = []
    for t in tracks:
        track_details.append({
            "track_id": t.get("track_id"),
            "original_confidence": t.get("original_track_confidence", 0.0),
            "upgraded_confidence": t.get("upgraded_track_confidence", 0.0),
            "upgraded_track_label": t.get("upgraded_track_label", "insufficient_upgraded_ball_track"),
            "status_impact": t.get("status_impact", "unchanged"),
            "recovered_gap_count": t.get("recovered_gap_count", 0),
            "action_center_reliability_score": t.get("action_center_reliability_score", 0.0),
        })

    return {
        "summary": summary,
        "tracks": track_details,
        "primary_track": {
            "track_id": primary.get("track_id") if primary else None,
            "original_confidence": primary.get("original_track_confidence", 0.0) if primary else 0.0,
            "upgraded_confidence": primary.get("upgraded_track_confidence", 0.0) if primary else 0.0,
            "upgraded_track_label": primary.get("upgraded_track_label") if primary else None,
            "status_change": summary.get("primary_track_status_change", "no_tracks"),
        } if primary else None,
        "action_center_stream_length": len(upgrade_result.get("action_center_stream", [])),
        "config_used": upgrade_result.get("config_used", {}),
        "blockers": upgrade_result.get("blockers", []),
    }


def summarize_action_center_stream(upgrade_result: dict[str, Any]) -> dict[str, Any]:
    """Produce frame-level action center summary for downstream use."""
    stream = upgrade_result.get("action_center_stream", [])
    if not stream:
        return {
            "total_frames": 0,
            "frames_with_observed_ball": 0,
            "frames_with_interpolated_ball": 0,
            "frames_with_carried_forward_ball": 0,
            "frames_missing_ball": 0,
            "action_center_reliable_frame_ratio": 0.0,
            "mean_action_center_reliability": 0.0,
            "blockers": [{"reason": "no_action_center_stream"}],
        }

    source_counts = {}
    reliability_scores = []
    for f in stream:
        src = f.get("source_type", "missing")
        source_counts[src] = source_counts.get(src, 0) + 1
        reliability_scores.append(f.get("action_center_reliability", 0.0))

    mean_rel = sum(reliability_scores) / len(reliability_scores) if reliability_scores else 0.0

    return {
        "total_frames": len(stream),
        "frames_with_observed_ball": source_counts.get("observed", 0),
        "frames_with_interpolated_ball": source_counts.get("interpolated", 0),
        "frames_with_carried_forward_ball": source_counts.get("carried_forward", 0),
        "frames_missing_ball": source_counts.get("missing", 0),
        "action_center_reliable_frame_ratio": round(sum(1 for r in reliability_scores if r >= 0.5) / max(len(reliability_scores), 1), 4),
        "mean_action_center_reliability": round(mean_rel, 4),
        "blockers": [],
    }


def build_upgraded_event_ball_context(
    events: list[dict[str, Any]],
    upgrade_result: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build upgraded ball context for events using FI-10 upgraded tracks.

    This replaces FI-1 ball context with upgraded ball evidence for
    downstream FI-2/FI-3/etc layers.
    """
    if config is None: config = PipelineConfig()

    primary = upgrade_result.get("primary_track")
    action_stream = upgrade_result.get("action_center_stream", [])
    if not primary or not action_stream:
        return {"event_contexts": [], "summary": {"total_events": 0},
                "blockers": [{"reason": "no_upgraded_primary_track"}]}

    # Build lookup: frame_index → ball position
    frame_ball = {}
    for f in action_stream:
        frame_ball[f.get("frame_index", 0)] = {
            "x": f.get("action_center_x", 0.0),
            "y": f.get("action_center_y", 0.0),
            "confidence": f.get("ball_position_confidence", 0.0),
            "source_type": f.get("source_type", "missing"),
            "action_center_reliability": f.get("action_center_reliability", 0.0),
        }

    primary_conf = float(primary.get("upgraded_track_confidence", 0.0) or 0.0)
    primary_label = primary.get("upgraded_track_label", "insufficient_upgraded_ball_track")

    # Map label to FI-2 compatible ball context label
    label_map = {
        "strong_upgraded_ball_track": "strong_ball_presence",
        "moderate_upgraded_ball_track": "moderate_ball_presence",
        "weak_upgraded_ball_track": "weak_ball_presence",
        "insufficient_upgraded_ball_track": "ball_missing_or_unclear",
    }
    ball_context_label = label_map.get(primary_label, "ball_missing_or_unclear")

    event_contexts = []
    for event in events:
        start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
        end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
        fps = max(config.sample_fps, 1.0)
        start_frame = int(start_sec * fps)
        end_frame = int(end_sec * fps)

        # Collect ball positions for event window
        event_positions = []
        for fi in range(start_frame, end_frame + 1):
            if fi in frame_ball:
                bp = frame_ball[fi]
                event_positions.append({
                    "frame_idx": fi,
                    "x": bp["x"],
                    "y": bp["y"],
                    "time_sec": round(fi / fps, 3),
                })

        # Coverage ratio
        total_frames = max(end_frame - start_frame + 1, 1)
        coverage = len(event_positions) / total_frames

        # Average confidence
        avg_conf = primary_conf * coverage

        # Motion intensity proxy (simplified)
        motion_intensity = min(1.0, coverage * 0.8 + primary_conf * 0.2)

        event_contexts.append({
            "ball_context": {
                "ball_context_label": ball_context_label,
                "ball_track_confidence": round(avg_conf, 4),
                "coverage_ratio": round(coverage, 4),
                "ball_motion_intensity": round(motion_intensity, 4),
                "ball_motion_direction_consistency": round(primary_conf * 0.7, 4),
            },
            "ball_positions": event_positions,
            "upgraded": True,
            "source": "fi_10_upgraded",
        })

    return {
        "event_contexts": event_contexts,
        "summary": {"total_events": len(event_contexts),
            "primary_track_confidence": round(primary_conf, 4),
            "primary_track_label": primary_label,
            "upgraded": True},
        "blockers": [],
    }
