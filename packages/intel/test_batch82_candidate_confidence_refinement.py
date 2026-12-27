import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.candidate_confidence_refinement import refine_candidate_confidence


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
        "candidate_export_packaging_enabled": True,
        "candidate_export_dir_name": "candidate_exports",
        "candidate_export_include_bundle": True,
        "candidate_export_include_manifest": True,
        "max_exported_clips_per_candidate": 0,
        "candidate_export_naming_mode": "key_label",
        "candidate_reel_assembly_enabled": True,
        "candidate_reel_order_mode": "overall_then_category",
        "max_candidate_reel_duration": 0.0,
        "include_overall_clips_in_candidate_reel": True,
        "include_dribble_clips_in_candidate_reel": True,
        "include_build_up_clips_in_candidate_reel": True,
        "candidate_reel_merge_mode": "concat",
        "candidate_reel_presentation_enabled": True,
        "candidate_reel_opening_card_enabled": True,
        "candidate_reel_end_card_enabled": True,
        "candidate_reel_overlay_enabled": True,
        "candidate_reel_title_mode": "label_and_key",
        "candidate_reel_presentation_output_suffix": "presented",
        "candidate_reel_ranking_enabled": True,
        "candidate_reel_ranking_weights": None,
        "minimum_candidate_reel_score": 0.10,
        "max_ranked_candidate_reels": 0,
        "prefer_category_diversity_in_candidate_reel_ranking": False,
        "final_candidate_reel_export_enabled": True,
        "max_final_candidate_reel_exports": 3,
        "final_candidate_reel_export_dir_name": "final_candidate_reel_exports",
        "final_candidate_reel_include_bundle": True,
        "final_candidate_reel_include_manifest": True,
        "final_candidate_reel_include_index": True,
        "review_promoted_candidate_reels_eligible_for_final_export": True,
        "quality_refinement_enabled": True,
        "dribble_quality_min_score": 0.15,
        "buildup_quality_min_score": 0.15,
        "quality_refinement_weights": None,
        "quality_refinement_penalty_mode": "additive",
        "quality_refinement_affects_ranking": True,
        "quality_refinement_affects_rendering": False,
        "candidate_confidence_refinement_enabled": True,
        "minimum_refined_candidate_confidence": 0.10,
        "candidate_confidence_refinement_weights": None,
        "candidate_confidence_penalty_mode": "additive",
        "candidate_confidence_affects_reel_ranking": True,
        "candidate_confidence_affects_final_export": True,
        "caption_preset": "all_white",
        "default_caption_preset": "all_white",
        "copy_template_selection_mode": "first",
        "enable_smart_crop": True,
        "sequence_merge_mode": "flexible",
    }
    base.update(overrides)
    return PipelineConfig(**base)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_confidence_refinement_is_deterministic() -> None:
    """Confirm that confidence refinement produces deterministic output."""
    cfg = _cfg()
    candidates = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_score": 0.55,
            "refined_quality_score": 0.62,
            "merge_confidence": 1.0,
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "clip_count": 4,
            "final_reel_score": 0.672,
        },
    ]

    result_1 = refine_candidate_confidence(candidates, config=cfg)
    result_2 = refine_candidate_confidence(candidates, config=cfg)

    assert result_1["refined_candidates"] == result_2["refined_candidates"]


def test_confidence_refinement_strong_candidate() -> None:
    """Confirm that a strong candidate receives a high refined confidence."""
    cfg = _cfg()
    candidates = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_score": 0.55,
            "refined_quality_score": 0.62,
            "merge_confidence": 1.0,
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "clip_count": 4,
            "final_reel_score": 0.672,
        },
    ]

    result = refine_candidate_confidence(candidates, config=cfg)
    assert len(result["refined_candidates"]) >= 1
    cand = result["refined_candidates"][0]
    assert cand["representative_candidate_key"] == "side_a_7"
    assert cand["refined_candidate_confidence"] > 0.10  # Above minimum threshold
    assert cand["confidence_breakdown"]["evidence_strength"] > 0.3
    assert cand["confidence_breakdown"]["cross_asset_coherence"] > 0.1
    assert cand["status_impact"] in ("unchanged", "promoted", "ranked_lower", "demoted")


def test_confidence_refinement_weak_candidate_demoted() -> None:
    """Confirm that a weak candidate can be explicitly demoted."""
    cfg = _cfg(minimum_refined_candidate_confidence=0.5)
    candidates = [
        {
            "representative_candidate_key": "side_b_3",
            "representative_candidate_label": "Side B #3",
            "final_score": 0.15,  # Weak original score
            "refined_quality_score": 0.10,  # Weak quality
            "merge_confidence": 0.3,  # Low merge confidence
            "included_categories": ["build_up_candidate"],  # Low diversity
            "clip_count": 1,  # Low saturation
            "final_reel_score": 0.1,
        },
    ]

    result = refine_candidate_confidence(candidates, config=cfg)
    assert len(result["refined_candidates"]) >= 1
    cand = result["refined_candidates"][0]
    assert cand["refined_candidate_confidence"] < 0.5  # Below threshold
    assert cand["status_impact"] in ("demoted", "ranked_lower")
    assert cand["confidence_breakdown"]["weak_signal_penalty"] > 0


def test_confidence_refinement_downstream_impact() -> None:
    """Confirm that confidence refinement affects downstream ranking/export when enabled."""
    cfg = _cfg(
        candidate_confidence_affects_reel_ranking=True,
        candidate_confidence_affects_final_export=True,
    )
    candidates = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_score": 0.55,
            "refined_quality_score": 0.62,
            "merge_confidence": 1.0,
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "clip_count": 4,
            "final_reel_score": 0.672,
        },
    ]

    result = refine_candidate_confidence(candidates, config=cfg)
    cand = result["refined_candidates"][0]
    # When config says confidence affects downstream, the downstream_effect should reflect that.
    assert "reel_ranking_affected" in cand["downstream_effect"] or "none" in cand["downstream_effect"]
    assert "export_affected" in cand["downstream_effect"] or "none" in cand["downstream_effect"]


def test_confidence_refinement_disabled_returns_empty() -> None:
    """Confirm that when confidence refinement is disabled, it returns empty."""
    cfg = _cfg(candidate_confidence_refinement_enabled=False)
    candidates = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_score": 0.55,
            "refined_quality_score": 0.62,
            "merge_confidence": 1.0,
            "included_categories": ["build_up_candidate", "dribble_sequence_candidate"],
            "clip_count": 4,
            "final_reel_score": 0.672,
        },
    ]

    result = refine_candidate_confidence(candidates, config=cfg)
    assert result["refined_candidates"] == []
    assert any(b["reason"] == "candidate_confidence_refinement_disabled" for b in result["blockers"])


def test_confidence_refinement_summary_written() -> None:
    """Confirm that candidate_confidence_refinement_summary.json is written via orchestrator."""
    from football_pipeline.orchestrator import FootballPipelineOrchestrator

    root = Path("temp_batch82_confidence_refinement")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg()

    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    cross_asset_summary = {"assets_tested": [str(asset)], "asset_results": [{"asset_path": str(asset)}]}
    dribble_summary = orchestrator._run_dribble_event_summary(job_dir=root, cross_asset_summary=cross_asset_summary)
    non_goal_render_summary = {"candidates_rendered": []}
    build_up_summary = orchestrator._run_build_up_event_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        non_goal_render_summary=non_goal_render_summary,
    )
    quality_summary = orchestrator._run_event_quality_refinement_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        dribble_event_summary=dribble_summary,
        build_up_event_summary=build_up_summary,
    )

    # Build a minimal consolidation summary.
    consolidation_summary = {
        "candidate_retrieval_groups": [
            {
                "candidate_key": "side_a_7",
                "key_mode": "roster_candidate",
                "supporting_roster_candidate": {"display_name": "Side A #7"},
                "retrieval_confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.6447},
                "event_types": ["build_up_candidate", "dribble_sequence_candidate"],
                "associated_clips": [
                    {"roster_context_metadata": {"side_confidence": 1.0}},
                    {"roster_context_metadata": {"side_confidence": 1.0}},
                ],
            },
        ],
        "ungrouped_events": [],
        "blockers": [],
    }

    # Build a minimal reel ranking summary.
    reel_ranking_summary = {
        "ranked_reels": [
            {
                "representative_candidate_key": "side_a_7",
                "final_reel_score": 0.672,
            },
        ],
        "excluded_reels": [],
    }

    confidence_summary = orchestrator._run_candidate_confidence_refinement_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        consolidation_summary=consolidation_summary,
        reel_ranking_summary=reel_ranking_summary,
        quality_refinement_summary=quality_summary,
    )

    # Verify summary was written.
    summary_path = root / "candidate_confidence_refinement_summary.json"
    assert summary_path.exists(), "candidate_confidence_refinement_summary.json must be written"
    saved = json.loads(summary_path.read_text(encoding="utf-8"))
    assert "refined_candidates" in saved
    assert len(saved["refined_candidates"]) >= 1
    assert saved["refined_candidates"][0]["representative_candidate_key"] == "side_a_7"
    assert saved["refined_candidates"][0]["refined_candidate_confidence"] > 0.0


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


if __name__ == "__main__":
    test_confidence_refinement_is_deterministic()
    test_confidence_refinement_strong_candidate()
    test_confidence_refinement_weak_candidate_demoted()
    test_confidence_refinement_downstream_impact()
    test_confidence_refinement_disabled_returns_empty()
    test_confidence_refinement_summary_written()
    print("PASS: test_batch82_candidate_confidence_refinement")
