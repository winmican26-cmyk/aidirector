import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.caption_copy import generate_caption_candidates
from football_pipeline.config import PipelineConfig
from football_pipeline.non_goal_micro_localization import (
    generate_non_goal_micro_windows,
    localize_non_goal_micro_window,
)
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_synthetic_video(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (640, 360))
    for idx in range(96):
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame[:, :] = (30, 90, 30)
        if 24 <= idx <= 54:
            x = 120 + ((idx - 24) * 10)
            cv2.rectangle(frame, (x, 90), (x + 90, 250), (245, 245, 245), -1)
            cv2.circle(frame, (min(620, x + 40), 180), 20, (0, 220, 255), -1)
        else:
            cv2.rectangle(frame, (250, 110), (320, 230), (90, 90, 90), -1)
        writer.write(frame)
    writer.release()


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_non_goal_event_detection=True,
        enable_smart_crop=True,
        max_non_goal_outputs=1,
        non_goal_min_render_threshold=0.7,
        non_goal_use_type_specific_thresholds=True,
        near_miss_candidate_min_render_threshold=0.78,
        non_goal_micro_window_sizes=[3.0, 4.0, 5.0],
        non_goal_micro_window_step_seconds=1.0,
        non_goal_micro_localization_shot_change_weight=0.34,
        non_goal_micro_localization_audio_weight=0.24,
        non_goal_micro_localization_motion_weight=0.20,
        non_goal_micro_localization_replay_weight=0.08,
        non_goal_micro_localization_proximity_weight=0.14,
        non_goal_micro_localization_preferred_max_clip_length=5.0,
        non_goal_micro_localization_proximity_scale_seconds=2.5,
        crop_smoothing_factor=0.2,
        crop_motion_weight=0.9,
        crop_center_bias=0.05,
        smart_crop_motion_threshold=1.0,
        non_goal_caption_enabled=True,
        non_goal_caption_preset="brown_white_brown",
    )


def _candidate() -> dict:
    return {
        "asset": "input/Sporting.mp4",
        "event_index": 0,
        "event_type": "near_miss_candidate",
        "assigned_label": "near_miss_candidate",
        "start_time": 0.0,
        "end_time": 8.0,
        "center_time": 4.0,
        "raw_score": 0.88,
        "raw_confidence_score": 0.88,
        "confidence_tier": "high_confidence",
        "label_rationale": "near_miss rationale",
        "label_scores": {
            "save_candidate_score": 0.42,
            "near_miss_candidate_score": 0.81,
            "blocked_shot_candidate_score": 0.58,
        },
        "label_margin": 0.23,
        "label_ambiguous": False,
        "ambiguity_state": "clear",
        "evidence_breakdown": {
            "audio_peak_score": 0.9,
            "motion_spike_score": 0.78,
            "shot_change_score": 0.86,
            "replay_like_support_score": 0.42,
        },
        "event_evidence_card": {"trust_class": "non_goal_candidate"},
    }


def _audio_signals():
    return [
        type("Signal", (), {"t": 1.0, "zscore": 0.8})(),
        type("Signal", (), {"t": 3.0, "zscore": 2.0})(),
        type("Signal", (), {"t": 4.0, "zscore": 2.2})(),
        type("Signal", (), {"t": 6.5, "zscore": 0.9})(),
    ]


def test_micro_window_generation_and_localized_winner() -> None:
    cfg = _cfg()
    windows = generate_non_goal_micro_windows(_candidate(), config=cfg)
    assert windows[0] == {
        "micro_window_index": 0,
        "start_time": 0.0,
        "end_time": 3.0,
        "window_duration_seconds": 3.0,
    }
    assert windows[-1]["window_duration_seconds"] <= 5.0

    root = Path("temp_batch45_non_goal_micro")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path)

    overrides = {
        (2.0, 5.0): {
            "audio_peak_score": 1.0,
            "audio_peak_zscore": 2.4,
            "shot_change_score": 0.95,
            "shot_change_density": 0.7,
            "motion_concentration_score": 0.92,
            "motion_intensity": 7.1,
        },
        (3.0, 6.0): {
            "audio_peak_score": 0.88,
            "audio_peak_zscore": 2.0,
            "shot_change_score": 0.82,
            "shot_change_density": 0.55,
            "motion_concentration_score": 0.8,
            "motion_intensity": 6.6,
        },
    }
    first = localize_non_goal_micro_window(
        video_path=str(clip_path),
        candidate=_candidate(),
        config=cfg,
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=overrides,
    )
    second = localize_non_goal_micro_window(
        video_path=str(clip_path),
        candidate=_candidate(),
        config=cfg,
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=overrides,
    )
    assert first["winning_micro_window"]["start_time"] == second["winning_micro_window"]["start_time"]
    assert first["winning_micro_window"]["end_time"] == second["winning_micro_window"]["end_time"]
    assert first["final_render_window"]["duration_seconds"] < 8.0


def test_summary_writing_and_final_clip_shortening() -> None:
    root = Path("temp_batch45_non_goal_micro")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_non_goal_render_summary(
        job_dir=root,
        cross_asset_summary={"assets_tested": [str(clip_path)]},
        non_goal_event_summary={
            "asset_summaries": [
                {
                    "asset_used": str(clip_path),
                    "candidate_events_found": [_candidate()],
                    "blockers": [],
                }
            ]
        },
    )

    rendered = summary["candidates_rendered"][0]
    assert rendered["duration_seconds"] < 8.0
    assert rendered["localized_non_goal_window_used"]["duration_seconds"] < 8.0

    micro_summary = json.loads((root / "non_goal_micro_localization_summary.json").read_text(encoding="utf-8"))
    render_summary = json.loads((root / "non_goal_render_summary.json").read_text(encoding="utf-8"))
    assert micro_summary["localized_non_goal_candidates"][0]["winning_micro_window"]["window_duration_seconds"] < 8.0
    assert render_summary["candidates_considered"][0]["localized_non_goal_window_used"]["duration_seconds"] < 8.0

    candidates = generate_caption_candidates(rendered, config=_cfg())
    assert candidates[0]["localized_window_used"]["duration_seconds"] < 8.0


if __name__ == "__main__":
    test_micro_window_generation_and_localized_winner()
    test_summary_writing_and_final_clip_shortening()
    print("PASS: test_batch45_non_goal_micro_localization")
