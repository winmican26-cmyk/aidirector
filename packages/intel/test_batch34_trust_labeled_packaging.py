import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def test_trusted_baseline_naming() -> None:
    cfg = PipelineConfig(
        trust_label_mode="explicit",
        trust_label_location_mode="folders_and_filenames",
        trusted_output_naming_pattern="trusted_baseline__{original_name}",
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    name = orchestrator._apply_trust_labeled_name(
        original_name="localized_action_clip_9x16_captioned.mp4",
        product_type="localized_action_clip",
        trust_class="trusted_baseline",
    )
    assert name.startswith("trusted_baseline__")


def test_review_promoted_naming() -> None:
    cfg = PipelineConfig(
        trust_label_mode="explicit",
        trust_label_location_mode="folders_and_filenames",
        review_promoted_output_naming_pattern="review_promoted__{original_name}",
    )
    orchestrator = FootballPipelineOrchestrator(cfg)
    name = orchestrator._apply_trust_labeled_name(
        original_name="AFC Bournemouth vs Manchester United_event_001_localized_action_clip.mp4",
        product_type="review_promoted_event",
        trust_class="review_promoted",
    )
    assert name.startswith("review_promoted__")


def test_summary_propagation_and_output_groups() -> None:
    root = Path("temp_batch34_trust_summary")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cross_asset_summary = {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "asset_results": [
            {
                "asset_path": "input/Sporting.mp4",
                "match_render_summary_path": str(root / "asset_000" / "match_render_summary.json"),
            }
        ],
    }
    match_path = root / "asset_000" / "match_render_summary.json"
    match_path.parent.mkdir(parents=True, exist_ok=True)
    match_path.write_text(
        json.dumps(
            {
                "processed_events": [
                    {
                        "event_index": 0,
                        "confidence_tier": "high_confidence",
                        "outputs_generated": [
                            {
                                "packaged_output_path": "final_delivery/final_outputs/trusted_baseline_outputs/trusted_baseline__clip.mp4",
                                "trust_class": "trusted_baseline",
                                "trust_label_applied": "explicit",
                                "output_group": "trusted_baseline_outputs",
                            }
                        ],
                    }
                ]
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    review_decision_summary = {
        "review_decisions": [
            {
                "asset": "input/SecondAsset.mp4",
                "event_index": 1,
                "confidence_tier": "review_only",
                "review_decision": "approved_for_render",
                "trust_class": "review_promoted",
                "trust_label_applied": "explicit",
                "output_group": "review_promoted_outputs",
                "promoted_outputs": [
                    {
                        "product_type": "localized_action_clip",
                        "promoted_output_path": "review_promotions/review_promoted_outputs/review_promoted__clip.mp4",
                    }
                ],
            }
        ]
    }

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    summary = orchestrator._run_trust_labeled_delivery_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        review_decision_summary=review_decision_summary,
    )
    saved = json.loads((root / "trust_labeled_delivery_summary.json").read_text(encoding="utf-8"))

    assert summary["trusted_baseline_outputs"][0]["output_group"] == "trusted_baseline_outputs"
    assert summary["review_promoted_outputs"][0]["output_group"] == "review_promoted_outputs"
    assert saved["review_promoted_outputs"][0]["trust_class"] == "review_promoted"


def test_deterministic_group_separation() -> None:
    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    assert orchestrator._trust_group_folder_name("trusted_baseline") != orchestrator._trust_group_folder_name("review_promoted")


if __name__ == "__main__":
    test_trusted_baseline_naming()
    test_review_promoted_naming()
    test_summary_propagation_and_output_groups()
    test_deterministic_group_separation()
    print("PASS: test_batch34_trust_labeled_packaging")
