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
        "cross_asset_candidate_ranking_enabled": True,
        "cross_asset_candidate_ranking_weights": None,
        "minimum_cross_asset_candidate_score": 0.10,
        "max_ranked_cross_asset_candidates": 0,
        "prefer_event_diversity_in_candidate_ranking": False,
        "candidate_clip_selection_enabled": True,
        "max_top_overall_clips_per_candidate": 3,
        "max_top_dribble_clips_per_candidate": 2,
        "max_top_build_up_clips_per_candidate": 2,
        "candidate_clip_selection_sort_mode": "confidence_desc_then_index",
        "candidate_clip_selection_min_confidence": 0.0,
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
    cross_asset_ranking_summary = orchestrator._run_cross_asset_candidate_ranking_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        cross_asset_profile_summary=cross_asset_profile_summary,
    )
    candidate_clip_selection_summary = orchestrator._run_candidate_clip_selection_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        ranking_summary=cross_asset_ranking_summary,
        cross_asset_query_summary=cross_asset_query_summary,
    )
    return {
        "consolidation_summary": consolidation_summary,
        "cross_asset_query_summary": cross_asset_query_summary,
        "cross_asset_profile_summary": cross_asset_profile_summary,
        "cross_asset_ranking_summary": cross_asset_ranking_summary,
        "candidate_clip_selection_summary": candidate_clip_selection_summary,
        "per_asset_profiles": per_asset_profiles,
    }


def test_candidate_clip_selection_is_deterministic() -> None:
    """Confirm that candidate-centric clip selection is deterministic."""
    root = Path("temp_batch75_clip_selection")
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
    keys_1 = [s["representative_candidate_key"] for s in results_1["candidate_clip_selection_summary"]["candidate_clip_selections"]]
    overall_1 = {s["representative_candidate_key"]: len(s["top_overall_clips"]) for s in results_1["candidate_clip_selection_summary"]["candidate_clip_selections"]}

    results_2 = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    keys_2 = [s["representative_candidate_key"] for s in results_2["candidate_clip_selection_summary"]["candidate_clip_selections"]]
    overall_2 = {s["representative_candidate_key"]: len(s["top_overall_clips"]) for s in results_2["candidate_clip_selection_summary"]["candidate_clip_selections"]}

    assert keys_1 == keys_2, "clip selection order must be deterministic"
    assert overall_1 == overall_2, "clip counts must be deterministic"


def test_candidate_clip_selection_top_overall() -> None:
    """Confirm that top overall clips are selected correctly."""
    root = Path("temp_batch75_clip_selection_overall")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(max_top_overall_clips_per_candidate=3)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    selections = results["candidate_clip_selection_summary"]["candidate_clip_selections"]
    side_a_7 = next((s for s in selections if s["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7 is not None, "side_a_7 must have a clip selection"
    assert len(side_a_7["top_overall_clips"]) <= 3, "top overall clips must respect max limit"
    assert len(side_a_7["top_overall_clips"]) >= 1, "must have at least 1 overall clip"


def test_candidate_clip_selection_dribble_and_build_up() -> None:
    """Confirm that dribble and build-up clips are selected correctly."""
    root = Path("temp_batch75_clip_selection_categories")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(max_top_dribble_clips_per_candidate=2, max_top_build_up_clips_per_candidate=2)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    selections = results["candidate_clip_selection_summary"]["candidate_clip_selections"]
    side_a_7 = next((s for s in selections if s["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7 is not None
    assert len(side_a_7["top_dribble_clips"]) <= 2, "dribble clips must respect max limit"
    assert len(side_a_7["top_build_up_clips"]) <= 2, "build-up clips must respect max limit"
    # Verify category content is correct.
    for clip in side_a_7["top_dribble_clips"]:
        assert clip["event_type"] == "dribble_sequence_candidate"
    for clip in side_a_7["top_build_up_clips"]:
        assert clip["event_type"] == "build_up_candidate"


def test_candidate_clip_selection_empty_category() -> None:
    """Confirm that empty categories are explicitly stated."""
    from football_pipeline.candidate_clip_selection import select_candidate_clips

    cfg = _cfg()
    ranked_candidates = [
        {
            "representative_candidate_key": "side_a_99",
            "representative_candidate_label": "Side A #99",
            "rank": 1,
            "final_candidate_score": 0.5,
            "score_breakdown": {},
            "rationale": "test",
            "exclusion_reason": None,
        },
    ]
    cross_asset_query_results = [
        {
            "query_consolidated_candidate_key": "side_a_99",
            "query_filters_used": {"event_type_filter": None, "asset_filter": None, "min_confidence": 0.6},
            "matching_clips_events": [],  # No clips at all.
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": {"merge_confidence": 0.5},
            "rationale": "test",
            "blocker": None,
        },
    ]

    result = select_candidate_clips(ranked_candidates, cross_asset_query_results, config=cfg)
    assert len(result["candidate_clip_selections"]) == 1
    selection = result["candidate_clip_selections"][0]
    assert selection["representative_candidate_key"] == "side_a_99"
    assert selection["top_overall_clips"] == []
    assert selection["top_dribble_clips"] == []
    assert selection["top_build_up_clips"] == []
    assert "top_overall_clips" in selection["empty_categories"]
    assert "top_dribble_clips" in selection["empty_categories"]
    assert "top_build_up_clips" in selection["empty_categories"]


def test_candidate_clip_selection_disabled_returns_empty() -> None:
    """Confirm that when clip selection is disabled, the summary is empty with a blocker."""
    from football_pipeline.candidate_clip_selection import select_candidate_clips

    cfg = _cfg(candidate_clip_selection_enabled=False)
    ranked_candidates = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "rank": 1,
            "final_candidate_score": 0.7,
            "score_breakdown": {},
            "rationale": "test",
            "exclusion_reason": None,
        },
    ]
    cross_asset_query_results = []

    result = select_candidate_clips(ranked_candidates, cross_asset_query_results, config=cfg)
    assert result["candidate_clip_selections"] == []
    assert any(b["reason"] == "candidate_clip_selection_disabled" for b in result["blockers"])


def test_candidate_clip_selection_preserves_ranking_profile_query() -> None:
    """Confirm that clip selection does not break ranking, profile, or query flows."""
    root = Path("temp_batch75_clip_selection_preservation")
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
    assert results["consolidation_summary"]["consolidated_candidates"]

    # Cross-asset queries still work.
    assert results["cross_asset_query_summary"]["cross_asset_query_results"]

    # Cross-asset profiles still work.
    assert results["cross_asset_profile_summary"]["cross_asset_profiles"]

    # Ranking still works.
    assert results["cross_asset_ranking_summary"]["ranked_candidates"]

    # Clip selection works.
    clip_sel = results["candidate_clip_selection_summary"]
    assert clip_sel["candidate_clip_selections"]
    assert any(s["representative_candidate_key"] == "side_a_7" for s in clip_sel["candidate_clip_selections"])


def test_candidate_clip_selection_artifact_written() -> None:
    """Confirm that candidate_clip_selection_summary.json is written to disk."""
    root = Path("temp_batch75_clip_selection_artifact")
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

    _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    saved = json.loads((root / "candidate_clip_selection_summary.json").read_text(encoding="utf-8"))

    assert saved["candidate_clip_selections"]
    side_a_7 = next((s for s in saved["candidate_clip_selections"] if s["representative_candidate_key"] == "side_a_7"), None)
    assert side_a_7 is not None
    assert "top_overall_clips" in side_a_7
    assert "top_dribble_clips" in side_a_7
    assert "top_build_up_clips" in side_a_7
    assert "selection_rationale" in side_a_7


if __name__ == "__main__":
    test_candidate_clip_selection_is_deterministic()
    test_candidate_clip_selection_top_overall()
    test_candidate_clip_selection_dribble_and_build_up()
    test_candidate_clip_selection_empty_category()
    test_candidate_clip_selection_disabled_returns_empty()
    test_candidate_clip_selection_preserves_ranking_profile_query()
    test_candidate_clip_selection_artifact_written()
    print("PASS: test_batch75_candidate_clip_selection")
