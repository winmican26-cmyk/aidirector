import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _write_match_summary(path: Path) -> None:
    payload = {
        "processed_events": [
            {
                "event_index": 0,
                "raw_confidence_score": 0.54,
                "confidence_tier": "review_only",
                "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
                "render_policy_applied": "review_only_skip",
                "final_render_status": "skipped",
                "skip_reason": "Skipped by tier policy: review_only",
                "final_delivery_summary_path": "asset_001/events/event_000/final_delivery/final_delivery_summary.json",
                "review_materials": {
                    "report_paths": {
                        "goal_candidate_report": "asset_001/events/event_000/debug/goal_candidate_report.json",
                    },
                    "candidate_summary": {
                        "goal_candidate_window_count": 3,
                    },
                },
            },
            {
                "event_index": 1,
                "raw_confidence_score": 0.28,
                "confidence_tier": "reject",
                "confidence_rationale": "score_change=0.379, action=0.450, reaction=0.507, replay=0.947",
                "render_policy_applied": "reject_default_skip",
                "final_render_status": "skipped",
                "skip_reason": "Skipped by tier policy: reject",
                "final_delivery_summary_path": "asset_001/events/event_001/final_delivery/final_delivery_summary.json",
                "review_materials": {
                    "report_paths": {
                        "goal_candidate_report": "asset_001/events/event_001/debug/goal_candidate_report.json",
                    },
                    "candidate_summary": {
                        "goal_candidate_window_count": 2,
                    },
                },
            },
        ]
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_skipped_event_collection_and_summary_writing() -> None:
    root = Path("temp_batch31_review_queue")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_path = root / "asset_001" / "match_render_summary.json"
    _write_match_summary(match_path)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    cross_asset_summary = {
        "assets_tested": [
            "input/Sporting.mp4",
            "input/SecondAsset.mp4",
        ],
        "asset_results": [
            {
                "asset_path": "input/SecondAsset.mp4",
                "match_render_summary_path": str(match_path),
            }
        ],
    }
    summary = orchestrator._run_review_queue_packaging(job_dir=root, cross_asset_summary=cross_asset_summary)
    saved = json.loads((root / "review_queue_summary.json").read_text(encoding="utf-8"))

    assert len(summary["skipped_events_collected"]) == 2
    assert saved["skipped_events_collected"][0]["confidence_tier"] == "review_only"
    assert "review_materials_included" in saved["skipped_events_collected"][0]


def test_review_only_and_reject_handling_follow_config() -> None:
    root = Path("temp_batch31_review_queue_cfg")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_path = root / "asset_001" / "match_render_summary.json"
    _write_match_summary(match_path)

    orchestrator = FootballPipelineOrchestrator(
        PipelineConfig(
            include_review_queue=True,
            include_reject_in_review_queue=False,
        )
    )
    summary = orchestrator._run_review_queue_packaging(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
            "asset_results": [{"asset_path": "input/SecondAsset.mp4", "match_render_summary_path": str(match_path)}],
        },
    )

    assert len(summary["skipped_events_collected"]) == 1
    assert summary["skipped_events_collected"][0]["confidence_tier"] == "review_only"
    assert summary["excluded_skipped_events"][0]["confidence_tier"] == "reject"


def test_review_items_stay_separate_from_final_outputs() -> None:
    root = Path("temp_batch31_review_queue_sep")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_path = root / "asset_001" / "match_render_summary.json"
    _write_match_summary(match_path)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    summary = orchestrator._run_review_queue_packaging(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
            "asset_results": [{"asset_path": "input/SecondAsset.mp4", "match_render_summary_path": str(match_path)}],
        },
    )

    item = summary["skipped_events_collected"][0]
    assert "final_user_facing_outputs" not in item
    assert item["relationship_to_main_summaries"]["final_delivery_summary_path"].endswith("final_delivery_summary.json")


def test_review_queue_respects_event_limit() -> None:
    root = Path("temp_batch31_review_queue_limit")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_path = root / "asset_001" / "match_render_summary.json"
    _write_match_summary(match_path)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig(review_queue_event_limit=1))
    summary = orchestrator._run_review_queue_packaging(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
            "asset_results": [{"asset_path": "input/SecondAsset.mp4", "match_render_summary_path": str(match_path)}],
        },
    )

    assert len(summary["skipped_events_collected"]) == 1


if __name__ == "__main__":
    test_skipped_event_collection_and_summary_writing()
    test_review_only_and_reject_handling_follow_config()
    test_review_items_stay_separate_from_final_outputs()
    test_review_queue_respects_event_limit()
    print("PASS: test_batch31_review_queue")
