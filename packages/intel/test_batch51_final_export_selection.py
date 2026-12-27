import json
import shutil
import uuid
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
        "max_final_exports": 2,
        "bulk_export_enabled": True,
        "bulk_export_naming_mode": "ranked_bundle",
        "review_promoted_sequences_eligible_for_final_export": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_top_n_selection_and_bulk_export_are_deterministic() -> None:
    root = Path(f"temp_batch51_final_export_selection_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)

    clips = [
        root / "rank1.mp4",
        root / "rank2.mp4",
        root / "rank3.mp4",
    ]
    _make_clip(clips[0], (20, 120, 20))
    _make_clip(clips[1], (120, 20, 20))
    _make_clip(clips[2], (20, 20, 120))

    ranking_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "ranked_final_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "merged_short_path": str(clips[0]),
                "final_sequence_score": 0.92,
                "score_breakdown": {"payoff_strength": 1.0},
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "ranking_order": 1,
                "downstream_event_used": {"downstream_event_type": "goal_event"},
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 1,
                "event_index": 1,
                "merged_short_path": str(clips[1]),
                "final_sequence_score": 0.77,
                "score_breakdown": {"payoff_strength": 0.78},
                "trust_class_summary": ["build_up_candidate", "review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 2,
                "downstream_event_used": {"downstream_event_type": "near_miss_candidate"},
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 2,
                "event_index": 2,
                "merged_short_path": str(clips[2]),
                "final_sequence_score": 0.61,
                "score_breakdown": {"payoff_strength": 0.70},
                "trust_class_summary": ["non_goal_candidate"],
                "review_decision_summary": None,
                "ranking_order": 3,
                "downstream_event_used": {"downstream_event_type": "blocked_shot_candidate"},
            },
        ],
    }
    (root / "final_sequence_ranking_summary.json").write_text(json.dumps(ranking_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_merge_summary.json").write_text(json.dumps({"merged_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_final_export_selection_summary(
        job_dir=root,
        final_sequence_ranking_summary=ranking_summary,
    )
    saved = json.loads((root / "final_export_selection_summary.json").read_text(encoding="utf-8"))

    assert len(summary["selected_sequences"]) == 2
    assert [item["ranking_order"] for item in saved["selected_sequences"]] == [1, 2]
    assert saved["excluded_sequences"][0]["ranking_order"] == 3
    assert saved["excluded_sequences"][0]["reason"] == "outside_top_n_final_export_limit"
    assert Path(saved["selected_sequences"][0]["individual_output_path"]).exists()
    assert Path(saved["selected_sequences"][1]["individual_output_path"]).exists()
    assert Path(saved["bulk_export_path"]).exists()
    with zipfile.ZipFile(saved["bulk_export_path"], "r") as archive:
        names = sorted(archive.namelist())
    assert len(names) == 2


def test_review_promoted_eligibility_and_threshold_interaction() -> None:
    root = Path(f"temp_batch51_final_export_review_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)

    trusted = root / "trusted.mp4"
    review = root / "review.mp4"
    _make_clip(trusted, (30, 120, 30))
    _make_clip(review, (120, 30, 30))

    ranking_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "ranked_final_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "merged_short_path": str(trusted),
                "final_sequence_score": 0.9,
                "score_breakdown": {"payoff_strength": 1.0},
                "trust_class_summary": ["trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "ranking_order": 1,
                "downstream_event_used": {"downstream_event_type": "goal_event"},
            },
            {
                "asset": str(root / "source.mp4"),
                "sequence_index": 1,
                "event_index": 1,
                "merged_short_path": str(review),
                "final_sequence_score": 0.82,
                "score_breakdown": {"payoff_strength": 0.78},
                "trust_class_summary": ["review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 2,
                "downstream_event_used": {"downstream_event_type": "near_miss_candidate"},
            },
        ],
    }
    (root / "final_sequence_ranking_summary.json").write_text(json.dumps(ranking_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_merge_summary.json").write_text(json.dumps({"merged_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(
        cfg=_cfg(
            max_final_exports=2,
            review_promoted_sequences_eligible_for_final_export=False,
        )
    )
    summary = orchestrator._run_final_export_selection_summary(
        job_dir=root,
        final_sequence_ranking_summary=ranking_summary,
    )

    assert len(summary["selected_sequences"]) == 1
    assert summary["selected_sequences"][0]["ranking_order"] == 1
    assert summary["excluded_sequences"][0]["reason"] == "review_promoted_sequences_not_eligible_for_final_export"


if __name__ == "__main__":
    test_top_n_selection_and_bulk_export_are_deterministic()
    test_review_promoted_eligibility_and_threshold_interaction()
    print("PASS: test_batch51_final_export_selection")
