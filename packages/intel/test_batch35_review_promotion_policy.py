import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _review_item(tmp_root: Path) -> dict:
    return {
        "asset_path": "input/SecondAsset.mp4",
        "event_index": 1,
        "confidence_score": 0.5356,
        "confidence_tier": "review_only",
        "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
        "skip_reason": "Skipped by tier policy: review_only",
        "review_materials_included": {
            "candidate_summary": {
                "localized_micro_action_candidate": {
                    "start_time": 257.0,
                    "end_time": 265.0,
                    "window_duration_seconds": 8.0,
                    "final_score": 0.495,
                },
                "localized_action_clip": {
                    "start_time": 254.0,
                    "end_time": 268.0,
                    "duration_seconds": 14.0,
                    "exported_path": str(tmp_root / "asset_001" / "events" / "event_001" / "clips" / "localized_action_clip.mp4"),
                },
                "celebration_clip_selected": {
                    "start_time": 259.0,
                    "end_time": 271.0,
                    "duration_seconds": 12.0,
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


def _review_packet_summary() -> dict:
    return {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "review_packets": [
            {
                "asset": "input/SecondAsset.mp4",
                "event_index": 1,
                "confidence_score": 0.5356,
                "confidence_tier": "review_only",
                "skip_reason": "Skipped by tier policy: review_only",
            }
        ],
    }


def test_different_product_types_for_promoted_outputs() -> None:
    cfg = PipelineConfig(
        review_promoted_enabled_product_types=["localized_action_clip", "celebration_clip", "replay_like_candidate"],
        review_promoted_allow_replay_like_output=False,
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    policy = orchestrator._review_promoted_policy()
    assert policy["enabled_product_types"] == ["localized_action_clip", "celebration_clip"]


def test_different_caption_preset_and_clip_length_bias_propagation() -> None:
    cfg = PipelineConfig(
        review_promoted_caption_preset="all_white",
        review_promoted_clip_length_bias="shorter",
        review_promoted_caption_tone_style_mode="broadcast",
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    policy = orchestrator._review_promoted_policy()
    assert policy["caption_preset_used"] == "all_white"
    assert policy["clip_length_bias_used"] == "shorter"
    assert policy["caption_tone_style_mode_used"] == "broadcast"


def test_summary_propagation() -> None:
    root = Path("temp_batch35_review_policy")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "asset_001" / "events" / "event_001" / "clips").mkdir(parents=True, exist_ok=True)

    cfg = PipelineConfig(
        allow_review_approved_promotion=False,
        review_promoted_enabled_product_types=["localized_action_clip"],
        review_promoted_caption_preset="all_white",
        review_promoted_clip_length_bias="shorter",
        review_promoted_caption_tone_style_mode="broadcast",
        review_decision_overrides=[
            {
                "asset_path": "input/SecondAsset.mp4",
                "event_index": 1,
                "review_decision": "approved_for_render",
                "decision_reason": "manual_override",
            }
        ],
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    summary = orchestrator._run_review_decision_layer(
        job_dir=root,
        review_queue_summary=_review_queue_summary(root),
        review_packet_summary=_review_packet_summary(),
    )
    saved = json.loads((root / "review_decision_summary.json").read_text(encoding="utf-8"))
    applied = saved["review_decisions"][0]["review_promotion_render_policy_applied"]
    assert applied["caption_preset_used"] == "all_white"
    assert applied["clip_length_bias_used"] == "shorter"
    assert summary["review_decisions"][0]["products_suppressed_under_review_promotion"] != []


def test_continued_separation_from_trusted_baseline_outputs() -> None:
    cfg = PipelineConfig()
    orchestrator = FootballPipelineOrchestrator(cfg)
    assert orchestrator._trust_group_folder_name("trusted_baseline") != orchestrator._trust_group_folder_name("review_promoted")


if __name__ == "__main__":
    test_different_product_types_for_promoted_outputs()
    test_different_caption_preset_and_clip_length_bias_propagation()
    test_summary_propagation()
    test_continued_separation_from_trusted_baseline_outputs()
    print("PASS: test_batch35_review_promotion_policy")
