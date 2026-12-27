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


def _make_clip(path: Path, color: tuple[int, int, int], frames: int = 72) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for _ in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = color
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
        "max_dribble_sequence_outputs": 1,
        "minimum_dribble_sequence_score": 0.5,
        "dribble_sequence_export_eligible": True,
        "dribble_sequence_caption_copy_strict_mode": True,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
        "max_final_sequence_outputs": 4,
        "max_final_exports": 3,
        "bulk_export_enabled": True,
        "review_promoted_sequences_eligible_for_final_export": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_dribble_sequence_ranking_and_export_integration() -> None:
    root = Path("temp_batch58_dribble_sequence_ranking")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    asset = root / "source.mp4"
    _make_progression_clip(asset)
    goal_merged = root / "goal_merged.mp4"
    _make_clip(goal_merged, (40, 120, 40))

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
    ranking_summary = orchestrator._run_dribble_sequence_ranking_summary(
        job_dir=root,
        dribble_sequence_summary=sequence_summary,
    )

    saved_ranking = json.loads((root / "dribble_sequence_ranking_summary.json").read_text(encoding="utf-8"))
    assert len(saved_ranking["ranked_dribble_sequences"]) >= 1
    ranked_dribble = saved_ranking["ranked_dribble_sequences"][0]
    assert ranked_dribble["export_eligible"] is True
    assert ranked_dribble["sequence_score"] >= 0.5

    rendered = sequence_summary["dribble_sequence_outputs_rendered"][0]
    assert rendered["selected_caption_copy"] == ["WHAT A RUN", "GLIDES PAST", "TOO SMOOTH"]
    assert "SOURCE" not in rendered["selected_caption_copy"]

    event_sequence_merge_summary = {
        "assets_tested": [str(asset)],
        "merged_sequences": [
            {
                "asset": str(asset),
                "sequence_index": 0,
                "event_index": 0,
                "downstream_event_used": {"event_index": 0, "downstream_event_type": "goal_event"},
                "merged_output_path": str(goal_merged),
                "merged_duration_seconds": 6.0,
                "pacing_mode": "balanced",
                "setup_component_used": {"product_type": "build_up_candidate_clip"},
                "payoff_component_used": {"product_type": "localized_action_clip"},
                "reaction_components_used": [{"product_type": "celebration_clip"}],
                "components_used_in_merge": [
                    {"product_type": "build_up_candidate_clip"},
                    {"product_type": "localized_action_clip"},
                    {"product_type": "celebration_clip"},
                ],
                "suppressed_components": [],
                "replay_like_included": False,
                "replay_like_reason": "reaction_budget_exhausted",
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "blocker": None,
            }
        ],
    }
    (root / "event_sequence_summary.json").write_text(json.dumps({"event_sequences": []}, indent=2), encoding="utf-8")
    (root / "event_sequence_merge_summary.json").write_text(json.dumps(event_sequence_merge_summary, indent=2), encoding="utf-8")

    final_ranking = orchestrator._run_final_sequence_ranking_summary(
        job_dir=root,
        event_sequence_merge_summary=event_sequence_merge_summary,
        dribble_sequence_ranking_summary=ranking_summary,
    )
    assert len(final_ranking["ranked_final_sequences"]) >= 2
    assert any(
        (item.get("downstream_event_used") or {}).get("downstream_event_type") == "dribble_sequence_candidate"
        for item in final_ranking["ranked_final_sequences"]
    )

    export_summary = orchestrator._run_final_export_selection_summary(
        job_dir=root,
        final_sequence_ranking_summary=final_ranking,
    )
    saved_export = json.loads((root / "final_export_selection_summary.json").read_text(encoding="utf-8"))
    selected_dribble = next(
        item
        for item in saved_export["selected_sequences"]
        if (item.get("downstream_event_used") or {}).get("downstream_event_type") == "dribble_sequence_candidate"
    )
    assert selected_dribble["candidate_source"] == "dribble_sequence"
    assert Path(selected_dribble["individual_output_path"]).exists()

    manifest = json.loads((root / "final_export_manifest.json").read_text(encoding="utf-8"))
    manifest_dribble = next(
        item for item in manifest["selected_outputs"] if item.get("event_type") == "dribble_sequence_candidate"
    )
    assert manifest_dribble["candidate_source"] == "dribble_sequence"

    export_index = json.loads((root / "final_export_index.json").read_text(encoding="utf-8"))
    index_dribble = next(
        item for item in export_index["selected_outputs"] if item.get("event_type") == "dribble_sequence_candidate"
    )
    assert index_dribble["candidate_source"] == "dribble_sequence"
    assert export_summary["selected_sequences"]


if __name__ == "__main__":
    test_dribble_sequence_ranking_and_export_integration()
    print("PASS: test_batch58_dribble_sequence_ranking")
