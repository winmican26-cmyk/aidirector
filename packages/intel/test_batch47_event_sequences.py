import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        include_build_up_in_sequence=True,
        include_reaction_in_sequence=True,
        include_replay_like_in_sequence=True,
        max_sequence_outputs_per_event=4,
        sequence_packaging_mode="structured",
    )


def test_sequence_assembly_and_trust_propagation() -> None:
    root = Path("temp_batch47_event_sequences")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset_path = str(root / "source.mp4")

    match_summary_path = root / "match_render_summary.json"
    match_summary_path.write_text(
        json.dumps(
            {
                "processed_events": [
                    {
                        "event_index": 0,
                        "confirmed_score_change_used": {"previous_score": "0-0", "new_score": "1-0"},
                        "outputs_generated": [
                            {
                                "product_type": "localized_action_clip",
                                "final_output_path": "goal_action.mp4",
                                "start_time": 10.0,
                                "end_time": 16.0,
                                "duration_seconds": 6.0,
                                "trust_class": "trusted_baseline",
                                "output_group": "trusted_baseline_outputs",
                            },
                            {
                                "product_type": "celebration_clip",
                                "final_output_path": "celebration.mp4",
                                "start_time": 16.0,
                                "end_time": 24.0,
                                "duration_seconds": 8.0,
                                "trust_class": "trusted_baseline",
                                "output_group": "trusted_baseline_outputs",
                            },
                            {
                                "product_type": "replay_like_candidate",
                                "final_output_path": "replay.mp4",
                                "start_time": 24.0,
                                "end_time": 30.0,
                                "duration_seconds": 6.0,
                                "trust_class": "trusted_baseline",
                                "output_group": "trusted_baseline_outputs",
                            },
                        ],
                        "event_evidence_card": {
                            "action_evidence_summary": {"start_time": 10.0, "end_time": 16.0}
                        },
                    }
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_event_sequence_summary(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": [asset_path],
            "asset_results": [
                {
                    "asset_path": asset_path,
                    "match_render_summary_path": str(match_summary_path),
                }
            ],
        },
        review_decision_summary={
            "review_decisions": [
                {"asset": asset_path, "event_index": 0, "review_decision": "approved_for_render"}
            ]
        },
        non_goal_render_summary={
            "candidates_rendered": [
                {
                    "asset": asset_path,
                    "event_index": 1,
                    "event_type": "near_miss_candidate",
                    "product_type": "near_miss_candidate_clip",
                    "start_time": 40.0,
                    "end_time": 44.0,
                    "duration_seconds": 4.0,
                    "captioned_output_path": "non_goal.mp4",
                    "trust_class": "non_goal_candidate",
                }
            ]
        },
        build_up_event_summary={
            "build_up_outputs_rendered": [
                {
                    "asset": asset_path,
                    "event_index": 0,
                    "product_type": "build_up_candidate_clip",
                    "start_time": 7.0,
                    "end_time": 10.0,
                    "duration_seconds": 3.0,
                    "captioned_output_path": "build_up_goal.mp4",
                    "trust_class": "build_up_candidate",
                    "downstream_event_used": {
                        "asset": asset_path,
                        "downstream_event_type": "goal_event",
                        "event_index": 0,
                    },
                },
                {
                    "asset": asset_path,
                    "event_index": 1,
                    "product_type": "build_up_candidate_clip",
                    "start_time": 37.0,
                    "end_time": 40.0,
                    "duration_seconds": 3.0,
                    "captioned_output_path": "build_up_non_goal.mp4",
                    "trust_class": "build_up_candidate",
                    "downstream_event_used": {
                        "asset": asset_path,
                        "downstream_event_type": "near_miss_candidate",
                        "event_index": 1,
                    },
                },
            ]
        },
    )

    saved = json.loads((root / "event_sequence_summary.json").read_text(encoding="utf-8"))
    assert len(summary["event_sequences"]) == 2
    assert saved["event_sequences"][0]["setup_clip"]["trust_class"] == "build_up_candidate"
    assert saved["event_sequences"][0]["payoff_clip"]["trust_class"] == "trusted_baseline"
    assert len(saved["event_sequences"][0]["reaction_clips"]) == 2
    assert saved["event_sequences"][0]["review_decision"] == "approved_for_render"
    assert saved["event_sequences"][1]["payoff_clip"]["trust_class"] == "non_goal_candidate"
    assert saved["event_sequences"][1]["setup_clip"]["output_path"] == "build_up_non_goal.mp4"
    assert [item["event_index"] for item in saved["event_sequences"]] == [0, 1]


if __name__ == "__main__":
    test_sequence_assembly_and_trust_propagation()
    print("PASS: test_batch47_event_sequences")
