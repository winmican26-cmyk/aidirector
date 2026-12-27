import json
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
        "human_readable_export_names": True,
        "export_name_mode": "descriptive_ranked",
        "include_export_manifest": True,
        "include_trust_label_in_export_name": True,
        "include_event_type_in_export_name": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_human_readable_export_names_and_manifest() -> None:
    root = Path("temp_batch52_human_readable_exports")
    if root.exists():
        for child in sorted(root.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        root.rmdir()
    root.mkdir(parents=True, exist_ok=True)

    goal = root / "goal_short.mp4"
    review = root / "review_short.mp4"
    _make_clip(goal, (40, 120, 40))
    _make_clip(review, (120, 40, 40))

    ranking_summary = {
        "assets_tested": [str(root / "Sporting.mp4")],
        "ranked_final_sequences": [
            {
                "asset": str(root / "Sporting.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "merged_short_path": str(goal),
                "final_sequence_score": 0.91,
                "score_breakdown": {"payoff_strength": 1.0},
                "trust_class_summary": ["build_up_candidate", "trusted_baseline"],
                "review_decision_summary": "approved_for_render",
                "ranking_order": 1,
                "downstream_event_used": {"downstream_event_type": "goal_event"},
            },
            {
                "asset": str(root / "Sporting.mp4"),
                "sequence_index": 1,
                "event_index": 1,
                "merged_short_path": str(review),
                "final_sequence_score": 0.82,
                "score_breakdown": {"payoff_strength": 0.78},
                "trust_class_summary": ["build_up_candidate", "review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 2,
                "downstream_event_used": {"downstream_event_type": "near_miss_candidate"},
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

    saved_summary = json.loads((root / "final_export_selection_summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "final_export_manifest.json").read_text(encoding="utf-8"))

    assert len(summary["selected_sequences"]) == 2
    filenames = [item["human_readable_filename"] for item in saved_summary["selected_sequences"]]
    assert filenames[0] == "rank_01_sporting_goal_event_trusted_baseline_short.mp4"
    assert filenames[1] == "rank_02_sporting_near_miss_candidate_review_promoted_short.mp4"
    assert saved_summary["final_export_manifest_path"].endswith("final_export_manifest.json")
    assert manifest["selected_outputs"][0]["human_readable_filename"] == filenames[0]
    assert "Selected at rank 1" in manifest["selected_outputs"][0]["reason_selected"]
    assert manifest["selected_outputs"][0]["trust_class"] == ["build_up_candidate", "trusted_baseline"]
    assert manifest["selected_outputs"][1]["review_decision"] == "approved_from_review"
    assert Path(saved_summary["bulk_export_path"]).exists()
    with zipfile.ZipFile(saved_summary["bulk_export_path"], "r") as archive:
        bundled = sorted(archive.namelist())
    assert bundled == sorted(filenames)


if __name__ == "__main__":
    test_human_readable_export_names_and_manifest()
    print("PASS: test_batch52_human_readable_exports")
