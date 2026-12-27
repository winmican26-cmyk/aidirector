import json
import shutil
import zipfile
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
        "max_final_exports": 3,
        "bulk_export_enabled": True,
        "bulk_export_naming_mode": "ranked_bundle",
        "review_promoted_sequences_eligible_for_final_export": True,
        "enable_final_export_diversity_policy": True,
        "max_exports_per_candidate_source": 1,
        "max_review_promoted_exports": 1,
        "minimum_trusted_baseline_exports": 1,
        "diversity_penalty_mode": "soft_cap",
        "diversity_selection_mode": "strict_caps",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_diversity_selection_is_deterministic_and_explicit() -> None:
    root = Path("temp_batch59_export_diversity")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    goal_a = root / "goal_a.mp4"
    goal_b = root / "goal_b.mp4"
    near_miss_review = root / "near_miss_review.mp4"
    dribble_review = root / "dribble_review.mp4"
    dribble = root / "dribble.mp4"
    _make_clip(goal_a, (40, 120, 40))
    _make_clip(goal_b, (60, 140, 60))
    _make_clip(near_miss_review, (120, 40, 40))
    _make_clip(dribble_review, (140, 60, 60))
    _make_clip(dribble, (40, 40, 120))

    ranking_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "ranked_final_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "merged_short_path": str(goal_a),
                "final_sequence_score": 0.95,
                "score_breakdown": {"payoff_strength": 1.0},
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "ranking_order": 1,
                "downstream_event_used": {"downstream_event_type": "goal_event"},
                "candidate_source": "event_sequence",
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 1,
                "event_index": 1,
                "merged_short_path": str(goal_b),
                "final_sequence_score": 0.93,
                "score_breakdown": {"payoff_strength": 1.0},
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "ranking_order": 2,
                "downstream_event_used": {"downstream_event_type": "goal_event"},
                "candidate_source": "event_sequence",
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 2,
                "event_index": 2,
                "merged_short_path": str(near_miss_review),
                "final_sequence_score": 0.92,
                "score_breakdown": {"payoff_strength": 0.78},
                "trust_class_summary": ["build_up_candidate", "review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 3,
                "downstream_event_used": {"downstream_event_type": "near_miss_candidate"},
                "candidate_source": "event_sequence",
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 3,
                "event_index": 3,
                "merged_short_path": str(dribble_review),
                "final_sequence_score": 0.91,
                "score_breakdown": {"peak_strength": 0.96},
                "trust_class_summary": ["review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 4,
                "downstream_event_used": {"downstream_event_type": "dribble_sequence_candidate"},
                "candidate_source": "dribble_sequence",
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 4,
                "event_index": 4,
                "merged_short_path": str(dribble),
                "final_sequence_score": 0.9,
                "score_breakdown": {"peak_strength": 1.0},
                "trust_class_summary": ["dribble_sequence_candidate"],
                "review_decision_summary": None,
                "ranking_order": 5,
                "downstream_event_used": {"downstream_event_type": "dribble_sequence_candidate"},
                "candidate_source": "dribble_sequence",
            },
        ],
    }
    (root / "final_sequence_ranking_summary.json").write_text(json.dumps(ranking_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_merge_summary.json").write_text(json.dumps({"merged_sequences": []}, indent=2), encoding="utf-8")
    (root / "dribble_sequence_ranking_summary.json").write_text(json.dumps({"ranked_dribble_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_final_export_selection_summary(
        job_dir=root,
        final_sequence_ranking_summary=ranking_summary,
    )

    saved = json.loads((root / "final_export_selection_summary.json").read_text(encoding="utf-8"))
    diversity = json.loads((root / "final_export_diversity_summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "final_export_manifest.json").read_text(encoding="utf-8"))

    assert [item["ranking_order"] for item in saved["selected_sequences"]] == [1, 3, 5]
    assert saved["selected_sequences"][0]["event_family"] == "goal_sequence"
    assert saved["selected_sequences"][1]["event_family"] == "non_goal_sequence"
    assert saved["selected_sequences"][2]["event_family"] == "dribble_sequence"
    assert saved["selected_sequences"][0]["diversity_policy_applied"] in {
        "minimum_trusted_baseline_reservation",
        "rank_plus_diversity_policy",
    }
    assert saved["selected_sequences"][1]["diversity_policy_applied"] == "rank_plus_diversity_policy"
    assert saved["selected_sequences"][2]["candidate_source"] == "dribble_sequence"

    reasons = {item["ranking_order"]: item["reason"] for item in saved["excluded_sequences"]}
    assert reasons[2] == "candidate_source_diversity_cap_reached"
    assert reasons[4] == "max_review_promoted_exports_reached"
    assert saved["diversity_policy_applied"] is True
    assert saved["diversity_selection_mode"] == "strict_caps"
    assert Path(saved["bulk_export_path"]).exists()
    with zipfile.ZipFile(saved["bulk_export_path"], "r") as archive:
        assert len(archive.namelist()) == 3

    assert diversity["selected_candidates"][2]["candidate_source"] == "dribble_sequence"
    assert manifest["selected_outputs"][2]["candidate_source"] == "dribble_sequence"
    assert manifest["selected_outputs"][0]["diversity_reason"] is not None
    assert summary["selected_sequences"][0]["ranking_order"] == 1


if __name__ == "__main__":
    test_diversity_selection_is_deterministic_and_explicit()
    print("PASS: test_batch59_export_diversity")
