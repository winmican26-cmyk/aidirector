import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _make_numbered_progression_clip(path: Path, cue_text: str | None, frames: int = 140) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (360, 640))
    for idx in range(frames):
        frame = np.zeros((640, 360, 3), dtype=np.uint8)
        frame[:, :] = (24, 92, 24)
        x = min(285, 18 + idx * 2)
        cv2.rectangle(frame, (x, 250), (x + 42, 360), (220, 220, 220), -1)
        cv2.rectangle(frame, (x + 14, 214), (x + 28, 250), (30, 30, 30), -1)
        if cue_text:
            cv2.putText(
                frame,
                cue_text,
                (x + 2, 328),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.15,
                (0, 0, 0),
                3,
                cv2.LINE_AA,
            )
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
        "jersey_cue_enabled": True,
        "jersey_cue_min_confidence": 0.55,
        "jersey_cue_crop_scale": 2.6,
        "max_jersey_cue_attempts_per_actor": 3,
        "jersey_cue_merge_mode": "highest_confidence",
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def _run_actor_pipeline(root: Path, asset: Path, cfg: PipelineConfig) -> dict[str, dict]:
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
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
    jersey_cue_summary = orchestrator._run_jersey_cue_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
        actor_track_summary=actor_track_summary,
        actor_link_summary=actor_link_summary,
    )
    return {
        "build_up_summary": build_up_summary,
        "dribble_sequence_summary": dribble_sequence_summary,
        "actor_track_summary": actor_track_summary,
        "actor_link_summary": actor_link_summary,
        "jersey_cue_summary": jersey_cue_summary,
    }


def test_jersey_cues_attach_deterministically_and_stay_explicit_when_unreadable() -> None:
    visible_root = Path("temp_batch63_jersey_cues_visible")
    if visible_root.exists():
        shutil.rmtree(visible_root)
    visible_root.mkdir(parents=True, exist_ok=True)

    visible_asset = visible_root / "source.mp4"
    _make_numbered_progression_clip(visible_asset, "7")
    visible_results = _run_actor_pipeline(visible_root, visible_asset, _cfg())
    visible_saved = json.loads((visible_root / "jersey_cue_summary.json").read_text(encoding="utf-8"))
    assert visible_saved["local_actor_jersey_cues"]
    assert any(item["cue_text"] == "7" for item in visible_saved["local_actor_jersey_cues"])
    assert visible_saved["linked_group_jersey_cues"][0]["cue_text"] == "7"

    saved_actor_track = json.loads((visible_root / "actor_track_summary.json").read_text(encoding="utf-8"))
    assert saved_actor_track["actor_tracked_events"][0]["jersey_cue_metadata"]["cue_text"] == "7"
    saved_actor_link = json.loads((visible_root / "actor_link_summary.json").read_text(encoding="utf-8"))
    assert saved_actor_link["linked_actor_groups"][0]["jersey_cue_metadata"]["cue_text"] == "7"

    repeated = _run_actor_pipeline(visible_root, visible_asset, _cfg())
    assert repeated["jersey_cue_summary"]["linked_group_jersey_cues"][0]["cue_text"] == "7"

    unreadable_root = Path("temp_batch63_jersey_cues_unreadable")
    if unreadable_root.exists():
        shutil.rmtree(unreadable_root)
    unreadable_root.mkdir(parents=True, exist_ok=True)

    unreadable_asset = unreadable_root / "source.mp4"
    _make_numbered_progression_clip(unreadable_asset, None)
    unreadable_results = _run_actor_pipeline(unreadable_root, unreadable_asset, _cfg())
    unreadable_saved = json.loads((unreadable_root / "jersey_cue_summary.json").read_text(encoding="utf-8"))
    assert all(item["cue_text"] is None for item in unreadable_saved["local_actor_jersey_cues"])
    assert unreadable_saved["local_actor_jersey_cues"][0]["blocker"] == "no_readable_jersey_cue"
    if unreadable_saved["linked_group_jersey_cues"]:
        assert unreadable_saved["linked_group_jersey_cues"][0]["cue_text"] is None

    assert visible_results["build_up_summary"]["build_up_candidates"]
    assert unreadable_results["dribble_sequence_summary"]["dribble_sequences"]


if __name__ == "__main__":
    test_jersey_cues_attach_deterministically_and_stay_explicit_when_unreadable()
    print("PASS: test_batch63_jersey_cues")
