import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_non_goal_render_summary, write_trust_labeled_delivery_summary
from football_pipeline.non_goal_ranking import rank_non_goal_candidates
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_non_goal_event_detection=True,
        max_non_goal_outputs=2,
        non_goal_min_render_threshold=0.7,
        non_goal_use_type_specific_thresholds=True,
        save_candidate_min_render_threshold=0.72,
        near_miss_candidate_min_render_threshold=0.78,
        non_goal_ranking_audio_weight=0.18,
        non_goal_ranking_motion_weight=0.14,
        non_goal_ranking_shot_change_weight=0.18,
        non_goal_ranking_replay_like_support_weight=0.15,
        non_goal_ranking_confidence_weight=0.35,
    )


def _candidates():
    return [
        {
            "asset": "input/Sporting.mp4",
            "event_index": 0,
            "event_type": "save_candidate",
            "start_time": 12.0,
            "end_time": 20.0,
            "raw_score": 0.9,
            "raw_confidence_score": 0.9,
            "confidence_tier": "high_confidence",
            "evidence_breakdown": {
                "audio_peak_score": 0.95,
                "motion_spike_score": 0.8,
                "shot_change_score": 0.82,
                "replay_like_support_score": 0.78,
            },
            "event_evidence_card": {"trust_class": "non_goal_candidate"},
        },
        {
            "asset": "input/Sporting.mp4",
            "event_index": 1,
            "event_type": "near_miss_candidate",
            "start_time": 30.0,
            "end_time": 38.0,
            "raw_score": 0.88,
            "raw_confidence_score": 0.88,
            "confidence_tier": "high_confidence",
            "evidence_breakdown": {
                "audio_peak_score": 0.85,
                "motion_spike_score": 0.76,
                "shot_change_score": 0.8,
                "replay_like_support_score": 0.55,
            },
            "event_evidence_card": {"trust_class": "non_goal_candidate"},
        },
        {
            "asset": "input/Sporting.mp4",
            "event_index": 2,
            "event_type": "near_miss_candidate",
            "start_time": 50.0,
            "end_time": 58.0,
            "raw_score": 0.61,
            "raw_confidence_score": 0.61,
            "confidence_tier": "medium_confidence",
            "evidence_breakdown": {
                "audio_peak_score": 0.6,
                "motion_spike_score": 0.6,
                "shot_change_score": 0.58,
                "replay_like_support_score": 0.42,
            },
            "event_evidence_card": {"trust_class": "non_goal_candidate"},
        },
    ]


def test_deterministic_ranking() -> None:
    result = rank_non_goal_candidates(candidates=_candidates(), config=_cfg())
    ranked = result["ranked_candidates"]
    assert [item["event_index"] for item in ranked] == [0, 1, 2]
    assert ranked[0]["render_selected"] is True
    assert ranked[1]["render_selected"] is True
    assert ranked[2]["render_selected"] is False


def test_output_thresholding() -> None:
    result = rank_non_goal_candidates(candidates=_candidates(), config=_cfg())
    ranked = result["ranked_candidates"]
    assert ranked[2]["render_suppressed_reason"] == "below_non_goal_render_threshold"
    assert ranked[1]["render_threshold_applied"] == 0.78


def test_summary_writing() -> None:
    root = Path("temp_batch39_non_goal_summary")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "assets_tested": ["input/Sporting.mp4"],
        "candidates_rendered": [{"event_type": "save_candidate", "product_type": "save_candidate_clip"}],
    }
    write_non_goal_render_summary(root / "non_goal_render_summary.json", payload)
    saved = json.loads((root / "non_goal_render_summary.json").read_text(encoding="utf-8"))
    assert saved["candidates_rendered"][0]["product_type"] == "save_candidate_clip"


def test_separation_from_goal_outputs() -> None:
    root = Path("temp_batch39_orchestrator")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    write_trust_labeled_delivery_summary(
        root / "trust_labeled_delivery_summary.json",
        {
            "trusted_baseline_outputs": [
                {"trust_class": "trusted_baseline", "final_output_path": "trusted/path.mp4"}
            ],
            "review_promoted_outputs": [],
        },
    )
    orchestrator = FootballPipelineOrchestrator(_cfg())
    summary = orchestrator._run_non_goal_render_summary(
        job_dir=root,
        cross_asset_summary={"assets_tested": ["input/Sporting.mp4"]},
        non_goal_event_summary={
            "asset_summaries": [
                {
                    "asset_used": "input/Sporting.mp4",
                    "candidate_events_found": _candidates()[:2],
                    "blockers": [],
                }
            ]
        },
    )
    rendered = summary["candidates_rendered"]
    assert len(rendered) == 2
    assert all(item["trust_class"] == "non_goal_candidate" for item in rendered)
    assert all("non_goal_candidate_outputs" in str(item["exported_path"]) for item in rendered)
    trusted = json.loads((root / "trust_labeled_delivery_summary.json").read_text(encoding="utf-8"))
    assert len(trusted["trusted_baseline_outputs"]) == 1
    assert trusted["trusted_baseline_outputs"][0]["trust_class"] == "trusted_baseline"


if __name__ == "__main__":
    test_deterministic_ranking()
    test_output_thresholding()
    test_summary_writing()
    test_separation_from_goal_outputs()
    print("PASS: test_batch39_non_goal_ranking")
