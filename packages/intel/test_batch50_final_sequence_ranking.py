import json
import shutil
import uuid
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_clip(path: Path, color: tuple[int, int, int], frames: int = 36) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for _ in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = color
        writer.write(frame)
    writer.release()


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "max_final_sequence_outputs": 3,
        "minimum_final_sequence_score": 0.0,
        "trust_tier_affects_final_sequence_ranking": True,
        "review_promoted_sequences_rank_below_trusted_baseline": True,
        "target_merged_sequence_duration": 7.0,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_final_sequence_ranking_is_deterministic_and_trust_aware() -> None:
    root = Path(f"temp_batch50_final_sequence_ranking_{uuid.uuid4().hex[:8]}")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    goal_clip = root / "goal_merged.mp4"
    non_goal_clip = root / "non_goal_merged.mp4"
    _make_clip(goal_clip, (50, 140, 50), frames=84)
    _make_clip(non_goal_clip, (140, 50, 50), frames=84)

    merge_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "merged_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "downstream_event_used": {"event_index": 0, "downstream_event_type": "goal_event"},
                "merged_output_path": str(goal_clip),
                "merged_duration_seconds": 7.0,
                "pacing_mode": "balanced",
                "setup_component_used": {"product_type": "build_up_candidate_clip"},
                "payoff_component_used": {"product_type": "localized_action_clip"},
                "reaction_components_used": [{"product_type": "celebration_clip"}],
                "components_used_in_merge": [
                    {"product_type": "build_up_candidate_clip"},
                    {"product_type": "localized_action_clip"},
                    {"product_type": "celebration_clip"},
                ],
                "suppressed_components": [],
                "replay_like_included": False,
                "replay_like_reason": "reaction_budget_exhausted",
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "blocker": None,
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 1,
                "event_index": 1,
                "downstream_event_used": {"event_index": 1, "downstream_event_type": "near_miss_candidate"},
                "merged_output_path": str(non_goal_clip),
                "merged_duration_seconds": 7.0,
                "pacing_mode": "balanced",
                "setup_component_used": {"product_type": "build_up_candidate_clip"},
                "payoff_component_used": {"product_type": "near_miss_candidate_clip"},
                "reaction_components_used": [],
                "components_used_in_merge": [
                    {"product_type": "build_up_candidate_clip"},
                    {"product_type": "near_miss_candidate_clip"},
                ],
                "suppressed_components": [],
                "replay_like_included": False,
                "replay_like_reason": "no_replay_like_component_available",
                "trust_class_summary": ["build_up_candidate", "review_promoted"],
                "review_decision_summary": "approved_from_review",
                "blocker": None,
            },
        ],
    }
    (root / "event_sequence_merge_summary.json").write_text(json.dumps(merge_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_summary.json").write_text(json.dumps({"event_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_final_sequence_ranking_summary(
        job_dir=root,
        event_sequence_merge_summary=merge_summary,
    )
    saved = json.loads((root / "final_sequence_ranking_summary.json").read_text(encoding="utf-8"))

    assert len(summary["ranked_final_sequences"]) == 2
    ranked = saved["ranked_final_sequences"]
    assert ranked[0]["sequence_index"] == 0
    assert ranked[0]["ranking_order"] == 1
    assert ranked[1]["sequence_index"] == 1
    assert ranked[1]["ranking_order"] == 2
    assert ranked[0]["final_sequence_score"] > ranked[1]["final_sequence_score"]
    assert ranked[0]["trust_class_summary"] == ["build_up_candidate", "trusted_baseline"]
    assert ranked[1]["review_decision_summary"] == "approved_from_review"


def test_final_sequence_thresholding_and_summary_writing() -> None:
    root = Path(f"temp_batch50_final_sequence_threshold_{uuid.uuid4().hex[:8]}")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    weak_clip = root / "weak_merged.mp4"
    _make_clip(weak_clip, (60, 60, 120), frames=24)

    merge_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "merged_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "downstream_event_used": {"event_index": 0, "downstream_event_type": "blocked_shot_candidate"},
                "merged_output_path": str(weak_clip),
                "merged_duration_seconds": 2.0,
                "pacing_mode": "balanced",
                "setup_component_used": None,
                "payoff_component_used": {"product_type": "blocked_shot_candidate_clip"},
                "reaction_components_used": [],
                "components_used_in_merge": [{"product_type": "blocked_shot_candidate_clip"}],
                "suppressed_components": [{"product_type": "replay_like_candidate"}],
                "replay_like_included": False,
                "replay_like_reason": "replay_like_below_inclusion_threshold",
                "trust_class_summary": ["non_goal_candidate"],
                "review_decision_summary": None,
                "blocker": None,
            }
        ],
    }
    (root / "event_sequence_merge_summary.json").write_text(json.dumps(merge_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_summary.json").write_text(json.dumps({"event_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg(minimum_final_sequence_score=0.8))
    summary = orchestrator._run_final_sequence_ranking_summary(
        job_dir=root,
        event_sequence_merge_summary=merge_summary,
    )

    assert summary["ranked_final_sequences"] == []
    saved = json.loads((root / "final_sequence_ranking_summary.json").read_text(encoding="utf-8"))
    assert saved["ranked_final_sequences"] == []
    assert saved["config_used"]["minimum_final_sequence_score"] == 0.8


if __name__ == "__main__":
    test_final_sequence_ranking_is_deterministic_and_trust_aware()
    test_final_sequence_thresholding_and_summary_writing()
    print("PASS: test_batch50_final_sequence_ranking")
