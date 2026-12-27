import json
import shutil
from pathlib import Path

from football_pipeline.confidence_tiering import resolve_render_policy
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_cross_asset_validation_summary, write_match_render_summary


def test_high_confidence_auto_render() -> None:
    cfg = PipelineConfig()
    policy = resolve_render_policy(confidence_tier="high_confidence", config=cfg)
    assert policy["final_render_status"] == "rendered"
    assert policy["render_policy_applied"] == "high_confidence_auto_render"


def test_review_only_configurable_behavior() -> None:
    cfg_skip = PipelineConfig(render_review_tier_events=False)
    skip_policy = resolve_render_policy(confidence_tier="review_only", config=cfg_skip)
    assert skip_policy["final_render_status"] == "skipped"

    cfg_render = PipelineConfig(render_review_tier_events=True)
    render_policy = resolve_render_policy(confidence_tier="review_only", config=cfg_render)
    assert render_policy["final_render_status"] == "rendered"


def test_reject_default_skip_and_forced_render() -> None:
    cfg_default = PipelineConfig()
    default_policy = resolve_render_policy(confidence_tier="reject", config=cfg_default)
    assert default_policy["final_render_status"] == "skipped"
    assert default_policy["skip_reason"] == "Skipped by tier policy: reject"

    cfg_forced = PipelineConfig(force_render_reject_tier_events=True)
    forced_policy = resolve_render_policy(confidence_tier="reject", config=cfg_forced)
    assert forced_policy["final_render_status"] == "rendered"
    assert forced_policy["render_policy_applied"] == "reject_forced_render"


def test_summary_propagation() -> None:
    root = Path("temp_batch30_render_policy")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    match_summary = {
        "processed_events": [
            {
                "event_index": 0,
                "confidence_tier": "reject",
                "render_policy_applied": "reject_default_skip",
                "final_render_status": "skipped",
                "skip_reason": "Skipped by tier policy: reject",
            }
        ],
        "skipped_events": [
            {
                "event_index": 0,
                "reason": "Skipped by tier policy: reject",
            }
        ],
    }
    cross_asset_summary = {
        "asset_results": [
            {
                "asset_path": "input/Sporting.mp4",
                "event_confidence_tiers": [
                    {
                        "event_index": 0,
                        "confidence_tier": "reject",
                        "render_policy_applied": "reject_default_skip",
                        "final_render_status": "skipped",
                        "skip_reason": "Skipped by tier policy: reject",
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
    assert saved_match["processed_events"][0]["final_render_status"] == "skipped"
    assert saved_cross["asset_results"][0]["event_confidence_tiers"][0]["render_policy_applied"] == "reject_default_skip"


if __name__ == "__main__":
    test_high_confidence_auto_render()
    test_review_only_configurable_behavior()
    test_reject_default_skip_and_forced_render()
    test_summary_propagation()
    print("PASS: test_batch30_render_policy_gating")
