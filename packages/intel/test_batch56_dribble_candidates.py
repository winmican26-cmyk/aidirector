import json
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_progression_clip(path: Path, frames: int = 96) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for idx in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = (24, 92, 24)
        x = min(280, 20 + idx * 3)
        cv2.rectangle(frame, (x, 260), (x + 40, 360), (220, 220, 220), -1)
        cv2.rectangle(frame, (x + 18, 220), (x + 28, 260), (30, 30, 30), -1)
        writer.write(frame)
    writer.release()


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "enable_dribble_candidate_detection": True,
        "dribble_candidate_window_sizes": [4.0],
        "dribble_candidate_step_seconds": 2.0,
        "dribble_sustained_motion_threshold": 2.0,
        "dribble_sustained_motion_threshold_score": 0.2,
        "dribble_sustained_motion_weight": 0.35,
        "dribble_directional_continuity_weight": 0.25,
        "dribble_low_cut_density_weight": 0.20,
        "dribble_attack_phase_weight": 0.15,
        "dribble_audio_support_weight": 0.05,
        "max_dribble_outputs": 1,
        "dribble_candidate_score_threshold": 0.35,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_dribble_candidates_are_generated_and_separated() -> None:
    root = Path("temp_batch56_dribble_candidates")
    if root.exists():
        for child in sorted(root.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        root.rmdir()
    root.mkdir(parents=True, exist_ok=True)

    asset = root / "source.mp4"
    _make_progression_clip(asset)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    cross_asset_summary = {
        "assets_tested": [str(asset)],
        "asset_results": [{"asset_path": str(asset)}],
    }
    summary = orchestrator._run_dribble_event_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
    )

    saved = json.loads((root / "dribble_event_summary.json").read_text(encoding="utf-8"))
    assert saved["trust_class"] == "dribble_candidate"
    assert len(saved["dribble_candidates"]) >= 1
    candidate = saved["dribble_candidates"][0]
    assert candidate["assigned_label"] == "dribble_candidate"
    assert candidate["score_breakdown"]["sustained_motion_score"] >= 0.2
    assert "sustained motion" in candidate["rationale"]
    rendered = saved["dribble_outputs_rendered"][0]
    assert rendered["trust_class"] == "dribble_candidate"
    assert "dribble_candidate_outputs" in rendered["exported_path"]
    assert rendered["product_type"] == "dribble_candidate_clip"
    assert rendered["selected_caption_copy"] is not None
    assert Path(rendered["captioned_output_path"]).exists()


if __name__ == "__main__":
    test_dribble_candidates_are_generated_and_separated()
    print("PASS: test_batch56_dribble_candidates")
