from __future__ import annotations

from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.highlight_recovery import HighlightRecoveryScorer
from football_pipeline.io import write_json


MATCHES = [
    {
        "name": "SPORTING",
        "path": r"c:\Users\mican\Documents\OmegaClips\input\Sporting.mp4",
        "expected_times": [],
    },
    {
        "name": "BOU_MUN",
        "path": r"C:\Users\mican\Downloads\AFC Bournemouth vs Manchester United.mp4",
        "expected_times": [215.0],
    },
    {
        "name": "EVE_CHE",
        "path": r"C:\Users\mican\Downloads\Everton_v_Chelsea_PRE.mp4",
        "expected_times": [],
    },
    {
        "name": "ARS_LEV",
        "path": r"C:\Users\mican\Downloads\Arsenal_vs_Bayer_Leverkusen__Ext.mp4",
        "expected_times": [],
    },
    {
        "name": "REAL_CITY",
        "path": r"C:\Users\mican\Downloads\real_city.mp4",
        "expected_times": [],
    },
]

MATCH2_AUDIT_TIMESTAMPS = [float(ts) for ts in range(201, 230, 2)]


def event_to_dict(event) -> dict:
    return {
        "event_type": event.event_type,
        "t_start": event.t_start,
        "t_peak": event.t_peak,
        "t_end": event.t_end,
        "score": event.score,
        "reasons": event.reasons,
        "evidence": event.evidence,
        "warnings": event.warnings,
    }


def find_point(points: list[dict], timestamp: float) -> dict | None:
    for point in points:
        if abs(point["t"] - timestamp) < 0.51:
            return point
    return None


def matching_event_indices(events, expected_times: list[float], tolerance: float) -> set[int]:
    matched = set()
    for expected in expected_times:
        best_idx = None
        best_distance = float("inf")
        for idx, event in enumerate(events):
            if idx in matched:
                continue
            covers_expected = event.t_start <= expected <= event.t_end
            distance = abs(event.t_peak - expected)
            if covers_expected or distance <= tolerance:
                if distance < best_distance:
                    best_distance = distance
                    best_idx = idx
        if best_idx is not None:
            matched.add(best_idx)
    return matched


def build_match2_audit(points: list[dict], events: list, tolerance: float) -> list[dict]:
    audit = []
    for timestamp in MATCH2_AUDIT_TIMESTAMPS:
        point = find_point(points, timestamp)
        overlapping = [
            {
                "event_type": event.event_type,
                "t_start": event.t_start,
                "t_peak": event.t_peak,
                "t_end": event.t_end,
                "score": event.score,
            }
            for event in events
            if event.t_start <= timestamp <= event.t_end
        ]
        if point is None:
            audit.append(
                {
                    "timestamp": timestamp,
                    "scene_cut_activity": None,
                    "replay_burst_evidence": None,
                    "audio_spike_value": None,
                    "candidate_windows": overlapping,
                    "selected": False,
                    "rejected": True,
                    "rejection_reason": "timestamp_not_sampled",
                }
            )
            continue

        audit.append(
            {
                "timestamp": timestamp,
                "scene_cut_activity": {
                    "frame_diff": point["frame_diff"],
                    "hist_diff": point["hist_diff"],
                    "edge_diff": point["edge_diff"],
                    "frame_diff_z": point["frame_diff_z"],
                    "hist_diff_z": point["hist_diff_z"],
                    "edge_diff_z": point["edge_diff_z"],
                    "scene_cut_score": point["scene_cut_score"],
                    "scene_cut_active": point["scene_cut_active"],
                },
                "replay_burst_evidence": {
                    "cluster_id": point["replay_burst_cluster_id"],
                    "hits": point["replay_burst_hits"],
                    "density": point["replay_burst_density"],
                    "active": point["replay_burst_active"],
                },
                "audio_spike_value": point["audio_zscore"],
                "candidate_windows": overlapping,
                "selected": bool(overlapping),
                "rejected": not bool(overlapping),
                "rejection_reason": None if overlapping else point["rejection_reason"],
            }
        )
    return audit


def main() -> None:
    cfg = PipelineConfig()
    scorer = HighlightRecoveryScorer(cfg)

    output_dir = Path("artifacts/non_scoreboard_recovery/benchmark")
    output_dir.mkdir(parents=True, exist_ok=True)

    suite_results = []
    match2_audit = []

    for idx, match in enumerate(MATCHES):
        path = match["path"]
        if not Path(path).exists():
            continue

        events, points = scorer.analyze_video(path)
        matched = matching_event_indices(events, match["expected_times"], cfg.expected_match_tolerance_seconds)

        result = {
            "video_path": path,
            "candidate_count": len(events),
            "matched_window_count": len(matched),
            "false_positive_count": len(events) - len(matched),
            "expected_times": match["expected_times"],
            "events": [event_to_dict(event) for event in events],
        }
        suite_results.append(result)

        report_path = output_dir / f"highlight_report_{idx:03d}_{Path(path).stem}.json"
        write_json(report_path, result)

        if match["name"] == "BOU_MUN":
            match2_audit = build_match2_audit(points, events, cfg.expected_match_tolerance_seconds)

    suite_summary = {
        "suite_totals": {
            "candidate_count": sum(item["candidate_count"] for item in suite_results),
            "matched_window_count": sum(item["matched_window_count"] for item in suite_results),
            "false_positive_count": sum(item["false_positive_count"] for item in suite_results),
        },
        "individual_results": suite_results,
    }

    write_json(output_dir / "highlight_recovery_summary.json", suite_summary)
    write_json("match2_non_scoreboard_audit.json", match2_audit)

    print(output_dir / "highlight_recovery_summary.json")
    print(Path("match2_non_scoreboard_audit.json").resolve())


if __name__ == "__main__":
    main()
