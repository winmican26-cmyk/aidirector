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
        "candidate_labels_enabled": True,
        "candidate_label_style": "verbose",
        "candidate_label_include_likely_prefix": True,
        "candidate_label_use_side_names_when_available": True,
        "candidate_label_fallback_mode": "candidate_ref",
        "candidate_label_query_enabled": True,
        "candidate_label_query_case_sensitive": False,
        "candidate_label_query_allow_exact_only": False,
        "candidate_label_query_prefer_strong_labels": True,
        "candidate_label_query_allow_raw_key_passthrough": True,
        "candidate_profiles_enabled": True,
        "max_examples_per_event_type": 2,
        "candidate_profile_sort_mode": "clip_count_desc_then_key",
        "include_confidence_context_in_candidate_profiles": True,
        "include_linked_actor_groups_in_candidate_profiles": True,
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
    candidate_label_summary = orchestrator._run_candidate_label_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
    )
    candidate_label_query_summary = orchestrator._run_candidate_label_query_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_label_summary=candidate_label_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
    )
    candidate_profile_summary = orchestrator._run_candidate_profile_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
        candidate_label_summary=candidate_label_summary,
    )
    candidate_query_summary = orchestrator._run_candidate_query_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
        candidate_label_summary=candidate_label_summary,
    )
    candidate_discovery_summary = orchestrator._run_candidate_discovery_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
        candidate_label_summary=candidate_label_summary,
    )
    return {
        "candidate_retrieval_summary": candidate_retrieval_summary,
        "candidate_query_summary": candidate_query_summary,
        "candidate_discovery_summary": candidate_discovery_summary,
        "candidate_label_summary": candidate_label_summary,
        "candidate_label_query_summary": candidate_label_query_summary,
        "candidate_profile_summary": candidate_profile_summary,
    }


def test_candidate_profiles_generated_deterministically() -> None:
    """Confirm that candidate profiles are generated deterministically."""
    root = Path("temp_batch70_candidate_profiles")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    profiles = results["candidate_profile_summary"]["candidate_profiles"]
    assert profiles, "candidate_profiles must not be empty"

    side_a_7_profile = next((p for p in profiles if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None, "side_a_7 must have a profile"
    assert side_a_7_profile["candidate_label"] == "Side A #7"
    assert side_a_7_profile["key_mode"] == "roster_candidate"
    assert side_a_7_profile["clip_count"] == 2
    assert "build_up_candidate" in side_a_7_profile["event_type_mix"]
    assert "dribble_sequence_candidate" in side_a_7_profile["event_type_mix"]
    assert side_a_7_profile["rationale"]
    assert "side_a_7" in side_a_7_profile["rationale"]


def test_candidate_profiles_strongest_examples_selected() -> None:
    """Confirm that strongest example clips are selected per event type."""
    root = Path("temp_batch70_candidate_profiles_strongest")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg(max_examples_per_event_type=2))
    profiles = results["candidate_profile_summary"]["candidate_profiles"]
    side_a_7_profile = next((p for p in profiles if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None

    strongest = side_a_7_profile["strongest_examples"]
    assert isinstance(strongest, dict)
    assert "build_up_candidate" in strongest
    assert "dribble_sequence_candidate" in strongest
    # Each event type should have at most max_examples_per_event_type clips.
    assert len(strongest["build_up_candidate"]) <= 2
    assert len(strongest["dribble_sequence_candidate"]) <= 2
    # Each example should have clip_confidence_context.
    for example in strongest["build_up_candidate"]:
        assert "clip_confidence_context" in example
        assert "side_confidence" in example["clip_confidence_context"]
        assert "jersey_cue_confidence" in example["clip_confidence_context"]


def test_candidate_profiles_confidence_propagated() -> None:
    """Confirm that confidence context is propagated into profile summaries."""
    root = Path("temp_batch70_candidate_profiles_confidence")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg(include_confidence_context_in_candidate_profiles=True))
    profiles = results["candidate_profile_summary"]["candidate_profiles"]
    side_a_7_profile = next((p for p in profiles if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["confidence_context"]
    assert "side_confidence" in side_a_7_profile["confidence_context"]
    assert "jersey_cue_confidence" in side_a_7_profile["confidence_context"]
    assert side_a_7_profile["confidence_context"]["side_confidence"] == 1.0


def test_candidate_profiles_label_propagated() -> None:
    """Confirm that candidate labels are propagated into profile summaries."""
    root = Path("temp_batch70_candidate_profiles_label")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    profiles = results["candidate_profile_summary"]["candidate_profiles"]
    side_a_7_profile = next((p for p in profiles if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["candidate_label"] == "Side A #7"
    assert side_a_7_profile["label_confidence_mode"] == "strong"
    assert side_a_7_profile["label_rationale"]


def test_candidate_profiles_linked_actor_groups() -> None:
    """Confirm that linked actor group IDs are included in profiles."""
    root = Path("temp_batch70_candidate_profiles_linked_actors")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg(include_linked_actor_groups_in_candidate_profiles=True))
    profiles = results["candidate_profile_summary"]["candidate_profiles"]
    side_a_7_profile = next((p for p in profiles if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["linked_actor_group_ids"] == ["linked_actor_group_000"]


def test_candidate_profiles_disabled_returns_empty() -> None:
    """Confirm that when profiles are disabled, the summary is empty with a blocker."""
    root = Path("temp_batch70_candidate_profiles_disabled")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg(candidate_profiles_enabled=False))
    saved = json.loads((root / "candidate_profile_summary.json").read_text(encoding="utf-8"))

    assert saved["candidate_profiles"] == []
    assert any(b["reason"] == "candidate_profiles_disabled" for b in saved["blockers"])


def test_candidate_profiles_preserve_retrieval_query_discovery() -> None:
    """Confirm that adding profiles does not break retrieval, query, discovery, or label queries."""
    root = Path("temp_batch70_candidate_profiles_full_preservation")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())

    # Retrieval still works.
    retrieval = results["candidate_retrieval_summary"]
    assert retrieval["candidate_retrieval_groups"]
    assert any(g["candidate_key"] == "side_a_7" for g in retrieval["candidate_retrieval_groups"])

    # Discovery still works.
    discovery = results["candidate_discovery_summary"]
    assert discovery["discovered_candidates"]
    assert any(c["candidate_key"] == "side_a_7" for c in discovery["discovered_candidates"])

    # Labels still work.
    labels = results["candidate_label_summary"]
    assert labels["candidate_labels"]
    assert any(e["candidate_key"] == "side_a_7" for e in labels["candidate_labels"])

    # Label queries still work.
    label_query = results["candidate_label_query_summary"]
    assert label_query["label_query_results"]
    assert any(
        r["original_query_input"] == "Side A #7" and r["resolved_candidate_key"] == "side_a_7"
        for r in label_query["label_query_results"]
    )

    # Raw-key queries still work.
    query = results["candidate_query_summary"]
    assert query["query_results"]
    all_query = next(
        (item for item in query["query_results"] if item["query_candidate_key"] == "side_a_7" and item["query_filters_used"]["event_type_filter"] is None),
        None,
    )
    assert all_query is not None
    assert len(all_query["matching_clips_events"]) == 2

    # Profiles work.
    profiles = results["candidate_profile_summary"]
    assert profiles["candidate_profiles"]
    assert any(p["candidate_key"] == "side_a_7" for p in profiles["candidate_profiles"])


def test_candidate_profiles_saved_artifact() -> None:
    """Confirm that candidate_profile_summary.json is written to disk."""
    root = Path("temp_batch70_candidate_profiles_artifact")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg())
    saved = json.loads((root / "candidate_profile_summary.json").read_text(encoding="utf-8"))

    assert saved["candidate_profiles"]
    side_a_7_profile = next((p for p in saved["candidate_profiles"] if p["candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["candidate_label"] == "Side A #7"
    assert side_a_7_profile["strongest_examples"]
    assert side_a_7_profile["rationale"]


if __name__ == "__main__":
    test_candidate_profiles_generated_deterministically()
    test_candidate_profiles_strongest_examples_selected()
    test_candidate_profiles_confidence_propagated()
    test_candidate_profiles_label_propagated()
    test_candidate_profiles_linked_actor_groups()
    test_candidate_profiles_disabled_returns_empty()
    test_candidate_profiles_preserve_retrieval_query_discovery()
    test_candidate_profiles_saved_artifact()
    print("PASS: test_batch70_candidate_profiles")
