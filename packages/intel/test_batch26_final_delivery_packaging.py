import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_manifest(base_dir: Path) -> dict:
    clips_dir = base_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    action = clips_dir / "localized_action_clip_9x16_captioned.mp4"
    celebration = clips_dir / "celebration_clip_9x16_captioned.mp4"
    replay_like = clips_dir / "replay_like_candidate_9x16_captioned.mp4"
    for path in [action, celebration, replay_like]:
        path.write_bytes(b"fake-mp4")
    return {
        "file_used": "input/Sporting.mp4",
        "confirmed_score_change_used": {"previous_score": "0-0", "new_score": "1-0"},
        "selected_render_options": {
            "caption_preset": "brown_white_brown",
            "render_action_output": True,
            "render_celebration_output": True,
            "render_replay_like_output": True,
        },
        "localized_action_clip_selected": {"duration_seconds": 6.0},
        "celebration_clip_selected": {"duration_seconds": 10.0},
        "replay_like_candidate_selected": {"window_duration_seconds": 6.0},
        "caption_preset_used": "brown_white_brown",
        "caption_copy_selected": {
            "localized_action_clip": {"selected_caption_copy": ["SPORTING", "BREAKS THROUGH", "1-0"], "copy_selection_rationale": "action"},
            "celebration_clip": {"selected_caption_copy": ["SPORTING", "FANS ERUPT", "1-0"], "copy_selection_rationale": "celebration"},
            "replay_like_candidate": {"selected_caption_copy": ["ONE MORE LOOK", "AT THE", "GOAL"], "copy_selection_rationale": "replay"},
        },
        "outputs": {
            "localized_action_clip_9x16_captioned": str(action),
            "celebration_clip_9x16_captioned": str(celebration),
            "replay_like_candidate_9x16_captioned": str(replay_like),
        },
        "blockers": {
            "score_change": None,
            "clip_products": None,
        },
    }


def test_final_delivery_summary_writing_and_separation() -> None:
    root = Path("temp_batch26_final_delivery")
    if root.exists():
        shutil.rmtree(root)
    job_dir = root / "job"
    debug_dir = job_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    (debug_dir / "final_render_manifest.json").write_text("{}", encoding="utf-8")
    (debug_dir / "caption_render_report.json").write_text("{}", encoding="utf-8")

    cfg = PipelineConfig(include_debug_bundle=True, final_delivery_dir_name="delivery", final_delivery_intermediate_mode="reference")
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    manifest = _make_manifest(root)
    summary = orchestrator._run_final_delivery_packaging(
        job_dir=job_dir,
        debug_dir=debug_dir,
        final_render_manifest=manifest,
    )

    summary_path = job_dir / "delivery" / "final_delivery_summary.json"
    assert summary_path.exists()
    saved = json.loads(summary_path.read_text(encoding="utf-8"))
    assert len(saved["final_user_facing_outputs"]) == 3
    assert saved["intermediates"]["debug_bundle"]["mode"] == "reference"
    assert saved["intermediates"]["debug_bundle"]["path"] == str(debug_dir)
    assert Path(saved["final_user_facing_outputs"][0]["packaged_output_path"]).exists()


def test_final_delivery_respects_product_selection_and_copy_mode() -> None:
    root = Path("temp_batch26_final_delivery_selection")
    if root.exists():
        shutil.rmtree(root)
    job_dir = root / "job"
    debug_dir = job_dir / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    (debug_dir / "final_render_manifest.json").write_text("{}", encoding="utf-8")
    (debug_dir / "smart_crop_report.json").write_text("{}", encoding="utf-8")

    cfg = PipelineConfig(
        include_debug_bundle=True,
        final_delivery_intermediate_mode="copy",
        final_delivery_product_types=["localized_action_clip", "replay_like_candidate"],
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    manifest = _make_manifest(root)
    summary = orchestrator._run_final_delivery_packaging(
        job_dir=job_dir,
        debug_dir=debug_dir,
        final_render_manifest=manifest,
    )

    product_types = [item["product_type"] for item in summary["final_user_facing_outputs"]]
    assert product_types == ["localized_action_clip", "replay_like_candidate"]
    bundle_path = Path(summary["intermediates"]["debug_bundle"]["path"])
    assert bundle_path.exists()
    assert (bundle_path / "smart_crop_report.json").exists()
    assert summary["selected_render_options"]["caption_preset"] == "brown_white_brown"


if __name__ == "__main__":
    test_final_delivery_summary_writing_and_separation()
    test_final_delivery_respects_product_selection_and_copy_mode()
    print("PASS: test_batch26_final_delivery_packaging")
