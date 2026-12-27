import json
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def test_final_manifest_writing_and_structure() -> None:
    cfg = PipelineConfig(default_caption_preset="white_green_white")
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    out_dir = Path("temp_batch23_end_to_end")
    debug_dir = out_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)

    manifest = orchestrator._run_final_render_manifest(
        file_path="input/Sporting.mp4",
        debug_dir=debug_dir,
        score_change_report={"confirmed_score_changes": [{"previous_score": "0-0", "new_score": "1-0"}]},
        clip_product_report={"localized_action_clip": {"product_type": "localized_action_clip", "start_time": 129.0}},
        reaction_refinement_report={"celebration_clip_selected": {"product_type": "celebration_clip", "start_time": 146.0}},
        replay_clustering_report={"replay_like_candidate": {"product_type": "replay_like_candidate", "start_time": 155.0}},
        smart_crop_report={
            "cropped_products": [
                {"clip_product_used": {"product_type": "localized_action_clip"}, "output_path": "workspace/a9x16.mp4"},
                {"clip_product_used": {"product_type": "celebration_clip"}, "output_path": "workspace/c9x16.mp4"},
            ]
        },
        caption_render_report={
            "rendered_products": [
                {"clip_product_used": {"product_type": "localized_action_clip"}, "output_path": "workspace/a9x16_cap.mp4"},
                {"clip_product_used": {"product_type": "celebration_clip"}, "output_path": "workspace/c9x16_cap.mp4"},
            ]
        },
    )
    assert manifest["outputs"]["localized_action_clip_9x16"] == "workspace/a9x16.mp4"
    assert manifest["outputs"]["localized_action_clip_9x16_captioned"] == "workspace/a9x16_cap.mp4"
    manifest_path = debug_dir / "final_render_manifest.json"
    assert manifest_path.exists()
    saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert saved["caption_preset_used"] == "white_green_white"


def test_product_presence_by_config() -> None:
    cfg = PipelineConfig(
        render_action_output=True,
        render_celebration_output=False,
        render_replay_like_output=False,
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    assert orchestrator._is_product_enabled("localized_action_clip") is True
    assert orchestrator._is_product_enabled("celebration_clip") is False
    assert orchestrator._is_product_enabled("replay_like_candidate") is False


def test_enabled_product_types_override() -> None:
    cfg = PipelineConfig(enabled_product_types=["localized_action_clip", "replay_like_candidate"])
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    assert orchestrator._is_product_enabled("localized_action_clip") is True
    assert orchestrator._is_product_enabled("celebration_clip") is False
    assert orchestrator._is_product_enabled("replay_like_candidate") is True


if __name__ == "__main__":
    test_final_manifest_writing_and_structure()
    test_product_presence_by_config()
    test_enabled_product_types_override()
    print("PASS: test_batch23_end_to_end_render")
