import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_reports() -> dict:
    return {
        "score_change_report": {
            "confirmed_score_changes": [
                {
                    "previous_score": "0-0",
                    "new_score": "1-0",
                    "detected_at": 132.0,
                    "confirmed_at": 151.0,
                }
            ]
        },
        "clip_product_report": {
            "localized_action_clip": {
                "product_type": "localized_action_clip",
                "start_time": 129.0,
                "end_time": 135.0,
            }
        },
        "reaction_refinement_report": {
            "celebration_clip_selected": {
                "product_type": "celebration_clip",
                "start_time": 146.0,
                "end_time": 156.0,
            }
        },
        "replay_clustering_report": {
            "replay_like_candidate": {
                "product_type": "replay_like_candidate",
                "start_time": 155.0,
                "end_time": 161.0,
            }
        },
        "smart_crop_report": {
            "cropped_products": [
                {
                    "clip_product_used": {"product_type": "localized_action_clip"},
                    "output_path": "workspace/action_9x16.mp4",
                },
                {
                    "clip_product_used": {"product_type": "replay_like_candidate"},
                    "output_path": "workspace/replay_9x16.mp4",
                },
            ]
        },
        "caption_render_report": {
            "rendered_products": [
                {
                    "clip_product_used": {"product_type": "localized_action_clip"},
                    "output_path": "workspace/action_9x16_captioned.mp4",
                },
                {
                    "clip_product_used": {"product_type": "replay_like_candidate"},
                    "output_path": "workspace/replay_9x16_captioned.mp4",
                },
            ]
        },
    }


def test_selected_caption_preset_override() -> None:
    cfg = PipelineConfig(
        default_caption_preset="white_green_white",
        caption_preset="brown_white_brown",
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    assert orchestrator._selected_caption_preset() == "brown_white_brown"


def test_manifest_records_selected_options_and_skips() -> None:
    cfg = PipelineConfig(
        caption_preset="brown_white_brown",
        render_action_output=True,
        render_celebration_output=False,
        render_replay_like_output=True,
        clip_length_bias="shorter",
        emit_intermediate_artifacts=True,
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    out_dir = Path("temp_batch24_user_render_options")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    debug_dir = out_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)

    reports = _make_reports()
    manifest = orchestrator._run_final_render_manifest(
        file_path="input/Sporting.mp4",
        debug_dir=debug_dir,
        score_change_report=reports["score_change_report"],
        clip_product_report=reports["clip_product_report"],
        reaction_refinement_report=reports["reaction_refinement_report"],
        replay_clustering_report=reports["replay_clustering_report"],
        smart_crop_report=reports["smart_crop_report"],
        caption_render_report=reports["caption_render_report"],
    )

    assert manifest["selected_render_options"]["caption_preset"] == "brown_white_brown"
    assert manifest["selected_render_options"]["clip_length_bias"] == "shorter"
    assert manifest["products_enabled"] == ["localized_action_clip", "replay_like_candidate"]
    assert manifest["outputs"]["localized_action_clip_9x16_captioned"] == "workspace/action_9x16_captioned.mp4"
    assert manifest["outputs"]["celebration_clip_9x16_captioned"] is None

    skipped = {item["product_type"]: item["reason"] for item in manifest["products_skipped"]}
    assert skipped["celebration_clip"] == "disabled_by_config"

    saved = json.loads((debug_dir / "final_render_manifest.json").read_text(encoding="utf-8"))
    assert saved["caption_preset_used"] == "brown_white_brown"
    assert saved["selected_render_options"]["render_celebration_output"] is False


def test_enabled_product_types_override_and_manifest_explicit_skip() -> None:
    cfg = PipelineConfig(
        enabled_product_types=["localized_action_clip", "replay_like_candidate"],
        caption_preset="all_white",
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    assert orchestrator._is_product_enabled("localized_action_clip") is True
    assert orchestrator._is_product_enabled("celebration_clip") is False
    assert orchestrator._is_product_enabled("replay_like_candidate") is True

    out_dir = Path("temp_batch24_user_render_options_override")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    debug_dir = out_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    reports = _make_reports()

    manifest = orchestrator._run_final_render_manifest(
        file_path="input/Sporting.mp4",
        debug_dir=debug_dir,
        score_change_report=reports["score_change_report"],
        clip_product_report=reports["clip_product_report"],
        reaction_refinement_report=reports["reaction_refinement_report"],
        replay_clustering_report=reports["replay_clustering_report"],
        smart_crop_report=reports["smart_crop_report"],
        caption_render_report=reports["caption_render_report"],
    )

    assert manifest["selected_render_options"]["enabled_product_types"] == [
        "localized_action_clip",
        "replay_like_candidate",
    ]
    assert manifest["caption_preset_used"] == "all_white"
    skipped = {item["product_type"]: item["reason"] for item in manifest["products_skipped"]}
    assert skipped["celebration_clip"] == "disabled_by_config"


def test_emit_intermediate_artifacts_false_prunes_debug_reports() -> None:
    cfg = PipelineConfig(emit_intermediate_artifacts=False)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    out_dir = Path("temp_batch24_prune_intermediates")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    debug_dir = out_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    (debug_dir / "goal_candidate_report.json").write_text("{}", encoding="utf-8")
    (debug_dir / "smart_crop_report.json").write_text("{}", encoding="utf-8")

    reports = _make_reports()
    orchestrator._run_final_render_manifest(
        file_path="input/Sporting.mp4",
        debug_dir=debug_dir,
        score_change_report=reports["score_change_report"],
        clip_product_report=reports["clip_product_report"],
        reaction_refinement_report=reports["reaction_refinement_report"],
        replay_clustering_report=reports["replay_clustering_report"],
        smart_crop_report=reports["smart_crop_report"],
        caption_render_report=reports["caption_render_report"],
    )

    remaining = sorted(path.name for path in debug_dir.glob("*.json"))
    assert remaining == ["final_render_manifest.json"]


if __name__ == "__main__":
    test_selected_caption_preset_override()
    test_manifest_records_selected_options_and_skips()
    test_enabled_product_types_override_and_manifest_explicit_skip()
    test_emit_intermediate_artifacts_false_prunes_debug_reports()
    print("PASS: test_batch24_user_render_options")
