import json
import shutil
import uuid
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_clip(path: Path, color: tuple[int, int, int], frames: int = 48) -> None:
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
        "max_merged_sequence_duration": 12.0,
        "target_merged_sequence_duration": 7.0,
        "max_setup_contribution": 2.0,
        "min_payoff_contribution": 3.0,
        "max_reaction_contribution": 2.0,
        "replay_like_inclusion_threshold": 1.5,
        "pacing_mode": "balanced",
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


def _sequence_payload(root: Path) -> dict:
    setup = root / "setup.mp4"
    payoff = root / "payoff.mp4"
    reaction = root / "reaction.mp4"
    replay = root / "replay.mp4"
    _make_clip(setup, (40, 120, 40), frames=48)
    _make_clip(payoff, (120, 40, 40), frames=48)
    _make_clip(reaction, (40, 40, 120), frames=48)
    _make_clip(replay, (120, 120, 40), frames=48)

    return {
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
                    "end_time": 4.0,
                    "duration_seconds": 4.0,
                    "output_path": str(setup),
                    "trust_class": "build_up_candidate",
                },
                "payoff_clip": {
                    "role": "payoff",
                    "product_type": "localized_action_clip",
                    "start_time": 4.0,
                    "end_time": 8.0,
                    "duration_seconds": 4.0,
                    "output_path": str(payoff),
                    "trust_class": "trusted_baseline",
                },
                "reaction_clips": [
                    {
                        "role": "reaction",
                        "product_type": "celebration_clip",
                        "start_time": 8.0,
                        "end_time": 12.0,
                        "duration_seconds": 4.0,
                        "output_path": str(reaction),
                        "trust_class": "trusted_baseline",
                    },
                    {
                        "role": "reaction",
                        "product_type": "replay_like_candidate",
                        "start_time": 12.0,
                        "end_time": 16.0,
                        "duration_seconds": 4.0,
                        "output_path": str(replay),
                        "trust_class": "trusted_baseline",
                    },
                ],
                "review_decision": "approved_for_render",
                "blockers": [],
            }
        ],
    }


def test_pacing_aware_trims_and_summary_fields() -> None:
    root = Path(f"temp_batch49_sequence_pacing_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    summary = orchestrator._run_event_sequence_merge_summary(
        job_dir=root,
        event_sequence_summary=_sequence_payload(root),
    )
    saved = json.loads((root / "event_sequence_merge_summary.json").read_text(encoding="utf-8"))

    assert len(summary["merged_sequences"]) == 1
    merged = saved["merged_sequences"][0]
    assert Path(merged["merged_output_path"]).exists()
    assert merged["pacing_mode"] == "balanced"
    assert merged["merged_duration_seconds"] <= 7.25
    assert [item["product_type"] for item in merged["components_used_in_merge"]] == [
        "build_up_candidate_clip",
        "localized_action_clip",
        "celebration_clip",
    ]
    original = {item["product_type"]: item["duration_seconds"] for item in merged["original_component_durations"]}
    trimmed = {item["product_type"]: item["duration_seconds"] for item in merged["trimmed_component_durations"]}
    assert original["build_up_candidate_clip"] == 4.0
    assert trimmed["build_up_candidate_clip"] == 1.0
    assert trimmed["localized_action_clip"] == 4.0
    assert trimmed["celebration_clip"] == 2.0
    assert merged["replay_like_included"] is False
    assert merged["replay_like_reason"] == "reaction_budget_exhausted"


def test_replay_suppression_is_deterministic_and_recorded() -> None:
    root = Path(f"temp_batch49_sequence_pacing_payoff_heavy_{uuid.uuid4().hex[:8]}")
    root.mkdir(parents=True, exist_ok=True)

    orchestrator = FootballPipelineOrchestrator(
        cfg=_cfg(
            pacing_mode="payoff_heavy",
            target_merged_sequence_duration=6.0,
            max_setup_contribution=1.5,
            max_reaction_contribution=1.5,
        )
    )
    summary = orchestrator._run_event_sequence_merge_summary(
        job_dir=root,
        event_sequence_summary=_sequence_payload(root),
    )
    merged = summary["merged_sequences"][0]

    assert Path(merged["merged_output_path"]).exists()
    assert merged["pacing_mode"] == "payoff_heavy"
    assert merged["merged_duration_seconds"] <= 6.25
    assert merged["replay_like_included"] is False
    assert merged["replay_like_reason"] in {
        "reaction_budget_exhausted",
        "replay_like_below_inclusion_threshold",
    }
    suppressed_types = [item["product_type"] for item in merged["suppressed_components"]]
    assert "replay_like_candidate" in suppressed_types


if __name__ == "__main__":
    test_pacing_aware_trims_and_summary_fields()
    test_replay_suppression_is_deterministic_and_recorded()
    print("PASS: test_batch49_sequence_pacing")
