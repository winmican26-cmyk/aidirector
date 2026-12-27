import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_progression_clip(path: Path, frames: int = 120) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for idx in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = (24, 92, 24)
        x = min(280, 18 + idx * 2)
        cv2.rectangle(frame, (x, 250), (x + 44, 360), (220, 220, 220), -1)
        cv2.rectangle(frame, (x + 16, 215), (x + 28, 250), (40, 40, 40), -1)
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
        "dribble_sequence_enabled": True,
        "dribble_sequence_lead_in_seconds": 1.0,
        "dribble_sequence_aftermath_seconds": 1.0,
        "dribble_sequence_max_duration": 6.0,
        "dribble_sequence_min_coherence_score": 0.3,
        "allow_partial_dribble_sequences": True,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_dribble_sequences_are_packaged_and_rendered_separately() -> None:
    root = Path("temp_batch57_dribble_sequences")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    asset = root / "source.mp4"
    _make_progression_clip(asset)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    cross_asset_summary = {
        "assets_tested": [str(asset)],
        "asset_results": [{"asset_path": str(asset)}],
    }
    dribble_summary = orchestrator._run_dribble_event_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
    )
    sequence_summary = orchestrator._run_dribble_sequence_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        dribble_event_summary=dribble_summary,
    )

    saved = json.loads((root / "dribble_sequence_summary.json").read_text(encoding="utf-8"))
    assert saved["trust_class"] == "dribble_sequence_candidate"
    assert len(saved["dribble_sequences"]) >= 1
    sequence = saved["dribble_sequences"][0]
    assert sequence["peak_window"]["duration_seconds"] > 0
    assert sequence["final_sequence_duration"] <= 6.0
    assert sequence["coherence_score"] >= 0.3
    assert sequence["lead_in_window"] is not None or sequence["aftermath_window"] is not None
    assert "coherence" in sequence["rationale"]

    rendered = saved["dribble_sequence_outputs_rendered"][0]
    assert rendered["trust_class"] == "dribble_sequence_candidate"
    assert rendered["product_type"] == "dribble_sequence_clip"
    assert "dribble_sequence_candidate_outputs" in rendered["exported_path"]
    assert Path(rendered["captioned_output_path"]).exists()
    assert rendered["lead_in_window"] == sequence["lead_in_window"]
    assert sequence_summary["dribble_sequence_outputs_rendered"][0]["trust_class"] == "dribble_sequence_candidate"


if __name__ == "__main__":
    test_dribble_sequences_are_packaged_and_rendered_separately()
    print("PASS: test_batch57_dribble_sequences")
