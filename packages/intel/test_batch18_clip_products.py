import json
from pathlib import Path

import football_pipeline.orchestrator as orchestrator_module
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def test_clip_product_export_structure() -> None:
    cfg = PipelineConfig()
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    base_dir = Path("temp_batch18_clip_products")
    debug_dir = base_dir / "debug"
    clips_dir = base_dir / "clips"
    debug_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    exported_calls = []

    def fake_export_clip(video_path: str, out_mp4: str, t_start: float, t_end: float) -> None:
        exported_calls.append((video_path, out_mp4, round(t_start, 3), round(t_end, 3)))
        Path(out_mp4).write_bytes(b"fake-mp4")

    original_export = orchestrator_module.export_clip
    orchestrator_module.export_clip = fake_export_clip
    try:
        confirmed_changes = [
            {
                "previous_score": "0-0",
                "new_score": "1-0",
                "detected_at": 132.0,
                "confirmed_at": 151.0,
            }
        ]
        goal_window_ranking_report = {
            "top_reaction_candidate": {
                "change_index": 0,
                "window_type": "post_change_reaction",
                "start_time": 130.0,
                "end_time": 163.0,
                "rank_score": 0.941,
                "source_previous_score": "0-0",
                "source_new_score": "1-0",
                "ranking_explanation": "reaction ranking favored reaction-tail coverage and audio support",
            }
        }
        action_tightening_report = {
            "tightened_goal_action_candidate": {
                "start_time": 128.0,
                "end_time": 144.0,
                "window_duration_seconds": 16.0,
            }
        }
        micro_localization_report = {
            "localized_micro_action_candidate": {
                "change_index": 0,
                "start_time": 129.0,
                "end_time": 135.0,
                "window_duration_seconds": 6.0,
                "final_score": 0.836,
                "signal_breakdown": {
                    "burst_density_score": 0.9,
                },
                "why_it_scored": "localized micro-window favored burst 0.900 and detection proximity 0.000s",
            }
        }

        report = orchestrator._run_clip_products(
            file_path=Path("input") / "Sporting.mp4",
            job_dir=base_dir,
            debug_dir=debug_dir,
            confirmed_score_changes=confirmed_changes,
            goal_window_ranking_report=goal_window_ranking_report,
            action_tightening_report=action_tightening_report,
            micro_localization_report=micro_localization_report,
        )
    finally:
        orchestrator_module.export_clip = original_export

    action_clip = report["localized_action_clip"]
    reaction_clip = report["reaction_clip"]
    assert action_clip["product_type"] == "localized_action_clip"
    assert reaction_clip["product_type"] == "reaction_clip"
    assert action_clip["duration_seconds"] == 6.0
    assert reaction_clip["duration_seconds"] == 33.0
    assert action_clip["start_time"] == 129.0
    assert reaction_clip["start_time"] == 130.0
    assert action_clip["exported_path"] != reaction_clip["exported_path"]
    assert Path(action_clip["exported_path"]).exists()
    assert Path(reaction_clip["exported_path"]).exists()
    assert Path(action_clip["metadata_path"]).exists()
    assert Path(reaction_clip["metadata_path"]).exists()
    assert len(exported_calls) == 2

    report_path = debug_dir / "clip_product_report.json"
    assert report_path.exists()
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["localized_action_clip"]["product_type"] == "localized_action_clip"
    assert saved["reaction_clip"]["product_type"] == "reaction_clip"
    assert saved["localized_action_clip"]["rationale"]
    assert saved["reaction_clip"]["rationale"]


if __name__ == "__main__":
    test_clip_product_export_structure()
    print("PASS: test_batch18_clip_products")
