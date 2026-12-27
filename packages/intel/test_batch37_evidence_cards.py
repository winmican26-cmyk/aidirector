import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.evidence_cards import build_event_evidence_card, with_evidence_card_overrides
from football_pipeline.io import write_match_render_summary
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _sample_evidence_card(*, trust_class: str = "trusted_baseline", render_status: str = "rendered", review_decision=None):
    return build_event_evidence_card(
        asset="input/Sporting.mp4",
        event_index=0,
        event_confidence={
            "raw_confidence_score": 0.8037,
            "confidence_tier": "high_confidence",
            "confidence_rationale": "score_change=0.840, action=0.836, reaction=0.593, replay=0.894",
            "component_breakdown": {
                "score_change_confirmation_strength": 0.84,
                "action_localization_quality": 0.836,
                "reaction_refinement_quality": 0.593,
                "replay_like_support": 0.894,
                "blocker_count": 0,
            },
        },
        confirmed_score_change={
            "previous_score": "0-0",
            "new_score": "1-0",
            "confidence_score": 0.84,
            "transition_type": "strong",
            "detected_at": 123.0,
            "confirmed_at": 127.0,
            "notes": ["stable scoreboard transition"],
        },
        clip_products={
            "localized_action_clip": {
                "product_type": "localized_action_clip",
                "start_time": 118.0,
                "end_time": 126.0,
                "duration_seconds": 8.0,
                "final_score": 0.836,
                "rationale": "action window stays tight around the finish",
            }
        },
        reaction_refinement={
            "celebration_clip_selected": {
                "product_type": "celebration_clip",
                "start_time": 127.0,
                "end_time": 139.0,
                "duration_seconds": 12.0,
                "final_score": 0.593,
                "rationale": "reaction tail holds up after confirmation",
            }
        },
        replay_clustering={
            "replay_like_candidate": {
                "start_time": 140.0,
                "end_time": 148.0,
                "window_duration_seconds": 8.0,
                "replay_rank": 1,
                "replay_like_score": 0.894,
                "why_it_scored": "replay-like cluster has delayed cut burst support",
            }
        },
        blockers={},
        render_status=render_status,
        review_decision=review_decision,
        trust_class=trust_class,
        verbosity_mode="compact",
    )


def test_evidence_card_generation() -> None:
    card = _sample_evidence_card()
    assert card["asset"] == "input/Sporting.mp4"
    assert card["event_index"] == 0
    assert card["confidence_tier"] == "high_confidence"
    assert card["score_change_evidence_summary"]["summary"] == "0-0 -> 1-0 (strong transition)"
    assert card["action_evidence_summary"]["score"] == 0.836
    assert card["reaction_evidence_summary"]["score"] == 0.593
    assert card["replay_like_evidence_summary"]["score"] == 0.894
    assert card["trust_class"] == "trusted_baseline"


def test_blocker_inclusion() -> None:
    card = build_event_evidence_card(
        asset="input/SecondAsset.mp4",
        event_index=1,
        event_confidence={"raw_confidence_score": 0.3, "confidence_tier": "reject"},
        confirmed_score_change={},
        clip_products={},
        reaction_refinement={},
        replay_clustering={},
        blockers={"reaction_refinement": "collapsed to the same reaction sub-window", "smart_crop": None},
        render_status="skipped",
        review_decision=None,
        trust_class="skipped_not_rendered",
    )
    assert card["blockers"] == ["reaction_refinement: collapsed to the same reaction sub-window"]


def test_summary_propagation_and_consistency() -> None:
    root = Path("temp_batch37_evidence_summary")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    trusted_card = _sample_evidence_card()
    promoted_card = with_evidence_card_overrides(
        _sample_evidence_card(trust_class="skipped_not_rendered", render_status="skipped"),
        render_status="review_promoted_emitted",
        review_decision="approved_for_render",
        trust_class="review_promoted",
    )
    skipped_card = with_evidence_card_overrides(
        _sample_evidence_card(trust_class="skipped_not_rendered", render_status="skipped"),
        render_status="skipped",
        review_decision="remain_review_only",
        trust_class="skipped_not_rendered",
    )

    match_summary_path = root / "asset_000" / "match_render_summary.json"
    match_summary_path.parent.mkdir(parents=True, exist_ok=True)
    write_match_render_summary(
        match_summary_path,
        {
            "processed_events": [
                {
                    "event_index": 0,
                    "confidence_tier": "high_confidence",
                    "outputs_generated": [
                        {
                            "packaged_output_path": "temp_batch37_evidence_summary/asset_000/final_delivery/trusted.mp4",
                            "trust_class": "trusted_baseline",
                            "trust_label_applied": "explicit",
                            "output_group": "trusted_baseline_outputs",
                        }
                    ],
                    "event_evidence_card": trusted_card,
                }
            ]
        },
    )

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    cross_asset_summary = {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "asset_results": [
            {
                "asset_path": "input/Sporting.mp4",
                "match_render_summary_path": str(match_summary_path),
            }
        ],
    }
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
                        "promoted_output_path": "temp_batch37_evidence_summary/review_promotions/review_promoted_output.mp4",
                    }
                ],
                "review_promotion_render_policy_applied": {"enabled_product_types": ["localized_action_clip"]},
                "products_emitted_under_review_promotion": ["localized_action_clip"],
                "products_suppressed_under_review_promotion": [],
                "event_evidence_card": promoted_card,
            },
            {
                "asset": "input/SecondAsset.mp4",
                "event_index": 2,
                "confidence_tier": "reject",
                "review_decision": "remain_review_only",
                "trust_class": "skipped_not_rendered",
                "promoted_outputs": [],
                "event_evidence_card": skipped_card,
            },
        ]
    }

    trust_summary = orchestrator._run_trust_labeled_delivery_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        review_decision_summary=review_decision_summary,
    )
    cards_summary = orchestrator._summarize_event_evidence_cards(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        review_decision_summary=review_decision_summary,
    )

    assert trust_summary["trusted_baseline_outputs"][0]["event_evidence_card"]["trust_class"] == "trusted_baseline"
    assert trust_summary["review_promoted_outputs"][0]["event_evidence_card"]["trust_class"] == "review_promoted"
    assert len(cards_summary["event_evidence_cards"]) == 3


def test_review_output_propagation() -> None:
    root = Path("temp_batch37_review_outputs")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cfg = PipelineConfig(
        include_evidence_cards_in_review_outputs=True,
        allow_review_approved_promotion=False,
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
    review_queue_summary = {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "skipped_events_collected": [
            {
                "asset_path": "input/SecondAsset.mp4",
                "event_index": 1,
                "confidence_score": 0.5356,
                "confidence_tier": "review_only",
                "confidence_rationale": "score_change=0.490, action=0.495, reaction=0.529, replay=0.829",
                "skip_reason": "Skipped by tier policy: review_only",
                "review_materials_included": {"candidate_summary": {}},
                "relationship_to_main_summaries": {},
                "event_evidence_card": with_evidence_card_overrides(
                    _sample_evidence_card(trust_class="skipped_not_rendered", render_status="skipped"),
                    render_status="skipped",
                    trust_class="skipped_not_rendered",
                ),
            }
        ],
        "relationship_to_main_summaries": {},
    }
    review_packet_summary = {
        "assets_tested": ["input/Sporting.mp4", "input/SecondAsset.mp4"],
        "review_packets": [
            {
                "asset": "input/SecondAsset.mp4",
                "event_index": 1,
            }
        ],
    }

    summary = orchestrator._run_review_decision_layer(
        job_dir=root,
        review_queue_summary=review_queue_summary,
        review_packet_summary=review_packet_summary,
    )
    saved_packets = json.loads((root / "review_packet_summary.json").read_text(encoding="utf-8"))

    assert summary["review_decisions"][0]["event_evidence_card"]["review_decision"] == "approved_for_render"
    assert summary["review_decisions"][0]["event_evidence_card"]["trust_class"] == "skipped_not_rendered"
    assert saved_packets["review_packets"][0]["event_evidence_card"]["review_decision"] == "approved_for_render"


if __name__ == "__main__":
    test_evidence_card_generation()
    test_blocker_inclusion()
    test_summary_propagation_and_consistency()
    test_review_output_propagation()
    print("PASS: test_batch37_evidence_cards")
