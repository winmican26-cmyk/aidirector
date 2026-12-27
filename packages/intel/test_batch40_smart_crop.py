import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.io import probe_video_profile
from football_pipeline.orchestrator import FootballPipelineOrchestrator
from football_pipeline.smart_crop import analyze_smart_crop_path, export_smart_cropped_clip


def _make_synthetic_video(path: Path, *, moving: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (640, 360))
    for idx in range(18):
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        gradient = np.linspace(20, 180, 640, dtype=np.uint8)
        frame[:, :, 0] = gradient
        frame[:, :, 1] = 60
        frame[:, :, 2] = np.flip(gradient)
        x = 80 + (idx * 18) if moving else 260
        cv2.rectangle(frame, (x, 90), (x + 90, 250), (240, 240, 240), -1)
        cv2.circle(frame, (min(620, x + 30), 180), 26, (20, 220, 40), -1)
        writer.write(frame)
    writer.release()


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_smart_crop=True,
        crop_smoothing_factor=0.2,
        crop_motion_weight=0.9,
        crop_center_bias=0.05,
        smart_crop_motion_threshold=1.0,
    )


def test_strict_9x16_and_deterministic_export() -> None:
    root = Path("temp_batch40_smart_crop")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "moving_source.mp4"
    output_path = root / "moving_cropped.mp4"
    _make_synthetic_video(clip_path, moving=True)

    cfg = _cfg()
    first = analyze_smart_crop_path(clip_path, config=cfg)
    second = analyze_smart_crop_path(clip_path, config=cfg)
    assert [item["crop_box"] for item in first["focus_path"]] == [item["crop_box"] for item in second["focus_path"]]

    export_smart_cropped_clip(clip_path, output_path, crop_analysis=first, config=cfg)
    profile = probe_video_profile(output_path)
    assert profile["width"] == 1080
    assert profile["height"] == 1920
    assert profile["is_strict_9_16"] is True


def test_crop_follows_motion_without_black_bars() -> None:
    root = Path("temp_batch40_smart_crop")
    clip_path = root / "moving_source.mp4"
    output_path = root / "moving_cropped.mp4"
    cfg = _cfg()

    analysis = analyze_smart_crop_path(clip_path, config=cfg)
    summary = analysis["crop_path_summary"]
    assert summary["dynamic_range_pixels"] > 25.0
    assert summary["motion_guided_frames"] > 0

    export_smart_cropped_clip(clip_path, output_path, crop_analysis=analysis, config=cfg)
    cap = cv2.VideoCapture(str(output_path))
    ok, frame = cap.read()
    cap.release()
    assert ok and frame is not None
    assert frame.shape[1] == 1080
    assert frame.shape[0] == 1920
    assert float(frame[:, 0:12].mean()) > 5.0
    assert float(frame[:, -12:].mean()) > 5.0


def test_non_goal_export_uses_smart_crop() -> None:
    root = Path("temp_batch40_non_goal")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path, moving=True)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    metadata = orchestrator._export_non_goal_candidate(
        job_dir=root,
        asset_path=str(clip_path),
        candidate={
            "event_index": 0,
            "event_type": "save_candidate",
            "start_time": 0.0,
            "end_time": 1.0,
            "ranking_order": 1,
            "ranking_score": 0.92,
            "raw_confidence_score": 0.92,
            "confidence_tier": "high_confidence",
        },
    )

    assert metadata["shorts_formatting"]["smart_crop_applied"] is True
    assert metadata["video_profile"]["is_strict_9_16"] is True
    assert "non_goal_candidate_outputs" in str(metadata["exported_path"])


def test_final_delivery_summary_reports_crop_application() -> None:
    root = Path("temp_batch40_delivery")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    source_path = root / "source.mp4"
    cropped_path = root / "localized_action_clip_9x16_captioned.mp4"
    _make_synthetic_video(source_path, moving=True)

    cfg = _cfg()
    analysis = analyze_smart_crop_path(source_path, config=cfg)
    export_smart_cropped_clip(source_path, cropped_path, crop_analysis=analysis, config=cfg)

    job_dir = root / "job"
    debug_dir = job_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    (debug_dir / "final_render_manifest.json").write_text("{}", encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    manifest = {
        "file_used": str(source_path),
        "confirmed_score_change_used": {"previous_score": "0-0", "new_score": "1-0"},
        "selected_render_options": {"caption_preset": "white_green_white"},
        "localized_action_clip_selected": {"duration_seconds": 1.0},
        "caption_preset_used": "white_green_white",
        "caption_copy_selected": {
            "localized_action_clip": {"selected_caption_copy": ["TEST"], "copy_selection_rationale": "test"}
        },
        "outputs": {
            "localized_action_clip_9x16_captioned": str(cropped_path),
        },
        "smart_crop_outputs": {
            "localized_action_clip": {
                "output_path": str(cropped_path),
                "crop_mode_used": analysis["crop_mode_used"],
                "focus_window_used": analysis["focus_window_used"],
                "output_dimensions": analysis["output_dimensions"],
                "crop_path_summary": analysis["crop_path_summary"],
            }
        },
        "shorts_formatting": {
            "smart_crop_enabled": True,
            "target_output_dimensions": [1080, 1920],
            "target_aspect_ratio": "9:16",
        },
        "blockers": {},
    }

    summary = orchestrator._run_final_delivery_packaging(
        job_dir=job_dir,
        debug_dir=debug_dir,
        final_render_manifest=manifest,
    )
    saved = json.loads((job_dir / cfg.final_delivery_dir_name / "final_delivery_summary.json").read_text(encoding="utf-8"))
    assert summary["final_user_facing_outputs"][0]["smart_crop_applied"] is True
    assert saved["shorts_formatting"]["target_aspect_ratio"] == "9:16"
    assert saved["final_user_facing_outputs"][0]["shorts_formatting"]["video_profile"]["is_strict_9_16"] is True


if __name__ == "__main__":
    test_strict_9x16_and_deterministic_export()
    test_crop_follows_motion_without_black_bars()
    test_non_goal_export_uses_smart_crop()
    test_final_delivery_summary_reports_crop_application()
    print("PASS: test_batch40_smart_crop")
