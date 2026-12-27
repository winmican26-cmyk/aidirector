import json
import shutil
from pathlib import Path

from football_pipeline.confidence_tiering import score_event_confidence
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_cross_asset_validation_summary, write_match_render_summary


def test_tier_assignment_and_threshold_behavior() -> None:
    cfg = PipelineConfig(
        high_confidence_threshold=0.75,
        medium_confidence_threshold=0.55,
        review_confidence_threshold=0.35,
    )
    high = score_event_confidence(
        confirmed_score_change={"confidence_score": 0.9},
        clip_products={"localized_action_clip": {"final_score": 0.8}},
        reaction_refinement={"celebration_clip_selected": {"final_score": 0.7}},
        replay_clustering={"replay_like_candidate": {"replay_like_score": 0.6}},
        final_render_manifest={"blockers": {}},
        config=cfg,
    )
    review = score_event_confidence(
        confirmed_score_change={"confidence_score": 0.38},
        clip_products={"localized_action_clip": {"final_score": 0.45}},
        reaction_refinement={"celebration_clip_selected": {"final_score": 0.25}, "blocker": "Celebration and aftermath_or_replay still collapsed to the same reaction sub-window."},
        replay_clustering={"replay_like_candidate": {"replay_like_score": 0.2}},
        final_render_manifest={"blockers": {"reaction_refinement": "collapsed"}},
        config=cfg,
    )
    assert high["confidence_tier"] == "high_confidence"
    assert review["confidence_tier"] in {"review_only", "reject"}
    assert "score_change=" in high["confidence_rationale"]


def test_summary_propagation() -> None:
    root = Path("temp_batch29_confidence")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_summary = {
        "processed_events": [
            {
                "event_index": 0,
                "raw_confidence_score": 0.8123,
                "confidence_tier": "high_confidence",
                "confidence_rationale": "score_change=0.840, action=0.836",
                "render_decision": "rendered",
            }
        ]
    }
    cross_asset_summary = {
        "asset_results": [
            {
                "asset_path": "input/Sporting.mp4",
                "event_confidence_tiers": [
                    {
                        "event_index": 0,
                        "raw_confidence_score": 0.8123,
                        "confidence_tier": "high_confidence",
                        "confidence_rationale": "score_change=0.840, action=0.836",
                        "render_decision": "rendered",
                    }
                ],
            }
        ]
    }
    match_path = root / "match_render_summary.json"
    cross_path = root / "cross_asset_validation_summary.json"
    write_match_render_summary(match_path, match_summary)
    write_cross_asset_validation_summary(cross_path, cross_asset_summary)
    saved_match = json.loads(match_path.read_text(encoding="utf-8"))
    saved_cross = json.loads(cross_path.read_text(encoding="utf-8"))
    assert saved_match["processed_events"][0]["confidence_tier"] == "high_confidence"
    assert saved_cross["asset_results"][0]["event_confidence_tiers"][0]["render_decision"] == "rendered"


if __name__ == "__main__":
    test_tier_assignment_and_threshold_behavior()
    test_summary_propagation()
    print("PASS: test_batch29_confidence_tiering")
