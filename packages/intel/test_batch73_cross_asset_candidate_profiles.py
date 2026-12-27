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
        "candidate_consolidation_enabled": True,
        "candidate_consolidation_min_confidence": 0.65,
        "candidate_consolidation_require_same_side": True,
        "candidate_consolidation_require_same_jersey_cue": True,
        "candidate_consolidation_prefer_roster_candidate_match": True,
        "max_profiles_per_consolidated_candidate": 0,
        "cross_asset_candidate_query_enabled": True,
        "cross_asset_candidate_query_min_confidence": 0.60,
        "cross_asset_candidate_query_allow_event_type_filter": True,
        "cross_asset_candidate_query_allow_asset_filter": True,
        "max_cross_asset_query_results": 0,
        "cross_asset_candidate_profiles_enabled": True,
        "max_cross_asset_examples_per_event_type": 2,
        "cross_asset_candidate_profile_sort_mode": "merge_confidence_desc_then_key",
        "include_per_asset_clip_counts": True,
        "include_merge_confidence_in_profiles": True,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


def _run_single_asset_pipeline(root: Path, asset: Path, cfg: PipelineConfig) -> dict[str, dict]:
    """Run the full pipeline for a single asset and return per-asset summaries."""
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
    candidate_profile_summary = orchestrator._run_candidate_profile_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        candidate_retrieval_summary=candidate_retrieval_summary,
        candidate_label_summary=candidate_label_summary,
    )
    return {
        "asset_path": str(asset),
        "candidate_profile_summary": candidate_profile_summary,
        "candidate_retrieval_summary": candidate_retrieval_summary,
        "candidate_label_summary": candidate_label_summary,
    }


def _run_full_cross_asset_pipeline(root: Path, asset_a: Path, asset_b: Path, cfg: PipelineConfig) -> dict[str, dict]:
    """Run the full cross-asset pipeline and return all summaries."""
    result_a = _run_single_asset_pipeline(root / "asset_a", asset_a, cfg)
    result_b = _run_single_asset_pipeline(root / "asset_b", asset_b, cfg)

    per_asset_profiles = [
        {
            "asset_path": result_a["asset_path"],
            "candidate_profiles": result_a["candidate_profile_summary"]["candidate_profiles"],
        },
        {
            "asset_path": result_b["asset_path"],
            "candidate_profiles": result_b["candidate_profile_summary"]["candidate_profiles"],
        },
    ]

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    cross_asset_summary = {"assets_tested": [str(asset_a), str(asset_b)]}

    consolidation_summary = orchestrator._run_candidate_consolidation_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )
    cross_asset_query_summary = orchestrator._run_cross_asset_candidate_query_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        consolidation_summary=consolidation_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )
    cross_asset_profile_summary = orchestrator._run_cross_asset_candidate_profile_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        consolidation_summary=consolidation_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )
    return {
        "consolidation_summary": consolidation_summary,
        "cross_asset_query_summary": cross_asset_query_summary,
        "cross_asset_profile_summary": cross_asset_profile_summary,
        "per_asset_profiles": per_asset_profiles,
    }


def test_cross_asset_profiles_generated_deterministically() -> None:
    """Confirm that cross-asset candidate entity profiles are generated deterministically."""
    root = Path("temp_batch73_cross_asset_profiles")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg()

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    profiles = results["cross_asset_profile_summary"]["cross_asset_profiles"]
    assert profiles, "cross_asset_profiles must not be empty"

    side_a_7_profile = next((p for p in profiles if p["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None, "side_a_7 must have a cross-asset profile"
    assert side_a_7_profile["representative_candidate_label"] == "Side A #7"
    assert len(side_a_7_profile["source_assets"]) == 2
    assert side_a_7_profile["total_clip_count"] >= 2
    assert "build_up_candidate" in side_a_7_profile["event_type_mix"]
    assert "dribble_sequence_candidate" in side_a_7_profile["event_type_mix"]
    assert side_a_7_profile["merge_confidence"] >= 0.60
    assert side_a_7_profile["rationale"]
    assert "side_a_7" in side_a_7_profile["rationale"]


def test_cross_asset_profiles_strongest_examples_selected() -> None:
    """Confirm that strongest example clips are selected across assets."""
    root = Path("temp_batch73_cross_asset_profiles_strongest")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(max_cross_asset_examples_per_event_type=2)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    profiles = results["cross_asset_profile_summary"]["cross_asset_profiles"]
    side_a_7_profile = next((p for p in profiles if p["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None

    strongest = side_a_7_profile["strongest_examples"]
    assert isinstance(strongest, dict)
    assert "build_up_candidate" in strongest
    assert "dribble_sequence_candidate" in strongest
    # Each event type should have at most max_cross_asset_examples_per_event_type clips.
    assert len(strongest["build_up_candidate"]) <= 2
    assert len(strongest["dribble_sequence_candidate"]) <= 2
    # Each example should have clip_confidence_context.
    for example in strongest["build_up_candidate"]:
        assert "clip_confidence_context" in example
        assert "side_confidence" in example["clip_confidence_context"]
        assert "jersey_cue_confidence" in example["clip_confidence_context"]


def test_cross_asset_profiles_per_asset_clip_counts() -> None:
    """Confirm that per-asset contribution counts are included."""
    root = Path("temp_batch73_cross_asset_profiles_per_asset")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(include_per_asset_clip_counts=True)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    profiles = results["cross_asset_profile_summary"]["cross_asset_profiles"]
    side_a_7_profile = next((p for p in profiles if p["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["per_asset_clip_counts"]
    # Each asset should have at least 1 clip.
    for asset_path, count in side_a_7_profile["per_asset_clip_counts"].items():
        assert count >= 1, f"Asset {asset_path} should have at least 1 clip"


def test_cross_asset_profiles_merge_confidence_propagated() -> None:
    """Confirm that merge confidence is propagated into cross-asset profiles."""
    root = Path("temp_batch73_cross_asset_profiles_merge_conf")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(include_merge_confidence_in_profiles=True)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    profiles = results["cross_asset_profile_summary"]["cross_asset_profiles"]
    side_a_7_profile = next((p for p in profiles if p["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7_profile is not None
    assert side_a_7_profile["merge_confidence"] is not None
    assert side_a_7_profile["merge_confidence"] >= 0.60


def test_cross_asset_profiles_deterministic_ordering() -> None:
    """Confirm that cross-asset profile ordering is deterministic."""
    root = Path("temp_batch73_cross_asset_profiles_deterministic")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg()

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results_1 = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    keys_1 = [p["representative_candidate_key"] for p in results_1["cross_asset_profile_summary"]["cross_asset_profiles"]]

    results_2 = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    keys_2 = [p["representative_candidate_key"] for p in results_2["cross_asset_profile_summary"]["cross_asset_profiles"]]

    assert keys_1 == keys_2, "cross-asset profile ordering must be deterministic across identical runs"


def test_cross_asset_profiles_disabled_returns_empty() -> None:
    """Confirm that when cross-asset profiles are disabled, the summary is empty with a blocker."""
    from football_pipeline.cross_asset_candidate_profiles import build_cross_asset_candidate_profiles

    cfg = _cfg(cross_asset_candidate_profiles_enabled=False)
    consolidation_summary = {
        "consolidated_candidates": [
            {
                "representative_candidate_key": "side_a_7",
                "representative_candidate_label": "Side A #7",
                "source_assets": ["asset_a.mp4"],
                "source_profiles": [],
                "merge_confidence": 1.0,
                "event_type_mix": [],
                "total_clip_count": 0,
                "rationale": "test",
            },
        ],
        "unmerged_profiles": [],
        "blockers": [],
    }
    per_asset_profiles = []

    result = build_cross_asset_candidate_profiles(consolidation_summary, per_asset_profiles, config=cfg)
    assert result["cross_asset_profiles"] == []
    assert any(b["reason"] == "cross_asset_candidate_profiles_disabled" for b in result["blockers"])


def test_cross_asset_profiles_preserves_consolidation_queries() -> None:
    """Confirm that adding cross-asset profiles does not break consolidation or queries."""
    root = Path("temp_batch73_cross_asset_profiles_preservation")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg()

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)

    # Consolidation still works.
    consolidation = results["consolidation_summary"]
    assert consolidation["consolidated_candidates"]
    assert any(
        c["representative_candidate_key"] == "side_a_7" for c in consolidation["consolidated_candidates"]
    )

    # Cross-asset queries still work.
    query = results["cross_asset_query_summary"]
    assert query["cross_asset_query_results"]

    # Cross-asset profiles work.
    profiles = results["cross_asset_profile_summary"]
    assert profiles["cross_asset_profiles"]
    assert any(p["representative_candidate_key"] == "side_a_7" for p in profiles["cross_asset_profiles"])


def test_cross_asset_profiles_handle_missing_per_asset_profile_entries() -> None:
    """Confirm missing per-asset profile lookups degrade gracefully."""
    from football_pipeline.cross_asset_candidate_profiles import build_cross_asset_candidate_profiles

    cfg = _cfg()
    consolidation_summary = {
        "consolidated_candidates": [
            {
                "representative_candidate_key": "side_a_7",
                "representative_candidate_label": "Side A #7",
                "source_assets": ["asset_a.mp4", "asset_b.mp4"],
                "source_profiles": [
                    {"asset": "asset_a.mp4", "candidate_key": "side_a_7"},
                    {"asset": "asset_b.mp4", "candidate_key": "side_a_7"},
                ],
                "merge_confidence": 0.9,
                "event_type_mix": ["build_up_candidate"],
                "total_clip_count": 3,
                "rationale": "test",
            },
        ],
        "unmerged_profiles": [],
        "blockers": [],
    }
    per_asset_profiles = [
        {
            "asset_path": "asset_a.mp4",
            "candidate_profiles": [
                {
                    "candidate_key": "side_a_7",
                    "clip_count": 2,
                    "strongest_examples": {
                        "build_up_candidate": [
                            {
                                "asset": "asset_a.mp4",
                                "event_index": 1,
                                "output_path": "clip.mp4",
                                "linked_actor_group_id": "group_1",
                                "clip_confidence_context": {
                                    "side_confidence": 0.9,
                                    "jersey_cue_confidence": 0.8,
                                },
                            }
                        ]
                    },
                }
            ],
        }
    ]

    result = build_cross_asset_candidate_profiles(consolidation_summary, per_asset_profiles, config=cfg)

    assert len(result["cross_asset_profiles"]) == 1
    profile = result["cross_asset_profiles"][0]
    assert profile["total_clip_count"] == 2
    assert profile["per_asset_clip_counts"]["asset_a.mp4"] == 2
    assert profile["per_asset_clip_counts"]["asset_b.mp4"] == 0


if __name__ == "__main__":
    test_cross_asset_profiles_generated_deterministically()
    test_cross_asset_profiles_strongest_examples_selected()
    test_cross_asset_profiles_per_asset_clip_counts()
    test_cross_asset_profiles_merge_confidence_propagated()
    test_cross_asset_profiles_deterministic_ordering()
    test_cross_asset_profiles_disabled_returns_empty()
    test_cross_asset_profiles_preserves_consolidation_queries()
    test_cross_asset_profiles_handle_missing_per_asset_profile_entries()
    print("PASS: test_batch73_cross_asset_candidate_profiles")
