import json
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_smart_crop_report
from football_pipeline.smart_crop import (
    _crop_frame_to_vertical,
    analyze_smart_crop_path,
    build_smart_crop_report,
)


def _make_synthetic_video(path: Path, *, moving: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for idx in range(12):
        frame = np.zeros((180, 320, 3), dtype=np.uint8)
        if moving:
            x = 40 + (idx * 12)
        else:
            x = 130
        cv2.rectangle(frame, (x, 60), (x + 40, 120), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()


def test_crop_path_generation() -> None:
    clip_path = Path("temp_batch21_smart_crop") / "moving.mp4"
    _make_synthetic_video(clip_path, moving=True)
    cfg = PipelineConfig(
        smart_crop_target_width=1080,
        smart_crop_target_height=1920,
        smart_crop_motion_threshold=1.0,
        smart_crop_motion_focus_weight=1.0,
        crop_smoothing=0.2,
    )
    analysis = analyze_smart_crop_path(clip_path, config=cfg)
    assert analysis["crop_mode_used"] == "motion_guided"
    summary = analysis["crop_path_summary"]
    assert summary["max_center_x"] > summary["min_center_x"]
    assert summary["motion_guided_frames"] > 0


def test_fallback_behavior() -> None:
    clip_path = Path("temp_batch21_smart_crop") / "static.mp4"
    _make_synthetic_video(clip_path, moving=False)
    cfg = PipelineConfig(
        smart_crop_motion_threshold=100.0,
        smart_crop_fallback_to_center=True,
    )
    analysis = analyze_smart_crop_path(clip_path, config=cfg)
    assert analysis["crop_mode_used"] == "fallback_center"
    assert analysis["fallback_used"] is True


def test_9x16_output_sizing_and_report() -> None:
    cfg = PipelineConfig(
        smart_crop_target_width=1080,
        smart_crop_target_height=1920,
    )
    frame = np.zeros((180, 320, 3), dtype=np.uint8)
    crop_box = [110, 0, 211, 180]
    cropped = _crop_frame_to_vertical(frame, crop_box=crop_box, config=cfg)
    assert cropped.shape[1] == 1080
    assert cropped.shape[0] == 1920

    report = build_smart_crop_report(
        file_used="input/Sporting.mp4",
        crop_results=[
            {
                "clip_product_used": {"product_type": "localized_action_clip"},
                "crop_mode_used": "motion_guided",
                "output_dimensions": [1080, 1920],
                "crop_path_summary": {"frame_count": 12},
                "fallback_used": False,
                "output_path": "workspace/out.mp4",
                "audio_mode": "video_only_fallback",
                "blocker": None,
            }
        ],
    )
    out_dir = Path("temp_batch21_smart_crop")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "smart_crop_report.json"
    write_smart_crop_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["cropped_products"][0]["crop_mode_used"] == "motion_guided"


if __name__ == "__main__":
    test_crop_path_generation()
    test_fallback_behavior()
    test_9x16_output_sizing_and_report()
    print("PASS: test_batch21_smart_crop")
