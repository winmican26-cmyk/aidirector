import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from football_pipeline.config import PipelineConfig
from football_pipeline.event_quality_refinement import refine_event_quality, refine_event_quality_batch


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

def test_dribble_quality_refinement_is_deterministic() -> None:
    """Confirm that dribble quality scoring is deterministic."""
    cfg = _cfg()
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "dribble_candidate",
        "final_score": 0.55,
        "score_breakdown": {
            "sustained_motion_score": 0.7,
            "motion_stability_score": 0.6,
            "directional_continuity_score": 0.65,
            "low_cut_density_score": 0.5,
            "attack_phase_build_score": 0.55,
            "audio_support_score": 0.3,
        },
        "candidate_window": {"duration_seconds": 5.0},
    }

    result_1 = refine_event_quality(event=event, config=cfg)
    result_2 = refine_event_quality(event=event, config=cfg)

    assert result_1["refined_quality_score"] == result_2["refined_quality_score"]
    assert result_1["quality_breakdown"] == result_2["quality_breakdown"]


def test_dribble_quality_refinement_scores() -> None:
    """Confirm that strong dribble candidates receive good refined scores."""
    cfg = _cfg()
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "dribble_candidate",
        "final_score": 0.55,
        "score_breakdown": {
            "sustained_motion_score": 0.8,
            "motion_stability_score": 0.75,
            "directional_continuity_score": 0.8,
            "low_cut_density_score": 0.6,
            "attack_phase_build_score": 0.7,
            "audio_support_score": 0.4,
        },
        "candidate_window": {"duration_seconds": 5.0},
    }

    result = refine_event_quality(event=event, config=cfg)
    assert result["refined_quality_score"] is not None
    assert result["refined_quality_score"] > 0.15  # Above minimum threshold
    assert result["status_impact"] == "unchanged"
    assert result["quality_breakdown"]["progression_stability"] > 0.5
    assert result["quality_breakdown"]["motion_continuity_shape"] > 0.3


def test_dribble_weak_quality_suppression() -> None:
    """Confirm that weak dribble candidates are suppressed or down-ranked."""
    cfg = _cfg(dribble_quality_min_score=0.5)
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "dribble_candidate",
        "final_score": 0.45,
        "score_breakdown": {
            "sustained_motion_score": 0.2,  # Weak sustained motion
            "motion_stability_score": 0.1,  # Very unstable
            "directional_continuity_score": 0.15,  # Low directional
            "low_cut_density_score": 0.3,
            "attack_phase_build_score": 0.3,
            "audio_support_score": 0.1,
        },
        "candidate_window": {"duration_seconds": 10.0},  # Overlong
    }

    result = refine_event_quality(event=event, config=cfg)
    assert result["refined_quality_score"] is not None
    assert result["refined_quality_score"] < 0.5  # Below minimum threshold
    assert result["status_impact"] in ("suppressed", "already_below", "ranked_lower")
    assert result["quality_breakdown"]["overlong_penalty"] > 0
    assert result["quality_breakdown"]["weak_signal_penalty"] > 0


def test_buildup_quality_refinement_scores() -> None:
    """Confirm that build-up candidates receive refined quality scores."""
    cfg = _cfg()
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "build_up_candidate",
        "final_score": 0.50,
        "score_breakdown": {
            "motion_concentration_score": 0.6,
            "shot_change_score": 0.4,
            "proximity_to_downstream_score": 0.7,
            "event_structure_score": 0.65,
            "audio_build_score": 0.35,
        },
        "candidate_window": {"window_duration_seconds": 5.0},
        "window_duration_seconds": 5.0,
    }

    result = refine_event_quality(event=event, config=cfg)
    assert result["refined_quality_score"] is not None
    assert result["refined_quality_score"] > 0.15
    assert "pre_payoff_coherence" in result["quality_breakdown"]
    assert result["status_impact"] == "unchanged"


def test_buildup_weak_quality_suppression() -> None:
    """Confirm that weak build-up candidates are suppressed."""
    cfg = _cfg(buildup_quality_min_score=0.5)
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "build_up_candidate",
        "final_score": 0.40,
        "score_breakdown": {
            "motion_concentration_score": 0.15,  # Very weak motion
            "shot_change_score": 0.8,  # High shot change = editing noise
            "proximity_to_downstream_score": 0.1,  # Far from payoff
            "event_structure_score": 0.15,  # Poor structure
            "audio_build_score": 0.1,
        },
        "candidate_window": {"window_duration_seconds": 12.0},
        "window_duration_seconds": 12.0,
    }

    result = refine_event_quality(event=event, config=cfg)
    assert result["refined_quality_score"] is not None
    assert result["refined_quality_score"] < 0.5
    assert result["status_impact"] in ("suppressed", "already_below", "ranked_lower")


def test_quality_refinement_disabled_returns_empty() -> None:
    """Confirm that when quality refinement is disabled, it returns empty."""
    cfg = _cfg(quality_refinement_enabled=False)
    event = {
        "asset": "test.mp4",
        "event_index": 0,
        "event_type": "dribble_candidate",
        "final_score": 0.55,
        "score_breakdown": {},
        "candidate_window": {},
    }

    result = refine_event_quality(event=event, config=cfg)
    assert result["refined_quality_score"] is None
    assert result["quality_blockers"] == ["quality_refinement_disabled"]


def test_batch_quality_refinement() -> None:
    """Confirm that batch refinement processes multiple events."""
    cfg = _cfg()
    events = [
        {
            "asset": "test.mp4",
            "event_index": 0,
            "event_type": "dribble_candidate",
            "final_score": 0.55,
            "score_breakdown": {
                "sustained_motion_score": 0.7,
                "motion_stability_score": 0.6,
                "directional_continuity_score": 0.65,
                "low_cut_density_score": 0.5,
                "attack_phase_build_score": 0.55,
                "audio_support_score": 0.3,
            },
            "candidate_window": {"duration_seconds": 5.0},
        },
        {
            "asset": "test.mp4",
            "event_index": 1,
            "event_type": "build_up_candidate",
            "final_score": 0.50,
            "score_breakdown": {
                "motion_concentration_score": 0.6,
                "shot_change_score": 0.4,
                "proximity_to_downstream_score": 0.7,
                "event_structure_score": 0.65,
                "audio_build_score": 0.35,
            },
            "candidate_window": {"window_duration_seconds": 5.0},
            "window_duration_seconds": 5.0,
        },
    ]

    result = refine_event_quality_batch(events=events, config=cfg)
    assert len(result["refined_events"]) == 2
    assert result["refined_events"][0]["refined_quality_score"] is not None
    assert result["refined_events"][1]["refined_quality_score"] is not None


def test_quality_refinement_summary_written() -> None:
    """Confirm that event_quality_refinement_summary.json is written via orchestrator."""
    from football_pipeline.orchestrator import FootballPipelineOrchestrator

    root = Path("temp_batch81_quality_refinement")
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

    # Verify summary was written.
    summary_path = root / "event_quality_refinement_summary.json"
    assert summary_path.exists(), "event_quality_refinement_summary.json must be written"
    saved = json.loads(summary_path.read_text(encoding="utf-8"))
    assert "refined_events" in saved
    assert len(saved["refined_events"]) >= 1 or saved.get("blockers")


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
    test_dribble_quality_refinement_is_deterministic()
    test_dribble_quality_refinement_scores()
    test_dribble_weak_quality_suppression()
    test_buildup_quality_refinement_scores()
    test_buildup_weak_quality_suppression()
    test_quality_refinement_disabled_returns_empty()
    test_batch_quality_refinement()
    test_quality_refinement_summary_written()
    print("PASS: test_batch81_event_quality_refinement")
