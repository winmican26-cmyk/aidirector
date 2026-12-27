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
        "enable_export_priority_tags": True,
        "trust_class_affects_export_priority_tags": True,
        "review_promoted_outputs_may_receive_upside_tags": True,
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_export_priority_tags_are_deterministic_and_manifested() -> None:
    root = Path("temp_batch53_export_priority_tags")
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

    selection = json.loads((root / "final_export_selection_summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((root / "final_export_manifest.json").read_text(encoding="utf-8"))
    priority = json.loads((root / "final_export_priority_summary.json").read_text(encoding="utf-8"))

    first_tags = selection["selected_sequences"][0]["export_priority_tags"]
    second_tags = selection["selected_sequences"][1]["export_priority_tags"]
    assert first_tags == ["top_pick", "strongest_payoff", "safest_trusted", "sequence_story_pick"]
    assert second_tags == ["review_upside", "sequence_story_pick"]
    assert "top_pick because it is the highest-ranked selected export" in selection["selected_sequences"][0]["export_priority_rationale"][0]
    assert manifest["selected_outputs"][0]["export_priority_tags"] == first_tags
    assert manifest["selected_outputs"][1]["export_priority_tags"] == second_tags
    assert priority["selected_outputs"][0]["export_priority_tags"] == first_tags
    assert priority["selected_outputs"][1]["export_priority_tags"] == second_tags
    assert Path(selection["bulk_export_path"]).exists()
    with zipfile.ZipFile(selection["bulk_export_path"], "r") as archive:
        assert len(archive.namelist()) == 2
    assert summary["selected_sequences"][0]["export_priority_tags"] == first_tags


def test_review_upside_tag_can_be_disabled() -> None:
    root = Path("temp_batch53_export_priority_tags_disabled")
    if root.exists():
        for child in sorted(root.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        root.rmdir()
    root.mkdir(parents=True, exist_ok=True)

    review = root / "review_short.mp4"
    _make_clip(review, (120, 40, 40))

    ranking_summary = {
        "assets_tested": [str(root / "Sporting.mp4")],
        "ranked_final_sequences": [
            {
                "asset": str(root / "Sporting.mp4"),
                "sequence_index": 0,
                "event_index": 0,
                "merged_short_path": str(review),
                "final_sequence_score": 0.82,
                "score_breakdown": {"payoff_strength": 0.78},
                "trust_class_summary": ["build_up_candidate", "review_promoted"],
                "review_decision_summary": "approved_from_review",
                "ranking_order": 1,
                "downstream_event_used": {"downstream_event_type": "near_miss_candidate"},
            },
        ],
    }
    (root / "final_sequence_ranking_summary.json").write_text(json.dumps(ranking_summary, indent=2), encoding="utf-8")
    (root / "event_sequence_merge_summary.json").write_text(json.dumps({"merged_sequences": []}, indent=2), encoding="utf-8")

    orchestrator = FootballPipelineOrchestrator(
        cfg=_cfg(
            review_promoted_outputs_may_receive_upside_tags=False,
            allowed_priority_tags=["top_pick", "sequence_story_pick"],
        )
    )
    summary = orchestrator._run_final_export_selection_summary(
        job_dir=root,
        final_sequence_ranking_summary=ranking_summary,
    )

    tags = summary["selected_sequences"][0]["export_priority_tags"]
    assert tags == ["top_pick", "sequence_story_pick"]


if __name__ == "__main__":
    test_export_priority_tags_are_deterministic_and_manifested()
    test_review_upside_tag_can_be_disabled()
    print("PASS: test_batch53_export_priority_tags")
