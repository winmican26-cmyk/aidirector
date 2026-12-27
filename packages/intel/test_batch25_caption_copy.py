import json
import shutil
from pathlib import Path

from football_pipeline.caption_copy import generate_caption_candidates, select_caption_copy
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _clip_product(product_type: str) -> dict:
    return {
        "product_type": product_type,
        "file_used": "input/Sporting.mp4",
        "confirmed_score_change_used": {
            "previous_score": "0-0",
            "new_score": "1-0",
            "detected_at": 132.0,
            "confirmed_at": 151.0,
        },
    }


def test_product_type_specific_copy_generation() -> None:
    cfg = PipelineConfig()
    action = generate_caption_candidates(_clip_product("localized_action_clip"), config=cfg)
    celebration = generate_caption_candidates(_clip_product("celebration_clip"), config=cfg)
    replay_like = generate_caption_candidates(_clip_product("replay_like_candidate"), config=cfg)

    assert any("BREAKS THROUGH" in " ".join(item["lines"]) or "MAKES IT" in " ".join(item["lines"]) for item in action)
    assert any("FANS ERUPT" in " ".join(item["lines"]) or "GOES WILD" in " ".join(item["lines"]) for item in celebration)
    assert any("ONE MORE LOOK" in " ".join(item["lines"]) or "ANOTHER ANGLE" in " ".join(item["lines"]) for item in replay_like)


def test_config_propagation_and_deterministic_selection() -> None:
    cfg = PipelineConfig(
        allow_score_in_caption=False,
        caption_tone_style_mode="hype",
        preferred_copy_aggressiveness="high",
        copy_template_selection_mode="deterministic",
    )
    clip_product = _clip_product("localized_action_clip")
    first = select_caption_copy(
        clip_product,
        config=cfg,
        render_options={"caption_preset": "white_green_white", "clip_length_bias": "balanced"},
    )
    second = select_caption_copy(
        clip_product,
        config=cfg,
        render_options={"caption_preset": "white_green_white", "clip_length_bias": "balanced"},
    )
    assert first["selected_caption_copy"] == second["selected_caption_copy"]
    assert "1-0" not in " ".join(first["selected_caption_copy"])


def test_selected_copy_reporting_in_manifest() -> None:
    cfg = PipelineConfig(caption_preset="brown_white_brown")
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    out_dir = Path("temp_batch25_caption_copy")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    debug_dir = out_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)

    manifest = orchestrator._run_final_render_manifest(
        file_path="input/Sporting.mp4",
        debug_dir=debug_dir,
        score_change_report={"confirmed_score_changes": [{"previous_score": "0-0", "new_score": "1-0"}]},
        clip_product_report={"localized_action_clip": _clip_product("localized_action_clip")},
        reaction_refinement_report={"celebration_clip_selected": _clip_product("celebration_clip")},
        replay_clustering_report={"replay_like_candidate": _clip_product("replay_like_candidate")},
        smart_crop_report={
            "cropped_products": [
                {"clip_product_used": {"product_type": "localized_action_clip"}, "output_path": "workspace/a9x16.mp4"},
                {"clip_product_used": {"product_type": "celebration_clip"}, "output_path": "workspace/c9x16.mp4"},
            ]
        },
        caption_render_report={
            "rendered_products": [
                {
                    "clip_product_used": {"product_type": "localized_action_clip"},
                    "caption_preset_used": "brown_white_brown",
                    "output_path": "workspace/a9x16_cap.mp4",
                    "text_rendered": ["SPORTING", "MAKES IT", "1-0"],
                    "selected_caption_copy": ["SPORTING", "MAKES IT", "1-0"],
                    "copy_selection_rationale": "Action copy used the score-change context to make the action clip feel event-specific.",
                    "caption_candidates_considered": [{"template_id": "action_scoreline"}],
                    "selected_template_id": "action_scoreline",
                }
            ]
        },
    )

    selected = manifest["caption_copy_selected"]["localized_action_clip"]
    assert selected["selected_caption_copy"] == ["SPORTING", "MAKES IT", "1-0"]
    assert selected["caption_preset_used"] == "brown_white_brown"
    saved = json.loads((debug_dir / "final_render_manifest.json").read_text(encoding="utf-8"))
    assert saved["caption_copy_selected"]["localized_action_clip"]["selected_template_id"] == "action_scoreline"


if __name__ == "__main__":
    test_product_type_specific_copy_generation()
    test_config_propagation_and_deterministic_selection()
    test_selected_copy_reporting_in_manifest()
    print("PASS: test_batch25_caption_copy")
