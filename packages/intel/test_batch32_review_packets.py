import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _sample_review_queue_summary() -> dict:
    return {
        "assets_tested": [
            "input/Sporting.mp4",
            "input/SecondAsset.mp4",
        ],
        "skipped_events_collected": [
            {
                "asset_path": "input/SecondAsset.mp4",
                "event_index": 1,
                "confidence_score": 0.5356,
                "confidence_tier": "review_only",
                "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
                "skip_reason": "Skipped by tier policy: review_only",
                "review_materials_included": {
                    "report_paths": {
                        "goal_candidate_report": "asset_001/events/event_001/debug/goal_candidate_report.json",
                        "goal_window_ranking_report": "asset_001/events/event_001/debug/goal_window_ranking_report.json",
                    },
                    "candidate_summary": {
                        "top_goal_action_candidate": {
                            "window_type": "tight_goal_window",
                            "start_time": 250.0,
                            "end_time": 269.0,
                            "rank_score": 0.558,
                        },
                        "localized_micro_action_candidate": {
                            "start_time": 257.0,
                            "end_time": 265.0,
                            "window_duration_seconds": 8.0,
                            "final_score": 0.495,
                        },
                        "top_reaction_candidate": {
                            "window_type": "post_change_reaction",
                            "start_time": 256.0,
                            "end_time": 277.0,
                            "rank_score": 0.713,
                        },
                        "replay_like_candidate": {
                            "start_time": 269.0,
                            "end_time": 277.0,
                            "window_duration_seconds": 8.0,
                            "replay_like_score": 0.829,
                        },
                    },
                },
                "relationship_to_main_summaries": {
                    "match_render_summary_path": "asset_001/match_render_summary.json",
                    "cross_asset_validation_summary_path": "cross_asset_validation_summary.json",
                    "final_delivery_summary_path": "asset_001/events/event_001/final_delivery/final_delivery_summary.json",
                },
            }
        ],
        "relationship_to_main_summaries": {
            "cross_asset_validation_summary_path": "cross_asset_validation_summary.json",
            "match_render_summary_paths": [
                "asset_000/match_render_summary.json",
                "asset_001/match_render_summary.json",
            ],
        },
    }


def test_review_packet_generation() -> None:
    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    packet = orchestrator._build_compact_review_packet(
        review_item=_sample_review_queue_summary()["skipped_events_collected"][0]
    )
    assert packet["event_index"] == 1
    assert packet["confidence_tier"] == "review_only"
    assert len(packet["preview_windows_included"]) == 2


def test_review_packet_summary_writing() -> None:
    root = Path("temp_batch32_review_packets")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    summary = orchestrator._run_review_packet_generation(
        job_dir=root,
        review_queue_summary=_sample_review_queue_summary(),
    )
    saved = json.loads((root / "review_packet_summary.json").read_text(encoding="utf-8"))

    assert len(summary["review_packets"]) == 1
    assert saved["review_packets"][0]["asset"] == "input/SecondAsset.mp4"


def test_preview_reference_inclusion_follows_config() -> None:
    no_preview = FootballPipelineOrchestrator(
        PipelineConfig(include_review_previews=False)
    )
    packet = no_preview._build_compact_review_packet(
        review_item=_sample_review_queue_summary()["skipped_events_collected"][0]
    )
    assert packet["preview_windows_included"] == []

    action_only = FootballPipelineOrchestrator(
        PipelineConfig(
            include_review_previews=True,
            include_action_preview_references=True,
            include_reaction_preview_references=False,
        )
    )
    packet = action_only._build_compact_review_packet(
        review_item=_sample_review_queue_summary()["skipped_events_collected"][0]
    )
    assert len(packet["preview_windows_included"]) == 1
    assert packet["preview_windows_included"][0]["preview_type"] == "action"


def test_review_packets_stay_separate_from_trusted_outputs() -> None:
    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    packet = orchestrator._build_compact_review_packet(
        review_item=_sample_review_queue_summary()["skipped_events_collected"][0]
    )
    assert "final_user_facing_outputs" not in packet
    assert packet["relationship_to_summaries"]["final_delivery_summary_path"].endswith("final_delivery_summary.json")


if __name__ == "__main__":
    test_review_packet_generation()
    test_review_packet_summary_writing()
    test_preview_reference_inclusion_follows_config()
    test_review_packets_stay_separate_from_trusted_outputs()
    print("PASS: test_batch32_review_packets")
