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
            cv2.putText(frame, cue_text, (x + 2, 328), cv2.FONT_HERSHEY_SIMPLEX, 1.15, (0, 0, 0), 3, cv2.LINE_AA)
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
        "roster_context_enabled": True,
        "actor_side_inference_enabled": True,
        "actor_side_inference_mode": "horizontal_progression",
        "roster_candidate_inputs": {
            "side_a": [{"jersey_cue": "7", "candidate_id": "side_a_7", "display_name": "Side A #7"}],
            "side_b": [{"jersey_cue": "7", "candidate_id": "side_b_7", "display_name": "Side B #7"}],
        },
        "min_roster_context_confidence": 0.55,
        "max_roster_candidates_per_actor": 2,
        "candidate_retrieval_enabled": True,
        "candidate_retrieval_min_confidence": 0.55,
        "group_by_roster_candidate": True,
        "group_by_side_plus_cue_when_no_roster_candidate": True,
        "max_retrieved_clips_per_candidate": 4,
        "candidate_query_enabled": True,
        "candidate_query_min_confidence": 0.55,
        "candidate_query_allow_event_type_filter": True,
        "max_query_results_per_candidate": 6,
        "candidate_query_default_sort_mode": "asset_then_event_type_then_index",
        "candidate_discovery_enabled": True,
        "candidate_discovery_sort_mode": "clip_count_desc_then_key",
        "include_event_type_mix_in_candidate_discovery": True,
        "include_confidence_context_in_candidate_discovery": True,
        "max_discovered_candidates": 0,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def _run_pipeline(root: Path, asset: Path, cfg: PipelineConfig) -> dict[str, dict]:
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    cross_asset_summary = {"assets_tested": [str(asset)], "asset_results": [{"asset_path": str(asset)}]}
    dribble_summary = orchestrator._run_dribble_event_summary(job_dir=root, cross_asset_summary=cross_asset_summary)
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
    roster_context_summary = orchestrator._run_roster_context_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
        actor_track_summary=actor_track_summary,
        actor_link_summary=actor_link_summary,
        jersey_cue_summary=jersey_cue_summary,
    )
    candidate_retrieval_summary = orchestrator._run_candidate_retrieval_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        build_up_event_summary=build_up_summary,
        dribble_sequence_summary=dribble_sequence_summary,
        roster_context_summary=roster_context_summary,
    )
    candidate_query_summary = orchestrator._run_candidate_query_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
    )
    candidate_discovery_summary = orchestrator._run_candidate_discovery_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
    )
    return {
        "candidate_retrieval_summary": candidate_retrieval_summary,
        "candidate_query_summary": candidate_query_summary,
        "candidate_discovery_summary": candidate_discovery_summary,
    }


def test_candidate_discovery_generates_summaries_with_event_type_mix() -> None:
    """Confirm that discovery summaries are generated with correct event-type mix."""
    root = Path("temp_batch67_candidate_discovery")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    saved = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))

    assert saved["discovered_candidates"], "discovered_candidates must not be empty"

    side_a_7 = next(
        (c for c in saved["discovered_candidates"] if c["candidate_key"] == "side_a_7"),
        None,
    )
    assert side_a_7 is not None, "side_a_7 must be discovered"
    assert side_a_7["clip_count"] == 2
    assert side_a_7["key_mode"] == "roster_candidate"
    assert side_a_7["has_dribble_clips"] is True
    assert side_a_7["has_build_up_clips"] is True
    assert "dribble_sequence_candidate" in side_a_7["event_type_mix"]
    assert "build_up_candidate" in side_a_7["event_type_mix"]
    assert side_a_7["confidence_context"]["side_confidence"] == 1.0
    assert "jersey_cue_confidence" in side_a_7["confidence_context"]
    assert side_a_7["linked_actor_group_ids"] == ["linked_actor_group_000"]
    assert side_a_7["rationale"]
    assert "side_a_7" in side_a_7["rationale"]


def test_candidate_discovery_deterministic_ordering() -> None:
    """Confirm that discovery ordering is deterministic and respects sort mode."""
    root = Path("temp_batch67_candidate_discovery_ordering")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    # Run twice with identical input.
    results_1 = _run_pipeline(root, asset, _cfg())
    saved_1 = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))
    keys_1 = [c["candidate_key"] for c in saved_1["discovered_candidates"]]

    results_2 = _run_pipeline(root, asset, _cfg())
    saved_2 = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))
    keys_2 = [c["candidate_key"] for c in saved_2["discovered_candidates"]]

    assert keys_1 == keys_2, "discovery ordering must be deterministic across identical runs"


def test_candidate_discovery_preserves_existing_query_retrieval() -> None:
    """Confirm that adding discovery does not break existing query/retrieval behavior."""
    root = Path("temp_batch67_candidate_discovery_preservation")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())

    # Candidate retrieval still works.
    retrieval = results["candidate_retrieval_summary"]
    assert retrieval["candidate_retrieval_groups"]
    assert any(g["candidate_key"] == "side_a_7" for g in retrieval["candidate_retrieval_groups"])

    # Candidate query still works.
    query = results["candidate_query_summary"]
    assert query["query_results"]
    all_query = next(
        (item for item in query["query_results"] if item["query_candidate_key"] == "side_a_7" and item["query_filters_used"]["event_type_filter"] is None),
        None,
    )
    assert all_query is not None
    assert len(all_query["matching_clips_events"]) == 2

    # Candidate discovery still works.
    discovery = results["candidate_discovery_summary"]
    assert discovery["discovered_candidates"]
    assert any(c["candidate_key"] == "side_a_7" for c in discovery["discovered_candidates"])


def test_candidate_discovery_confidence_context_propagation() -> None:
    """Confirm that confidence context is propagated into discovery summaries."""
    root = Path("temp_batch67_candidate_discovery_confidence")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg(include_confidence_context_in_candidate_discovery=True))
    saved = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))

    side_a_7 = next(
        (c for c in saved["discovered_candidates"] if c["candidate_key"] == "side_a_7"),
        None,
    )
    assert side_a_7 is not None
    assert side_a_7["confidence_context"]
    assert "side_confidence" in side_a_7["confidence_context"]
    assert "jersey_cue_confidence" in side_a_7["confidence_context"]
    assert side_a_7["confidence_context"]["side_confidence"] == 1.0


def test_candidate_discovery_disabled_returns_empty() -> None:
    """Confirm that when discovery is disabled, the summary is empty with a blocker."""
    root = Path("temp_batch67_candidate_discovery_disabled")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg(candidate_discovery_enabled=False))
    saved = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))

    assert saved["discovered_candidates"] == []
    assert any(b["reason"] == "candidate_discovery_disabled" for b in saved["blockers"])


if __name__ == "__main__":
    test_candidate_discovery_generates_summaries_with_event_type_mix()
    test_candidate_discovery_deterministic_ordering()
    test_candidate_discovery_preserves_existing_query_retrieval()
    test_candidate_discovery_confidence_context_propagation()
    test_candidate_discovery_disabled_returns_empty()
    print("PASS: test_batch67_candidate_discovery")
