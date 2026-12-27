import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _review_item(tmp_root: Path) -> dict:
    source_dir = tmp_root / "asset_001" / "events" / "event_001" / "clips"
    source_dir.mkdir(parents=True, exist_ok=True)
    source_mp4 = source_dir / "localized_action_clip.mp4"
    source_json = source_dir / "localized_action_clip.json"
    source_mp4.write_bytes(b"fake-mp4")
    source_json.write_text("{}", encoding="utf-8")
    return {
        "asset_path": "input/SecondAsset.mp4",
        "event_index": 1,
        "confidence_score": 0.5356,
        "confidence_tier": "review_only",
        "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
        "skip_reason": "Skipped by tier policy: review_only",
        "review_materials_included": {
            "report_paths": {
                "goal_candidate_report": str(tmp_root / "asset_001" / "events" / "event_001" / "debug" / "goal_candidate_report.json"),
            },
            "candidate_summary": {
                "localized_action_clip": {
                    "exported_path": str(source_mp4),
                },
                "localized_micro_action_candidate": {
                    "start_time": 257.0,
                    "end_time": 265.0,
                    "window_duration_seconds": 8.0,
                    "final_score": 0.495,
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
            "match_render_summary_path": str(tmp_root / "asset_001" / "match_render_summary.json"),
            "cross_asset_validation_summary_path": str(tmp_root / "cross_asset_validation_summary.json"),
            "final_delivery_summary_path": str(tmp_root / "asset_001" / "events" / "event_001" / "final_delivery" / "final_delivery_summary.json"),
        },
    }


def _review_queue_summary(tmp_root: Path) -> dict:
    return {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "skipped_events_collected": [_review_item(tmp_root)],
        "relationship_to_main_summaries": {
            "cross_asset_validation_summary_path": str(tmp_root / "cross_asset_validation_summary.json"),
            "match_render_summary_paths": [
                str(tmp_root / "asset_000" / "match_render_summary.json"),
                str(tmp_root / "asset_001" / "match_render_summary.json"),
            ],
        },
    }


def _review_packet_summary(tmp_root: Path) -> dict:
    return {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "review_packets": [
            {
                "asset": "input/SecondAsset.mp4",
                "event_index": 1,
                "confidence_score": 0.5356,
                "confidence_tier": "review_only",
                "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
                "skip_reason": "Skipped by tier policy: review_only",
                "preview_windows_included": [
                    {"preview_type": "action", "start_time": 257.0, "end_time": 265.0},
                ],
                "supporting_report_links": {
                    "goal_candidate_report": str(tmp_root / "asset_001" / "events" / "event_001" / "debug" / "goal_candidate_report.json"),
                },
                "relationship_to_summaries": {
                    "match_render_summary_path": str(tmp_root / "asset_001" / "match_render_summary.json"),
                },
            }
        ],
    }


def test_unresolved_default_status() -> None:
    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    decision = orchestrator._resolve_review_decision(asset_path="input/SecondAsset.mp4", event_index=1)
    assert decision["review_decision"] == "unresolved"


def test_decision_recording_and_summary_propagation() -> None:
    root = Path("temp_batch33_review_decisions")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cfg = PipelineConfig(
        review_decision_overrides=[
            {
                "asset_path": "input/SecondAsset.mp4",
                "event_index": 1,
                "review_decision": "remain_review_only",
                "decision_reason": "borderline_event_kept_for_manual_review",
            }
        ],
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    summary = orchestrator._run_review_decision_layer(
        job_dir=root,
        review_queue_summary=_review_queue_summary(root),
        review_packet_summary=_review_packet_summary(root),
    )
    saved = json.loads((root / "review_decision_summary.json").read_text(encoding="utf-8"))

    assert summary["review_decisions"][0]["review_decision"] == "remain_review_only"
    assert saved["review_decisions"][0]["decision_reason"] == "borderline_event_kept_for_manual_review"


def test_promotion_eligibility() -> None:
    root = Path("temp_batch33_review_promote")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cfg = PipelineConfig(
        allow_review_approved_promotion=True,
        review_decision_overrides=[
            {
                "asset_path": "input/SecondAsset.mp4",
                "event_index": 1,
                "review_decision": "approved_for_render",
                "decision_reason": "manual_override_for_test",
            }
        ],
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    summary = orchestrator._run_review_decision_layer(
        job_dir=root,
        review_queue_summary=_review_queue_summary(root),
        review_packet_summary=_review_packet_summary(root),
    )

    promoted = summary["review_decisions"][0]["promoted_output_reference"]
    assert promoted is not None
    assert "review_promotions" in promoted
    assert Path(promoted).exists()


def test_separation_from_trusted_baseline_outputs() -> None:
    root = Path("temp_batch33_review_sep")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    orchestrator._run_review_decision_layer(
        job_dir=root,
        review_queue_summary=_review_queue_summary(root),
        review_packet_summary=_review_packet_summary(root),
    )
    packet_saved = json.loads((root / "review_packet_summary.json").read_text(encoding="utf-8"))
    relation = packet_saved["review_packets"][0]["relationship_to_trusted_baseline_outputs"]
    assert relation["separate_from_trusted_baseline_outputs"] is True


if __name__ == "__main__":
    test_unresolved_default_status()
    test_decision_recording_and_summary_propagation()
    test_promotion_eligibility()
    test_separation_from_trusted_baseline_outputs()
    print("PASS: test_batch33_review_decisions")
