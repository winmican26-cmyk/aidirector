import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.actor_linking import link_actor_tracks
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_progression_clip(path: Path, frames: int = 140) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for idx in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = (24, 92, 24)
        x = min(285, 18 + idx * 2)
        cv2.rectangle(frame, (x, 250), (x + 42, 360), (220, 220, 220), -1)
        cv2.rectangle(frame, (x + 14, 214), (x + 28, 250), (30, 30, 30), -1)
        writer.write(frame)
    writer.release()


def _cfg(**overrides) -> PipelineConfig:
    base = {
        "enable_dribble_candidate_detection": True,
        "dribble_candidate_window_sizes": [4.0],
        "dribble_candidate_step_seconds": 2.0,
        "dribble_sustained_motion_threshold": 2.0,
        "dribble_sustained_motion_threshold_score": 0.2,
        "dribble_sustained_motion_weight": 0.35,
        "dribble_directional_continuity_weight": 0.25,
        "dribble_low_cut_density_weight": 0.20,
        "dribble_attack_phase_weight": 0.15,
        "dribble_audio_support_weight": 0.05,
        "max_dribble_outputs": 1,
        "dribble_candidate_score_threshold": 0.35,
        "dribble_sequence_enabled": True,
        "dribble_sequence_lead_in_seconds": 1.0,
        "dribble_sequence_aftermath_seconds": 1.0,
        "dribble_sequence_max_duration": 6.0,
        "dribble_sequence_min_coherence_score": 0.3,
        "allow_partial_dribble_sequences": True,
        "enable_build_up_candidate_detection": True,
        "build_up_include_non_goal_events": True,
        "build_up_search_back_window_seconds": 6.0,
        "build_up_candidate_window_sizes": [3.0],
        "build_up_candidate_step_seconds": 1.0,
        "max_build_up_outputs": 1,
        "actor_tracking_enabled": True,
        "actor_tracking_window_padding": 0.25,
        "min_actor_track_length": 2,
        "actor_track_motion_weight": 0.55,
        "actor_track_continuity_weight": 0.45,
        "max_actor_tracks_per_window": 4,
        "actor_linking_enabled": True,
        "actor_linking_max_time_gap": 8.0,
        "actor_linking_min_confidence": 0.7,
        "actor_link_motion_similarity_weight": 0.35,
        "actor_link_position_continuity_weight": 0.40,
        "actor_link_track_score_weight": 0.25,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def test_actor_linking_is_deterministic_and_records_unlinked_cases() -> None:
    weak_result = link_actor_tracks(
        [
            {
                "asset": "asset.mp4",
                "event_index": 0,
                "event_type": "build_up_candidate",
                "event_window": {"start_time": 0.0, "end_time": 2.0},
                "selected_primary_actor_track": {
                    "track_id": "actor_track_00",
                    "motion_contribution": 0.1,
                    "selection_score": 0.2,
                    "start_center": [20.0, 20.0],
                    "end_center": [30.0, 30.0],
                },
            },
            {
                "asset": "asset.mp4",
                "event_index": 1,
                "event_type": "dribble_sequence_candidate",
                "event_window": {"start_time": 3.0, "end_time": 5.0},
                "selected_primary_actor_track": {
                    "track_id": "actor_track_01",
                    "motion_contribution": 0.95,
                    "selection_score": 0.95,
                    "start_center": [300.0, 500.0],
                    "end_center": [320.0, 520.0],
                },
            },
        ],
        config=_cfg(actor_linking_min_confidence=0.95),
    )
    assert weak_result["linked_actor_groups"] == []
    assert weak_result["compared_event_pairs"][0]["linked_actor_group_id"] is None
    assert weak_result["compared_event_pairs"][0]["blocker"] == "actor_link_confidence_below_threshold"

    root = Path("temp_batch62_actor_linking")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    asset = root / "source.mp4"
    _make_progression_clip(asset)

    orchestrator = FootballPipelineOrchestrator(cfg=_cfg())
    cross_asset_summary = {
        "assets_tested": [str(asset)],
        "asset_results": [{"asset_path": str(asset)}],
    }
    dribble_summary = orchestrator._run_dribble_event_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
    )
    dribble_sequence_summary = orchestrator._run_dribble_sequence_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        dribble_event_summary=dribble_summary,
    )
    non_goal_render_summary = {
        "candidates_rendered": [
            {
                "asset": str(asset),
                "event_index": 0,
                "event_type": "near_miss_candidate",
                "start_time": 8.0,
                "end_time": 10.0,
            }
        ]
    }
    build_up_summary = orchestrator._run_build_up_event_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        non_goal_render_summary=non_goal_render_summary,
    )
    actor_track_summary = orchestrator._run_actor_track_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
    )
    actor_link_summary = orchestrator._run_actor_link_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
    )

    saved = json.loads((root / "actor_link_summary.json").read_text(encoding="utf-8"))
    assert actor_track_summary["actor_tracked_events"]
    assert saved["actor_links_considered"]
    assert saved["linked_actor_groups"]
    linked = saved["linked_actor_groups"][0]
    assert linked["linked_actor_group_id"].startswith("linked_actor_group_")
    assert linked["link_confidence"] >= 0.7

    saved_build_up = json.loads((root / "build_up_event_summary.json").read_text(encoding="utf-8"))
    saved_dribble = json.loads((root / "dribble_sequence_summary.json").read_text(encoding="utf-8"))
    assert saved_build_up["build_up_candidates"][0]["linked_actor_metadata"]["linked_actor_group_id"] == linked["linked_actor_group_id"]
    assert saved_dribble["dribble_sequences"][0]["linked_actor_metadata"]["linked_actor_group_id"] == linked["linked_actor_group_id"]

    repeated = orchestrator._run_actor_link_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
    )
    assert repeated["linked_actor_groups"][0]["linked_actor_group_id"] == linked["linked_actor_group_id"]


if __name__ == "__main__":
    test_actor_linking_is_deterministic_and_records_unlinked_cases()
    print("PASS: test_batch62_actor_linking")
