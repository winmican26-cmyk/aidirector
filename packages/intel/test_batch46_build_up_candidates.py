import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.build_up_events import (
    generate_build_up_candidate_windows,
    select_build_up_candidate,
)
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_synthetic_video(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (640, 360))
    for idx in range(144):
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame[:, :] = (25, 85, 25)
        if 54 <= idx <= 96:
            x = 80 + ((idx - 54) * 6)
            cv2.rectangle(frame, (x, 110), (x + 110, 250), (245, 245, 245), -1)
            cv2.circle(frame, (min(620, x + 80), 180), 20, (0, 220, 255), -1)
        elif 102 <= idx <= 120:
            x = 280 + ((idx - 102) * 8)
            cv2.rectangle(frame, (x, 100), (x + 90, 240), (230, 230, 230), -1)
        else:
            cv2.rectangle(frame, (260, 110), (320, 220), (80, 80, 80), -1)
        writer.write(frame)
    writer.release()


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_build_up_candidate_detection=True,
        build_up_search_back_window_seconds=8.0,
        build_up_candidate_window_sizes=[3.0, 4.0, 5.0],
        build_up_candidate_step_seconds=1.0,
        build_up_motion_weight=0.28,
        build_up_shot_change_weight=0.24,
        build_up_proximity_weight=0.22,
        build_up_event_structure_weight=0.16,
        build_up_audio_weight=0.10,
        build_up_include_non_goal_events=True,
        max_build_up_outputs=2,
        crop_smoothing_factor=0.2,
        crop_motion_weight=0.9,
        crop_center_bias=0.05,
        smart_crop_motion_threshold=1.0,
        non_goal_caption_enabled=True,
        non_goal_caption_preset="brown_white_brown",
    )


def _audio_signals():
    return [
        type("Signal", (), {"t": 4.0, "zscore": 0.8})(),
        type("Signal", (), {"t": 6.0, "zscore": 1.5})(),
        type("Signal", (), {"t": 8.0, "zscore": 1.9})(),
        type("Signal", (), {"t": 9.0, "zscore": 1.7})(),
    ]


def test_backward_search_generation_and_deterministic_scoring() -> None:
    cfg = _cfg()
    windows = generate_build_up_candidate_windows(downstream_event_start=10.0, config=cfg)
    assert windows[0] == {
        "candidate_window_index": 0,
        "start_time": 2.0,
        "end_time": 5.0,
        "window_duration_seconds": 3.0,
        "gap_to_downstream_seconds": 5.0,
    }

    root = Path("temp_batch46_build_up")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path)

    overrides = {
        (5.0, 9.0): {
            "audio_peak_score": 0.95,
            "audio_peak_zscore": 2.2,
            "shot_change_score": 0.9,
            "shot_change_density": 0.6,
        },
        (6.0, 10.0): {
            "audio_peak_score": 0.88,
            "audio_peak_zscore": 1.9,
            "shot_change_score": 0.82,
            "shot_change_density": 0.5,
        },
    }
    downstream = {
        "asset": str(clip_path),
        "downstream_event_type": "goal_event",
        "event_index": 0,
        "start_time": 10.0,
        "end_time": 14.0,
    }
    first = select_build_up_candidate(
        video_path=str(clip_path),
        downstream_event=downstream,
        config=cfg,
        audio_signals=_audio_signals(),
        visual_signal_overrides=overrides,
    )
    second = select_build_up_candidate(
        video_path=str(clip_path),
        downstream_event=downstream,
        config=cfg,
        audio_signals=_audio_signals(),
        visual_signal_overrides=overrides,
    )
    assert first["winning_build_up_candidate"]["start_time"] == second["winning_build_up_candidate"]["start_time"]
    assert first["winning_build_up_candidate"]["end_time"] == second["winning_build_up_candidate"]["end_time"]


def test_summary_writing_output_naming_and_separation() -> None:
    root = Path("temp_batch46_build_up")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path)

    match_summary_path = root / "match_render_summary.json"
    match_summary_path.write_text(
        json.dumps(
            {
                "processed_events": [
                    {
                        "event_index": 0,
                        "final_render_status": "rendered",
                        "confirmed_score_change_used": {"previous_score": "0-0", "new_score": "1-0"},
                        "event_evidence_card": {
                            "action_evidence_summary": {
                                "start_time": 10.0,
                                "end_time": 14.0,
                            }
                        },
                    }
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_build_up_event_summary(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": [str(clip_path)],
            "asset_results": [
                {
                    "asset_path": str(clip_path),
                    "match_render_summary_path": str(match_summary_path),
                }
            ],
        },
        non_goal_render_summary={
            "candidates_rendered": [
                {
                    "asset": str(clip_path),
                    "event_index": 1,
                    "event_type": "near_miss_candidate",
                    "start_time": 9.0,
                    "end_time": 12.0,
                }
            ]
        },
    )

    saved = json.loads((root / "build_up_event_summary.json").read_text(encoding="utf-8"))
    assert len(summary["build_up_candidates"]) >= 1
    assert saved["build_up_candidates"][0]["trust_class"] == "build_up_candidate"
    rendered = saved["build_up_outputs_rendered"][0]
    assert "build_up_candidate_outputs" in rendered["captioned_output_path"]
    assert Path(rendered["captioned_output_path"]).exists()
    assert Path(rendered["metadata_path"]).name.startswith("build_up_candidate__")
    assert rendered["trust_class"] == "build_up_candidate"


if __name__ == "__main__":
    test_backward_search_generation_and_deterministic_scoring()
    test_summary_writing_output_naming_and_separation()
    print("PASS: test_batch46_build_up_candidates")
