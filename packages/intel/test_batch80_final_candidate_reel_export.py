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
    candidate_export_summary = orchestrator._run_candidate_export_packaging_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        clip_selection_summary=candidate_clip_selection_summary,
    )
    candidate_reel_summary = orchestrator._run_candidate_reel_assembly_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        export_summary=candidate_export_summary,
    )
    candidate_reel_presentation_summary = orchestrator._run_candidate_reel_presentation_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        reel_summary=candidate_reel_summary,
    )
    candidate_reel_ranking_summary = orchestrator._run_candidate_reel_ranking_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        reel_summary=candidate_reel_summary,
        presentation_summary=candidate_reel_presentation_summary,
    )
    final_candidate_reel_export_summary = orchestrator._run_final_candidate_reel_export_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        reel_ranking_summary=candidate_reel_ranking_summary,
    )
    return {
        "consolidation_summary": consolidation_summary,
        "cross_asset_query_summary": cross_asset_query_summary,
        "cross_asset_profile_summary": cross_asset_profile_summary,
        "cross_asset_ranking_summary": cross_asset_ranking_summary,
        "candidate_clip_selection_summary": candidate_clip_selection_summary,
        "candidate_export_summary": candidate_export_summary,
        "candidate_reel_summary": candidate_reel_summary,
        "candidate_reel_presentation_summary": candidate_reel_presentation_summary,
        "candidate_reel_ranking_summary": candidate_reel_ranking_summary,
        "final_candidate_reel_export_summary": final_candidate_reel_export_summary,
        "per_asset_profiles": per_asset_profiles,
    }


def test_final_candidate_reel_export_is_deterministic() -> None:
    """Confirm that final candidate-reel export selection is deterministic."""
    root = Path("temp_batch80_final_export")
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
    export_1 = results_1["final_candidate_reel_export_summary"]
    selected_1 = [s["representative_candidate_key"] for s in export_1["selected_reels"]]
    excluded_1 = [e["representative_candidate_key"] for e in export_1["excluded_reels"]]

    results_2 = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    export_2 = results_2["final_candidate_reel_export_summary"]
    selected_2 = [s["representative_candidate_key"] for s in export_2["selected_reels"]]
    excluded_2 = [e["representative_candidate_key"] for e in export_2["excluded_reels"]]

    assert selected_1 == selected_2, "selected reels must be deterministic"
    assert excluded_1 == excluded_2, "excluded reels must be deterministic"


def test_final_candidate_reel_export_selected_vs_excluded() -> None:
    """Confirm that selected vs excluded reels are explicit."""
    root = Path("temp_batch80_final_export_selection")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(max_final_candidate_reel_exports=1)  # Only select top 1.

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    export = results["final_candidate_reel_export_summary"]

    # At least one should be selected.
    assert len(export["selected_reels"]) >= 1, "at least one reel should be selected"
    # The rest should be excluded with reasons.
    for exc in export["excluded_reels"]:
        assert exc.get("exclusion_reason"), f"excluded reel {exc['representative_candidate_key']} must have exclusion reason"


def test_final_candidate_reel_export_manifest_written() -> None:
    """Confirm that manifest is written when enabled."""
    root = Path("temp_batch80_final_export_manifest")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(final_candidate_reel_include_manifest=True)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    export = results["final_candidate_reel_export_summary"]
    assert export.get("manifest_path"), "manifest_path must be present when enabled"
    manifest_path = Path(export["manifest_path"])
    assert manifest_path.exists(), f"manifest file must exist at {manifest_path}"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert "selected_reels" in manifest
    assert "excluded_reels" in manifest


def test_final_candidate_reel_export_index_written() -> None:
    """Confirm that index (JSON and MD) is written when enabled."""
    root = Path("temp_batch80_final_export_index")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(final_candidate_reel_include_index=True)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    export = results["final_candidate_reel_export_summary"]
    assert export.get("index_json_path"), "index_json_path must be present when enabled"
    assert export.get("index_md_path"), "index_md_path must be present when enabled"

    index_json_path = Path(export["index_json_path"])
    index_md_path = Path(export["index_md_path"])
    assert index_json_path.exists(), f"index JSON file must exist at {index_json_path}"
    assert index_md_path.exists(), f"index MD file must exist at {index_md_path}"

    index = json.loads(index_json_path.read_text(encoding="utf-8"))
    assert "selected_reels" in index
    assert index["total_selected"] >= 1


def test_final_candidate_reel_export_bundle_written() -> None:
    """Confirm that bundle is written when enabled."""
    root = Path("temp_batch80_final_export_bundle")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    cfg = _cfg(final_candidate_reel_include_bundle=True)

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

    results = _run_full_cross_asset_pipeline(root, asset_a, asset_b, cfg)
    export = results["final_candidate_reel_export_summary"]
    assert export.get("bundle_path"), "bundle_path must be present when enabled"
    bundle_path = Path(export["bundle_path"])
    assert bundle_path.exists(), f"bundle file must exist at {bundle_path}"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert "selected_reels" in bundle


def test_final_candidate_reel_export_disabled_returns_empty() -> None:
    """Confirm that when export selection is disabled, the summary is empty with a blocker."""
    from football_pipeline.final_candidate_reel_export import select_final_candidate_reel_exports

    cfg = _cfg(final_candidate_reel_export_enabled=False)
    ranked_reels = [
        {
            "representative_candidate_key": "side_a_7",
            "representative_candidate_label": "Side A #7",
            "final_reel_rank": 1,
            "final_reel_score": 0.672,
            "raw_reel_path": "test_reel.mp4",
            "presented_reel_path": "test_reel_presented.mp4",
            "exclusion_reason": None,
        },
    ]

    result = select_final_candidate_reel_exports(ranked_reels, job_dir=Path("test_dir"), config=cfg)
    assert result["selected_reels"] == []
    assert result["excluded_reels"] == []
    assert any(b["reason"] == "final_candidate_reel_export_disabled" for b in result["blockers"])


def test_final_candidate_reel_export_preserves_ranking() -> None:
    """Confirm that export selection does not break reel ranking behavior."""
    root = Path("temp_batch80_final_export_preservation")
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

    # Reel assembly still works.
    assert results["candidate_reel_summary"]["candidate_reels"]

    # Reel presentation still works.
    assert results["candidate_reel_presentation_summary"]["presented_reels"]

    # Reel ranking still works.
    assert results["candidate_reel_ranking_summary"]["ranked_reels"]

    # Final export works.
    export = results["final_candidate_reel_export_summary"]
    assert export["selected_reels"]
    assert any(s["representative_candidate_key"] == "side_a_7" for s in export["selected_reels"])


def test_final_candidate_reel_export_summary_artifact_written() -> None:
    """Confirm that final_candidate_reel_export_summary.json is written to disk."""
    root = Path("temp_batch80_final_export_artifact")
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
    saved = json.loads((root / "final_candidate_reel_export_summary.json").read_text(encoding="utf-8"))

    assert saved["selected_reels"] or saved["excluded_reels"]
    assert "total_selected" in saved
    assert "total_excluded" in saved
    assert "export_folder" in saved
    assert "config_used" in saved


if __name__ == "__main__":
    test_final_candidate_reel_export_is_deterministic()
    test_final_candidate_reel_export_selected_vs_excluded()
    test_final_candidate_reel_export_manifest_written()
    test_final_candidate_reel_export_index_written()
    test_final_candidate_reel_export_bundle_written()
    test_final_candidate_reel_export_disabled_returns_empty()
    test_final_candidate_reel_export_preserves_ranking()
    test_final_candidate_reel_export_summary_artifact_written()
    print("PASS: test_batch80_final_candidate_reel_export")
