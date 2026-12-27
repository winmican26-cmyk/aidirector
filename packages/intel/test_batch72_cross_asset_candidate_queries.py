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
    return {
        "consolidation_summary": consolidation_summary,
        "cross_asset_query_summary": cross_asset_query_summary,
        "per_asset_profiles": per_asset_profiles,
    }


def test_cross_asset_query_returns_results_for_consolidated_candidate() -> None:
    """Confirm that cross-asset queries return clips across multiple assets."""
    root = Path("temp_batch72_cross_asset_query")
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
    saved = json.loads((root / "cross_asset_candidate_query_summary.json").read_text(encoding="utf-8"))

    assert saved["cross_asset_query_results"], "cross_asset_query_results must not be empty"

    # Find the unfiltered query for side_a_7.
    unfiltered = next(
        (r for r in saved["cross_asset_query_results"] if r["query_consolidated_candidate_key"] == "side_a_7" and r["query_filters_used"]["event_type_filter"] is None and r["query_filters_used"]["asset_filter"] is None),
        None,
    )
    assert unfiltered is not None, "Unfiltered query for side_a_7 must exist"
    assert unfiltered["total_clip_count"] >= 2, "Must have clips from both assets"
    assert len(unfiltered["contributing_assets"]) == 2, "Must span 2 assets"
    assert "build_up_candidate" in unfiltered["event_types_returned"]
    assert "dribble_sequence_candidate" in unfiltered["event_types_returned"]
    assert unfiltered["blocker"] is None


def test_cross_asset_query_deterministic() -> None:
    """Confirm that cross-asset query results are deterministic."""
    root = Path("temp_batch72_cross_asset_query_deterministic")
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
    saved_1 = json.loads((root / "cross_asset_candidate_query_summary.json").read_text(encoding="utf-8"))
    results_1_clips = [
        (r["query_consolidated_candidate_key"], r["query_filters_used"]["event_type_filter"], r["total_clip_count"])
        for r in saved_1["cross_asset_query_results"]
    ]

    results_2 = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    saved_2 = json.loads((root / "cross_asset_candidate_query_summary.json").read_text(encoding="utf-8"))
    results_2_clips = [
        (r["query_consolidated_candidate_key"], r["query_filters_used"]["event_type_filter"], r["total_clip_count"])
        for r in saved_2["cross_asset_query_results"]
    ]

    assert results_1_clips == results_2_clips, "Cross-asset query results must be deterministic"


def test_cross_asset_query_event_type_filter() -> None:
    """Confirm that event-type filtering works across assets."""
    root = Path("temp_batch72_cross_asset_query_event_type")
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
    saved = json.loads((root / "cross_asset_candidate_query_summary.json").read_text(encoding="utf-8"))

    # Find the dribble_sequence_candidate filtered query.
    dribble_query = next(
        (r for r in saved["cross_asset_query_results"] if r["query_consolidated_candidate_key"] == "side_a_7" and r["query_filters_used"]["event_type_filter"] == "dribble_sequence_candidate"),
        None,
    )
    assert dribble_query is not None, "Dribble filter query must exist"
    assert dribble_query["blocker"] is None or dribble_query["total_clip_count"] >= 1
    if dribble_query["blocker"] is None:
        assert all(
            e["event_type"] == "dribble_sequence_candidate" for e in dribble_query["matching_clips_events"]
        ), "All returned clips must be dribble_sequence_candidate"


def test_cross_asset_query_asset_filter() -> None:
    """Confirm that asset filtering works."""
    root = Path("temp_batch72_cross_asset_query_asset_filter")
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
    saved = json.loads((root / "cross_asset_candidate_query_summary.json").read_text(encoding="utf-8"))

    # Find the consolidated bucket to get the actual asset paths.
    consolidated = next(
        (c for c in saved["cross_asset_query_results"] if c["query_consolidated_candidate_key"] == "side_a_7" and c["query_filters_used"]["event_type_filter"] is None and c["query_filters_used"]["asset_filter"] is None),
        None,
    )
    assert consolidated is not None
    actual_assets = consolidated["contributing_assets"]
    assert len(actual_assets) == 2

    asset_a_path = actual_assets[0]  # First contributing asset.

    # Find the asset_a filtered query.
    asset_a_query = next(
        (r for r in saved["cross_asset_query_results"] if r["query_consolidated_candidate_key"] == "side_a_7" and r["query_filters_used"]["asset_filter"] == asset_a_path),
        None,
    )
    assert asset_a_query is not None, f"Asset A filter query must exist for {asset_a_path}"
    if asset_a_query["blocker"] is None:
        assert len(asset_a_query["contributing_assets"]) == 1, "Must only include asset A"


def test_cross_asset_query_no_result_blocker() -> None:
    """Confirm that no-result cases remain explicit."""
    from football_pipeline.cross_asset_candidate_queries import query_cross_asset_candidates

    cfg = _cfg()

    consolidation_summary = {
        "consolidated_candidates": [
            {
                "representative_candidate_key": "side_a_7",
                "representative_candidate_label": "Side A #7",
                "source_assets": ["asset_a.mp4"],
                "source_profiles": [
                    {
                        "asset": "asset_a.mp4",
                        "candidate_key": "side_a_7",
                        "candidate_label": "Side A #7",
                        "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    },
                ],
                "merge_confidence": 1.0,
                "event_type_mix": ["dribble_sequence_candidate"],
                "total_clip_count": 1,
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
                    "candidate_label": "Side A #7",
                    "key_mode": "roster_candidate",
                    "clip_count": 1,
                    "event_type_mix": ["dribble_sequence_candidate"],
                    "strongest_examples": {},  # No examples → fallback path.
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_000"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
            ],
        },
    ]

    # Query for a non-existent candidate.
    result = query_cross_asset_candidates(
        consolidation_summary,
        per_asset_profiles,
        config=cfg,
        representative_key="nonexistent_99",
    )
    assert result["blocker"] == "consolidated_candidate_not_found"
    assert result["matching_clips_events"] == []
    assert result["total_clip_count"] == 0


def test_cross_asset_query_disabled_returns_empty() -> None:
    """Confirm that when cross-asset querying is disabled, the summary is empty with a blocker."""
    from football_pipeline.cross_asset_candidate_queries import query_cross_asset_candidates

    cfg = _cfg(cross_asset_candidate_query_enabled=False)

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

    result = query_cross_asset_candidates(
        consolidation_summary,
        per_asset_profiles,
        config=cfg,
        representative_key="side_a_7",
    )
    assert result["blocker"] == "cross_asset_candidate_query_disabled"
    assert result["matching_clips_events"] == []


def test_cross_asset_query_preserves_consolidation_profiles() -> None:
    """Confirm that cross-asset querying does not break consolidation or per-asset profiles."""
    root = Path("temp_batch72_cross_asset_query_preservation")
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

    # Per-asset profiles still work.
    for profile_summary in results["per_asset_profiles"]:
        assert profile_summary["candidate_profiles"]
        assert any(
            p["candidate_key"] == "side_a_7" for p in profile_summary["candidate_profiles"]
        )

    # Cross-asset queries work.
    query = results["cross_asset_query_summary"]
    assert query["cross_asset_query_results"]


if __name__ == "__main__":
    test_cross_asset_query_returns_results_for_consolidated_candidate()
    test_cross_asset_query_deterministic()
    test_cross_asset_query_event_type_filter()
    test_cross_asset_query_asset_filter()
    test_cross_asset_query_no_result_blocker()
    test_cross_asset_query_disabled_returns_empty()
    test_cross_asset_query_preserves_consolidation_profiles()
    print("PASS: test_batch72_cross_asset_candidate_queries")
