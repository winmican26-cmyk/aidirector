import json
import shutil
import uuid
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_clip(path: Path, color: tuple[int, int, int], frames: int = 24) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for _ in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = color
        writer.write(frame)
    writer.release()


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "enable_sequence_merge": True,
        "max_merged_sequence_duration": 20.0,
        "sequence_merge_include_replay_like": True,
        "sequence_merge_include_reaction": True,
        "sequence_merge_mode": "flexible",
        "include_build_up_in_sequence": True,
        "include_reaction_in_sequence": True,
        "include_replay_like_in_sequence": True,
        "max_sequence_outputs_per_event": 4,
        "sequence_packaging_mode": "structured",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_merge_ordering_and_summary_writing() -> None:
    root = Path(f"temp_batch48_sequence_merge_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)

    setup = root / "setup.mp4"
    payoff = root / "payoff.mp4"
    reaction = root / "reaction.mp4"
    replay = root / "replay.mp4"
    _make_clip(setup, (40, 120, 40))
    _make_clip(payoff, (120, 40, 40))
    _make_clip(reaction, (40, 40, 120))
    _make_clip(replay, (120, 120, 40))

    event_sequence_summary = {
        "assets_tested": [str(root / "source.mp4")],
        "event_sequences": [
            {
                "asset": str(root / "source.mp4"),
                "event_index": 0,
                "downstream_event_used": {"event_index": 0, "downstream_event_type": "goal_event"},
                "setup_clip": {
                    "role": "setup",
                    "product_type": "build_up_candidate_clip",
                    "start_time": 0.0,
                    "end_time": 2.0,
                    "duration_seconds": 2.0,
                    "output_path": str(setup),
                    "trust_class": "build_up_candidate",
                },
                "payoff_clip": {
                    "role": "payoff",
                    "product_type": "localized_action_clip",
                    "start_time": 2.0,
                    "end_time": 4.0,
                    "duration_seconds": 2.0,
                    "output_path": str(payoff),
                    "trust_class": "trusted_baseline",
                },
                "reaction_clips": [
                    {
                        "role": "reaction",
                        "product_type": "celebration_clip",
                        "start_time": 4.0,
                        "end_time": 6.0,
                        "duration_seconds": 2.0,
                        "output_path": str(reaction),
                        "trust_class": "trusted_baseline",
                    },
                    {
                        "role": "reaction",
                        "product_type": "replay_like_candidate",
                        "start_time": 6.0,
                        "end_time": 8.0,
                        "duration_seconds": 2.0,
                        "output_path": str(replay),
                        "trust_class": "trusted_baseline",
                    },
                ],
                "review_decision": "approved_for_render",
                "blockers": [],
            }
        ],
    }

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_event_sequence_merge_summary(
        job_dir=root,
        event_sequence_summary=event_sequence_summary,
    )
    saved = json.loads((root / "event_sequence_merge_summary.json").read_text(encoding="utf-8"))

    assert len(summary["merged_sequences"]) == 1
    merged = saved["merged_sequences"][0]
    assert Path(merged["merged_output_path"]).exists()
    assert merged["merged_duration_seconds"] >= 7.5
    assert [item["product_type"] for item in merged["components_used_in_merge"]] == [
        "build_up_candidate_clip",
        "localized_action_clip",
        "celebration_clip",
        "replay_like_candidate",
    ]
    assert merged["trust_class_summary"] == ["build_up_candidate", "trusted_baseline"]
    assert merged["review_decision_summary"] == "approved_for_render"


def test_missing_component_handling_and_metadata_preservation() -> None:
    root = Path(f"temp_batch48_sequence_merge_missing_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)
    payoff = root / "payoff.mp4"
    _make_clip(payoff, (120, 40, 40))

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg(sequence_merge_mode="strict"))
    summary = orchestrator._run_event_sequence_merge_summary(
        job_dir=root,
        event_sequence_summary={
            "assets_tested": [str(root / "source.mp4")],
            "event_sequences": [
                {
                    "asset": str(root / "source.mp4"),
                    "event_index": 1,
                    "downstream_event_used": {"event_index": 1, "downstream_event_type": "near_miss_candidate"},
                    "setup_clip": {
                        "role": "setup",
                        "product_type": "build_up_candidate_clip",
                        "output_path": str(root / "missing_setup.mp4"),
                        "trust_class": "build_up_candidate",
                    },
                    "payoff_clip": {
                        "role": "payoff",
                        "product_type": "near_miss_candidate_clip",
                        "output_path": str(payoff),
                        "duration_seconds": 2.0,
                        "trust_class": "non_goal_candidate",
                    },
                    "reaction_clips": [],
                    "review_decision": None,
                    "blockers": [],
                }
            ],
        },
    )
    merged = summary["merged_sequences"][0]
    assert merged["merged_output_path"] is None
    assert "missing_sequence_component" in merged["blocker"]
    assert merged["trust_class_summary"] == ["build_up_candidate", "non_goal_candidate"]


if __name__ == "__main__":
    test_merge_ordering_and_summary_writing()
    test_missing_component_handling_and_metadata_preservation()
    print("PASS: test_batch48_sequence_merge")
