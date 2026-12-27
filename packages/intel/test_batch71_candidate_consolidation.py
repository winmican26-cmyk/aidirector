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


def test_consolidation_merges_same_candidate_across_assets() -> None:
    """Confirm that the same candidate identity across two assets is consolidated."""
    root = Path("temp_batch71_consolidation_merge")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cfg = _cfg(candidate_consolidation_min_confidence=0.60)

    # Build two identical "assets" with the same candidate.
    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    asset_b = root / "asset_b" / "source.mp4"
    asset_b.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_b, "7")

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

    saved = json.loads((root / "candidate_consolidation_summary.json").read_text(encoding="utf-8"))
    assert saved["consolidated_candidates"], "consolidated_candidates must not be empty"

    consolidated = next(
        (c for c in saved["consolidated_candidates"] if c["representative_candidate_key"] == "side_a_7"),
        None,
    )
    assert consolidated is not None, "side_a_7 must be consolidated across assets"
    assert len(consolidated["source_assets"]) == 2
    assert consolidated["merge_confidence"] >= 0.60
    assert consolidated["total_clip_count"] >= 2  # 1 from each asset
    assert "build_up_candidate" in consolidated["event_type_mix"]
    assert "dribble_sequence_candidate" in consolidated["event_type_mix"]
    assert consolidated["rationale"]


def test_consolidation_deterministic() -> None:
    """Confirm that consolidation produces the same result across identical runs."""
    root = Path("temp_batch71_consolidation_deterministic")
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

    per_asset_profiles = []
    for asset_path in [asset_a, asset_b]:
        result = _run_single_asset_pipeline(asset_path.parent, asset_path, cfg)
        per_asset_profiles.append({
            "asset_path": result["asset_path"],
            "candidate_profiles": result["candidate_profile_summary"]["candidate_profiles"],
        })

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    cross_asset_summary = {"assets_tested": [str(asset_a), str(asset_b)]}
    summary_1 = orchestrator._run_candidate_consolidation_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )

    summary_2 = orchestrator._run_candidate_consolidation_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )

    assert summary_1["consolidated_candidates"] == summary_2["consolidated_candidates"]
    assert summary_1["unmerged_profiles"] == summary_2["unmerged_profiles"]


def test_consolidation_keeps_weak_cases_separate() -> None:
    """Confirm that contradictory/weak candidates remain explicitly unmerged."""
    from football_pipeline.candidate_consolidation import consolidate_candidate_profiles

    cfg = _cfg(
        candidate_consolidation_require_same_side=True,
        candidate_consolidation_min_confidence=0.99,  # Very high threshold.
    )

    # Two profiles on different sides.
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
                    "strongest_examples": {},
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_000"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
            ],
        },
        {
            "asset_path": "asset_b.mp4",
            "candidate_profiles": [
                {
                    "candidate_key": "side_b_7",
                    "candidate_label": "Side B #7",
                    "key_mode": "roster_candidate",
                    "clip_count": 1,
                    "event_type_mix": ["build_up_candidate"],
                    "strongest_examples": {},
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_001"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
            ],
        },
    ]

    result = consolidate_candidate_profiles(per_asset_profiles, config=cfg)

    # They should NOT be consolidated because sides differ.
    assert len(result["consolidated_candidates"]) == 0
    assert len(result["unmerged_profiles"]) == 2
    assert result["unmerged_profiles"][0]["reason"] == "no_cross_asset_match_found"
    assert result["unmerged_profiles"][1]["reason"] == "no_cross_asset_match_found"


def test_consolidation_does_not_merge_profiles_from_same_asset() -> None:
    """Confirm consolidation only merges across assets, not within one asset."""
    from football_pipeline.candidate_consolidation import consolidate_candidate_profiles

    cfg = _cfg(candidate_consolidation_min_confidence=0.60)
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
                    "strongest_examples": {},
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_000"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
                {
                    "candidate_key": "side_a_7",
                    "candidate_label": "Side A #7",
                    "key_mode": "roster_candidate",
                    "clip_count": 1,
                    "event_type_mix": ["build_up_candidate"],
                    "strongest_examples": {},
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_001"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
            ],
        },
    ]

    result = consolidate_candidate_profiles(per_asset_profiles, config=cfg)

    assert result["consolidated_candidates"] == []
    assert len(result["unmerged_profiles"]) == 2


def test_consolidation_disabled_returns_empty() -> None:
    """Confirm that when consolidation is disabled, the summary is empty with a blocker."""
    from football_pipeline.candidate_consolidation import consolidate_candidate_profiles

    cfg = _cfg(candidate_consolidation_enabled=False)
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
                    "strongest_examples": {},
                    "confidence_context": {"side_confidence": 1.0, "jersey_cue_confidence": 0.7},
                    "linked_actor_group_ids": ["linked_actor_group_000"],
                    "label_confidence_mode": "strong",
                    "label_rationale": "test",
                    "rationale": "test",
                },
            ],
        },
    ]

    result = consolidate_candidate_profiles(per_asset_profiles, config=cfg)
    assert result["consolidated_candidates"] == []
    assert any(b["reason"] == "candidate_consolidation_disabled" for b in result["blockers"])


def test_consolidation_writes_artifact() -> None:
    """Confirm that candidate_consolidation_summary.json is written to disk."""
    root = Path("temp_batch71_consolidation_artifact")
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

    per_asset_profiles = []
    for asset_path in [asset_a, asset_b]:
        result = _run_single_asset_pipeline(asset_path.parent, asset_path, cfg)
        per_asset_profiles.append({
            "asset_path": result["asset_path"],
            "candidate_profiles": result["candidate_profile_summary"]["candidate_profiles"],
        })

    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    cross_asset_summary = {"assets_tested": [str(asset_a), str(asset_b)]}
    orchestrator._run_candidate_consolidation_summary(
        job_dir=root,
        cross_asset_summary=cross_asset_summary,
        per_asset_profile_summaries=per_asset_profiles,
    )

    saved = json.loads((root / "candidate_consolidation_summary.json").read_text(encoding="utf-8"))
    assert saved["assets_considered"]
    assert saved["consolidated_candidates"] or saved["unmerged_profiles"]
    assert "config_used" in saved


def test_consolidation_preserves_existing_per_asset_profiles() -> None:
    """Confirm that consolidation does not break per-asset profile generation."""
    root = Path("temp_batch71_consolidation_preservation")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    cfg = _cfg()

    asset_a = root / "asset_a" / "source.mp4"
    asset_a.parent.mkdir(parents=True, exist_ok=True)
    _make_numbered_progression_clip(asset_a, "7")

    result_a = _run_single_asset_pipeline(root / "asset_a", asset_a, cfg)

    # Per-asset profiles must still exist.
    assert result_a["candidate_profile_summary"]["candidate_profiles"]
    assert any(p["candidate_key"] == "side_a_7" for p in result_a["candidate_profile_summary"]["candidate_profiles"])


if __name__ == "__main__":
    test_consolidation_merges_same_candidate_across_assets()
    test_consolidation_deterministic()
    test_consolidation_keeps_weak_cases_separate()
    test_consolidation_disabled_returns_empty()
    test_consolidation_writes_artifact()
    test_consolidation_preserves_existing_per_asset_profiles()
    print("PASS: test_batch71_candidate_consolidation")
