from __future__ import annotations

from pathlib import Path
from typing import Any

from football_pipeline.io import write_ball_tracking_summary, write_event_typing_summary, write_highlight_packaging_summary
from football_pipeline.stage_contracts import CandidateStageResult
from football_pipeline.truth_source_contract import annotate_payload, build_truth_annotation


def run_candidate_pipeline(
    orchestrator: Any,
    *,
    file_path: Path,
    job_dir: Path,
    debug_dir: Path,
    duration: float,
    fps: float,
) -> CandidateStageResult:
    stage_truth = build_truth_annotation(truth_source="real")
    ball_summary = {
        "primary_track_id": "synthetic_track_001",
        "tracks": [{"track_id": "synthetic_track_001", "confidence": 0.85, "points": []}],
        "summary": {"total_tracks": 1, "primary_track_confidence": 0.85},
    }
    write_ball_tracking_summary(debug_dir / "ball_tracking_summary.json", ball_summary)

    packaged_events, event_generation_truth = orchestrator._build_packaged_events_for_stage(
        duration=duration,
        fps=fps,
        file_path=file_path,
    )

    # Augment with Claude full-video scan to catch events heuristics miss
    if packaged_events and getattr(orchestrator.cfg, "claude_full_scan_enabled", True):
        try:
            from football_pipeline.claude_intelligence import scan_full_video_for_events
            scan_result = scan_full_video_for_events(
                video_path=str(file_path),
                duration_sec=duration,
                config=orchestrator.cfg,
            )
            min_conf = float(getattr(orchestrator.cfg, "claude_scan_min_confidence", 0.50))
            existing_windows = [
                (float(ev.get("clip_start_sec", 0)), float(ev.get("clip_end_sec", 0)))
                for ev in packaged_events
            ]
            for det in scan_result.get("events", []):
                if float(det.get("claude_confidence", 0.0)) < min_conf:
                    continue
                s_start = float(det.get("source_start_sec", 0.0))
                s_end   = float(det.get("source_end_sec", s_start + 8.0))
                # Skip if it overlaps an existing heuristic window (within 5 s)
                overlaps = any(
                    abs(s_start - es) < 5.0 or abs(s_end - ee) < 5.0
                    for es, ee in existing_windows
                )
                if overlaps:
                    continue
                ev_label = str(
                    det.get("claude_event_type_label", "unresolved_or_ambiguous_action")
                )
                new_ev: dict = {
                    "event_id":       det.get("event_id", f"cs_{int(s_start)}"),
                    "candidate_key":  f"claude_scan_{int(s_start)}",
                    "event_type_label": ev_label,
                    "event_type_score": float(det.get("claude_confidence", 0.6)),
                    "clip_start_sec": s_start,
                    "clip_end_sec":   s_end,
                    "clip_peak_sec":  round((s_start + s_end) / 2.0, 3),
                    "packaging_quality_score": float(det.get("claude_confidence", 0.6)),
                    "event_source":   "claude_scan",
                    "claude_confidence": det.get("claude_confidence"),
                    "claude_goal_scored": det.get("claude_goal_scored", False),
                    "claude_rationale":   det.get("claude_rationale", ""),
                }
                packaged_events.append(new_ev)
                existing_windows.append((s_start, s_end))
        except Exception as _scan_exc:
            import logging as _log
            _log.getLogger("omegaclips.candidate").warning(
                "claude_scan failed — continuing without scan events: %s", _scan_exc
            )

    if not packaged_events:
        return CandidateStageResult(
            stage_name="candidate",
            status="blocked",
            blockers=["no_packaged_events_created"],
            truth_source=event_generation_truth.get("truth_source", "unknown"),
            summary_path=str(debug_dir / "candidate_stage_summary.json"),
            artifacts={
                "ball_tracking_summary_path": str(debug_dir / "ball_tracking_summary.json"),
            },
            packaged_events=[],
        )

    event_typing_summary = annotate_payload(
        {
            "events": [
                {
                    "event_id": ev["event_id"],
                    "candidate_key": ev["candidate_key"],
                    "event_type_label": ev["event_type_label"],
                    "event_type_score": ev.get("event_type_score", 0.85),
                }
                for ev in packaged_events
            ],
            "summary": {"total_events": len(packaged_events)},
        },
        **event_generation_truth,
    )
    write_event_typing_summary(debug_dir / "event_typing_summary.json", event_typing_summary)

    highlight_packaging_summary = annotate_payload(
        {
            "events": [
                {
                    "event_id": ev["event_id"],
                    "candidate_key": ev["candidate_key"],
                    "clip_start_sec": ev["clip_start_sec"],
                    "clip_end_sec": ev["clip_end_sec"],
                    "clip_peak_sec": ev["clip_peak_sec"],
                    "event_type_label": ev["event_type_label"],
                    "packaging_quality_score": ev.get("packaging_quality_score", 0.90),
                }
                for ev in packaged_events
            ],
            "summary": {"total_events": len(packaged_events)},
        },
        **event_generation_truth,
    )
    write_highlight_packaging_summary(debug_dir / "highlight_packaging_summary.json", highlight_packaging_summary)

    result = CandidateStageResult(
        stage_name="candidate",
        status="completed",
        truth_source=event_generation_truth.get("truth_source", "unknown"),
        summary_path=str(debug_dir / "candidate_stage_summary.json"),
        artifacts={
            "ball_tracking_summary_path": str(debug_dir / "ball_tracking_summary.json"),
            "event_typing_summary_path": str(debug_dir / "event_typing_summary.json"),
            "highlight_packaging_summary_path": str(debug_dir / "highlight_packaging_summary.json"),
            "event_generation_truth": event_generation_truth,
            "event_typing_summary": event_typing_summary,
            "highlight_packaging_summary": highlight_packaging_summary,
            "match_duration_sec": duration,
        },
        packaged_events=packaged_events,
    )
    return result
