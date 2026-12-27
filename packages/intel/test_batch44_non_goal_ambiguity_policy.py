import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_non_goal_event_summary
from football_pipeline.non_goal_ranking import rank_non_goal_candidates
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "enable_non_goal_event_detection": True,
        "max_non_goal_outputs": 2,
        "non_goal_min_render_threshold": 0.7,
        "non_goal_use_type_specific_thresholds": True,
        "save_candidate_min_render_threshold": 0.72,
        "near_miss_candidate_min_render_threshold": 0.78,
        "blocked_shot_candidate_min_render_threshold": 0.75,
        "non_goal_ranking_audio_weight": 0.18,
        "non_goal_ranking_motion_weight": 0.14,
        "non_goal_ranking_shot_change_weight": 0.18,
        "non_goal_ranking_replay_like_support_weight": 0.15,
        "non_goal_ranking_confidence_weight": 0.35,
        "non_goal_ambiguity_render_penalty": 0.08,
        "non_goal_ambiguity_review_threshold": 0.68,
        "non_goal_render_ambiguous_events": False,
        "non_goal_ambiguous_events_default_to_review": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def _candidate(*, event_index: int, event_type: str, score: float, ambiguous: bool, margin: float) -> dict:
    return {
        "asset": "input/Sporting.mp4",
        "event_index": event_index,
        "event_type": event_type,
        "assigned_label": event_type,
        "start_time": float(event_index * 10),
        "end_time": float(event_index * 10 + 8),
        "raw_score": score,
        "raw_confidence_score": score,
        "confidence_tier": "high_confidence" if score >= 0.85 else "medium_confidence",
        "label_rationale": f"{event_type} rationale",
        "label_scores": {
            "save_candidate_score": 0.72,
            "near_miss_candidate_score": 0.68,
            "blocked_shot_candidate_score": 0.66,
        },
        "label_margin": margin,
        "label_ambiguous": ambiguous,
        "ambiguity_state": "ambiguous" if ambiguous else "clear",
        "evidence_breakdown": {
            "audio_peak_score": 0.9 if event_type == "save_candidate" else 0.86,
            "motion_spike_score": 0.75,
            "shot_change_score": 0.78,
            "replay_like_support_score": 0.8 if event_type == "save_candidate" else 0.52,
        },
        "blocker": "non_goal_label_margin_is_weak" if ambiguous else None,
        "event_evidence_card": {"trust_class": "non_goal_candidate"},
    }


def test_ambiguity_penalty_and_review_routing() -> None:
    cfg = _cfg()
    candidates = [
        _candidate(event_index=0, event_type="save_candidate", score=0.9, ambiguous=False, margin=0.18),
        _candidate(event_index=1, event_type="blocked_shot_candidate", score=0.9, ambiguous=True, margin=0.02),
    ]
    result = rank_non_goal_candidates(candidates=candidates, config=cfg)
    ranked = result["ranked_candidates"]

    assert ranked[0]["event_type"] == "save_candidate"
    assert ranked[0]["render_selected"] is True
    assert ranked[0]["final_status"] == "rendered"

    ambiguous = next(item for item in ranked if item["event_type"] == "blocked_shot_candidate")
    assert ambiguous["ambiguity_penalty_applied"] == cfg.non_goal_ambiguity_render_penalty
    assert ambiguous["render_selected"] is False
    assert ambiguous["review_selected"] is True
    assert ambiguous["ambiguity_policy_applied"] == "ambiguity_review_first_route"
    assert ambiguous["final_status"] == "review"


def test_deterministic_final_status_and_summary_propagation() -> None:
    cfg = _cfg()
    candidates = [
        _candidate(event_index=0, event_type="save_candidate", score=0.9, ambiguous=False, margin=0.18),
        _candidate(event_index=1, event_type="blocked_shot_candidate", score=0.9, ambiguous=True, margin=0.02),
    ]
    first = rank_non_goal_candidates(candidates=candidates, config=cfg)
    second = rank_non_goal_candidates(candidates=candidates, config=cfg)
    assert [item["final_status"] for item in first["ranked_candidates"]] == [
        item["final_status"] for item in second["ranked_candidates"]
    ]

    root = Path("temp_batch44_non_goal_policy")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    write_non_goal_event_summary(
        root / "non_goal_event_summary.json",
        {
            "assets_tested": ["input/Sporting.mp4"],
            "asset_summaries": [
                {
                    "asset_used": "input/Sporting.mp4",
                    "candidate_events_found": candidates,
                    "blockers": [],
                }
            ],
            "candidate_events_found": candidates,
        },
    )

    orchestrator = FootballPipelineOrchestrator(cfg)
    summary = orchestrator._run_non_goal_render_summary(
        job_dir=root,
        cross_asset_summary={"assets_tested": ["input/Sporting.mp4"]},
        non_goal_event_summary={
            "asset_summaries": [
                {
                    "asset_used": "input/Sporting.mp4",
                    "candidate_events_found": candidates,
                    "blockers": [],
                }
            ]
        },
    )
    saved = json.loads((root / "non_goal_render_summary.json").read_text(encoding="utf-8"))

    assert len(summary["candidates_rendered"]) == 1
    assert len(summary["candidates_routed_to_review"]) == 1
    assert summary["candidates_routed_to_review"][0]["final_status"] == "review"
    assert summary["candidates_routed_to_review"][0]["ambiguity_policy_applied"] == "ambiguity_review_first_route"
    assert saved["candidates_considered"][1]["label_ambiguous"] is True
    assert saved["candidates_considered"][1]["final_status"] == "review"
    assert saved["candidates_considered"][1]["ambiguity_policy_applied"] == "ambiguity_review_first_route"


if __name__ == "__main__":
    test_ambiguity_penalty_and_review_routing()
    test_deterministic_final_status_and_summary_propagation()
    print("PASS: test_batch44_non_goal_ambiguity_policy")
