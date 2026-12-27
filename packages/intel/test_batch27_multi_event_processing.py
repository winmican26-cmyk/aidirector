import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _changes() -> list[dict]:
    return [
        {"previous_score": "0-0", "new_score": "1-0", "detected_at": 132.0, "confirmed_at": 151.0},
        {"previous_score": "1-0", "new_score": "1-1", "detected_at": 402.0, "confirmed_at": 421.0},
        {"previous_score": "1-1", "new_score": "2-1", "detected_at": 710.0, "confirmed_at": 728.0},
    ]


def test_event_selection_mode_behavior() -> None:
    cfg = PipelineConfig(event_selection_mode="first_n", max_events_to_process=2)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    assert orchestrator._select_event_indices(_changes()) == [0, 1]

    cfg_specific = PipelineConfig(event_selection_mode="specific_indices", specific_event_indices=[2, 0], max_events_to_process=3)
    orchestrator_specific = FootballPipelineOrchestrator(cfg=cfg_specific)
    assert orchestrator_specific._select_event_indices(_changes()) == [2, 0]


def test_multi_event_summary_writing_and_ordering() -> None:
    root = Path("temp_batch27_multi_event")
    if root.exists():
        shutil.rmtree(root)
    job_dir = root / "job"
    job_dir.mkdir(parents=True, exist_ok=True)

    cfg = PipelineConfig(event_selection_mode="first_n", max_events_to_process=2, per_event_output_prefix="goal_event")
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    def fake_single_event_render(*, file_path, event_dir, confirmed_score_change, segmentation_template):
        event_dir.mkdir(parents=True, exist_ok=True)
        delivery_dir = event_dir / cfg.final_delivery_dir_name
        delivery_dir.mkdir(parents=True, exist_ok=True)
        output_path = delivery_dir / f"{event_dir.name}_clip.mp4"
        output_path.write_bytes(b"fake-mp4")
        summary = {
            "file_used": str(file_path),
            "final_user_facing_outputs": [
                {
                    "product_type": "localized_action_clip",
                    "packaged_output_path": str(output_path),
                    "duration_seconds": 6.0,
                }
            ],
        }
        (delivery_dir / "final_delivery_summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return {
            "final_delivery_summary": summary,
            "final_render_manifest": {"blockers": {"caption_render": None}},
        }

    orchestrator._run_single_event_render = fake_single_event_render  # type: ignore[method-assign]
    summary = orchestrator._run_multi_event_match_render(
        file_path="input/Sporting.mp4",
        job_dir=job_dir,
        score_change_report={
            "confirmed_score_changes": _changes(),
            "segmentation_template": "left_mid_right",
        },
    )

    assert summary["events_selected_for_processing"] == [0, 1]
    assert [item["event_index"] for item in summary["processed_events"]] == [0, 1]
    assert summary["processed_events"][0]["product_types_generated"] == ["localized_action_clip"]
    assert summary["skipped_events"][0]["event_index"] == 2
    saved = json.loads((job_dir / "match_render_summary.json").read_text(encoding="utf-8"))
    assert saved["config_used"]["per_event_output_prefix"] == "goal_event"


if __name__ == "__main__":
    test_event_selection_mode_behavior()
    test_multi_event_summary_writing_and_ordering()
    print("PASS: test_batch27_multi_event_processing")
