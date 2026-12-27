import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.caption_copy import generate_caption_candidates, select_caption_copy
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_synthetic_video(path: Path, *, moving: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (640, 360))
    for idx in range(18):
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame[:, :] = (40, 100, 40)
        x = 90 + (idx * 15) if moving else 260
        cv2.rectangle(frame, (x, 100), (x + 100, 240), (240, 240, 240), -1)
        cv2.circle(frame, (min(620, x + 50), 180), 24, (0, 200, 255), -1)
        writer.write(frame)
    writer.release()


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_smart_crop=True,
        crop_smoothing_factor=0.2,
        crop_motion_weight=0.9,
        crop_center_bias=0.05,
        smart_crop_motion_threshold=1.0,
        non_goal_caption_enabled=True,
        non_goal_caption_preset="brown_white_brown",
        non_goal_caption_tone_style_mode="hype",
        non_goal_copy_aggressiveness="high",
    )


def test_non_goal_caption_copy_generation() -> None:
    cfg = _cfg()
    save_product = {
        "product_type": "save_candidate_clip",
        "file_used": "input/Sporting.mp4",
    }
    near_miss_product = {
        "product_type": "near_miss_candidate_clip",
        "file_used": "input/Sporting.mp4",
    }

    save_candidates = generate_caption_candidates(save_product, config=cfg)
    near_miss_candidates = generate_caption_candidates(near_miss_product, config=cfg)
    save_selected = select_caption_copy(save_product, config=cfg, render_options={"caption_preset": "brown_white_brown"})
    near_miss_selected = select_caption_copy(near_miss_product, config=cfg, render_options={"caption_preset": "brown_white_brown"})

    assert any("SAVE" in " ".join(item["lines"]) or "STOP" in " ".join(item["lines"]) for item in save_candidates)
    assert any("SO CLOSE" in " ".join(item["lines"]) or "JUST WIDE" in " ".join(item["lines"]) for item in near_miss_candidates)
    assert save_selected["selected_template_id"] in {"save_candidate_denied", "save_candidate_big_stop", "save_candidate_kept_out"}
    assert near_miss_selected["selected_template_id"] in {"near_miss_so_close", "near_miss_inches"}


def test_non_goal_caption_render_and_summary_writing() -> None:
    root = Path("temp_batch41_non_goal_captions")
    if root.exists():
        shutil.rmtree(root)
    clip_path = root / "source.mp4"
    _make_synthetic_video(clip_path)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    save_metadata = orchestrator._export_non_goal_candidate(
        job_dir=root,
        asset_path=str(clip_path),
        candidate={
            "event_index": 0,
            "event_type": "save_candidate",
            "start_time": 0.0,
            "end_time": 1.0,
            "ranking_order": 1,
            "ranking_score": 0.91,
            "raw_confidence_score": 0.91,
            "confidence_tier": "high_confidence",
        },
    )
    near_miss_metadata = orchestrator._export_non_goal_candidate(
        job_dir=root,
        asset_path=str(clip_path),
        candidate={
            "event_index": 1,
            "event_type": "near_miss_candidate",
            "start_time": 0.2,
            "end_time": 1.2,
            "ranking_order": 2,
            "ranking_score": 0.82,
            "raw_confidence_score": 0.82,
            "confidence_tier": "high_confidence",
        },
    )

    render_summary = {
        "assets_tested": [str(clip_path)],
        "candidates_rendered": [save_metadata, near_miss_metadata],
    }
    caption_summary = orchestrator._run_non_goal_caption_render_summary(
        job_dir=root,
        non_goal_render_summary=render_summary,
    )
    merged_summary = orchestrator._merge_non_goal_caption_summary(
        job_dir=root,
        non_goal_render_summary=render_summary,
        non_goal_caption_render_summary=caption_summary,
    )

    outputs = caption_summary["captioned_non_goal_outputs"]
    assert len(outputs) == 2
    assert all(item["caption_preset_used"] == "brown_white_brown" for item in outputs)
    assert all(item["output_path"].endswith("_9x16_captioned.mp4") for item in outputs if item.get("output_path"))
    assert all(item["video_profile"]["is_strict_9_16"] is True for item in outputs if item.get("video_profile"))
    assert merged_summary["candidates_rendered"][0]["selected_caption_copy"]
    assert merged_summary["candidates_rendered"][0]["captioned_output_path"].endswith("_9x16_captioned.mp4")

    saved_caption = json.loads((root / "non_goal_caption_render_summary.json").read_text(encoding="utf-8"))
    saved_render = json.loads((root / "non_goal_render_summary.json").read_text(encoding="utf-8"))
    assert saved_caption["captioned_non_goal_outputs"][0]["trust_class"] == "non_goal_candidate"
    assert saved_render["candidates_rendered"][0]["caption_preset_used"] == "brown_white_brown"
    assert saved_render["non_goal_captioned_output_count"] == 2


if __name__ == "__main__":
    test_non_goal_caption_copy_generation()
    test_non_goal_caption_render_and_summary_writing()
    print("PASS: test_batch41_non_goal_captions")
