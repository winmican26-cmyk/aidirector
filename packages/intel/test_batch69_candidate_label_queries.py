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
    }


def test_label_query_resolves_human_readable_label_deterministically() -> None:
    """Confirm that a human-readable label resolves to the correct raw key."""
    root = Path("temp_batch69_label_query_exact")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    saved = json.loads((root / "candidate_label_query_summary.json").read_text(encoding="utf-8"))

    assert saved["label_query_results"], "label_query_results must not be empty"

    # Find the entry for "Side A #7"
    side_a_7_entry = next(
        (r for r in saved["label_query_results"] if r["original_query_input"] == "Side A #7"),
        None,
    )
    assert side_a_7_entry is not None, "Side A #7 must have a query result"
    assert side_a_7_entry["resolved_candidate_key"] == "side_a_7"
    assert side_a_7_entry["matched_candidate_label"] == "Side A #7"
    assert side_a_7_entry["resolution_mode"] == "exact_label_match"
    assert side_a_7_entry["blocker"] is None
    assert side_a_7_entry["rationale"]


def test_label_query_raw_key_passthrough() -> None:
    """Confirm that raw candidate keys pass through when passthrough is enabled."""
    root = Path("temp_batch69_label_query_passthrough")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg(candidate_label_query_allow_raw_key_passthrough=True))
    saved = json.loads((root / "candidate_label_query_summary.json").read_text(encoding="utf-8"))

    # Find the entry for raw key "side_a_7"
    passthrough_entry = next(
        (r for r in saved["label_query_results"] if r["original_query_input"] == "side_a_7"),
        None,
    )
    assert passthrough_entry is not None, "side_a_7 raw key must have a query result"
    assert passthrough_entry["resolved_candidate_key"] == "side_a_7"
    assert passthrough_entry["resolution_mode"] == "raw_key_passthrough"
    assert passthrough_entry["blocker"] is None


def test_label_query_not_found_blocker() -> None:
    """Confirm that unknown labels produce an explicit not-found blocker."""
    root = Path("temp_batch69_label_query_not_found")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    from football_pipeline.candidate_label_queries import resolve_label_query

    # Build candidate labels manually.
    candidate_labels = [
        {
            "candidate_key": "side_a_7",
            "candidate_label": "Side A #7",
            "label_confidence_mode": "strong",
            "label_rationale": "test",
        },
    ]
    cfg = _cfg()

    result = resolve_label_query("Nonexistent Label #99", candidate_labels, config=cfg)
    assert result["blocker"] == "candidate_label_not_found"
    assert result["resolved_candidate_key"] is None
    assert result["matched_candidate_label"] is None


def test_label_query_ambiguous_blocker() -> None:
    """Confirm that ambiguous labels produce an explicit ambiguous blocker."""
    root = Path("temp_batch69_label_query_ambiguous")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    from football_pipeline.candidate_label_queries import resolve_label_query

    # Two candidates with the same label — simulates ambiguity.
    candidate_labels = [
        {
            "candidate_key": "side_a_7",
            "candidate_label": "Player 7",
            "label_confidence_mode": "strong",
            "label_rationale": "test",
        },
        {
            "candidate_key": "side_b_7",
            "candidate_label": "Player 7",
            "label_confidence_mode": "strong",
            "label_rationale": "test",
        },
    ]
    cfg = _cfg()

    result = resolve_label_query("Player 7", candidate_labels, config=cfg)
    assert result["blocker"] == "candidate_label_ambiguous"
    assert result["resolved_candidate_key"] is None
    assert "ambiguous_candidates" in result
    assert len(result["ambiguous_candidates"]) == 2


def test_label_query_disabled_returns_empty() -> None:
    """Confirm that when label query is disabled, the summary is empty with a blocker."""
    root = Path("temp_batch69_label_query_disabled")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg(candidate_label_query_enabled=False))
    saved = json.loads((root / "candidate_label_query_summary.json").read_text(encoding="utf-8"))

    assert saved["label_query_results"] == []
    assert any(b["reason"] == "candidate_label_query_disabled" for b in saved["blockers"])


def test_label_query_preserves_existing_candidate_query() -> None:
    """Confirm that adding label queries does not break the existing candidate query behavior."""
    root = Path("temp_batch69_label_query_preservation")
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

    # Candidate query still works (raw-key based).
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

    # Label query works too.
    label_query = results["candidate_label_query_summary"]
    assert label_query["label_query_results"]
    assert any(
        r["original_query_input"] == "Side A #7" and r["resolved_candidate_key"] == "side_a_7"
        for r in label_query["label_query_results"]
    )

    # Labels still work.
    labels = results["candidate_label_summary"]
    assert labels["candidate_labels"]
    assert any(e["candidate_key"] == "side_a_7" for e in labels["candidate_labels"])


def test_label_query_case_insensitive_by_default() -> None:
    """Confirm that label matching is case-insensitive by default."""
    root = Path("temp_batch69_label_query_case_insensitive")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    from football_pipeline.candidate_label_queries import resolve_label_query

    candidate_labels = [
        {
            "candidate_key": "side_a_7",
            "candidate_label": "Side A #7",
            "label_confidence_mode": "strong",
            "label_rationale": "test",
        },
    ]
    cfg = _cfg(candidate_label_query_case_sensitive=False)

    # All these variants should match.
    for variant in ["Side A #7", "side a #7", "SIDE A #7", "side a #7"]:
        result = resolve_label_query(variant, candidate_labels, config=cfg)
        assert result["resolved_candidate_key"] == "side_a_7", f"case-insensitive match failed for '{variant}'"


def test_label_query_case_sensitive_when_configured() -> None:
    """Confirm that label matching is case-sensitive when configured."""
    root = Path("temp_batch69_label_query_case_sensitive")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    from football_pipeline.candidate_label_queries import resolve_label_query

    candidate_labels = [
        {
            "candidate_key": "side_a_7",
            "candidate_label": "Side A #7",
            "label_confidence_mode": "strong",
            "label_rationale": "test",
        },
    ]
    cfg = _cfg(candidate_label_query_case_sensitive=True)

    # Exact case should match.
    result_exact = resolve_label_query("Side A #7", candidate_labels, config=cfg)
    assert result_exact["resolved_candidate_key"] == "side_a_7"
    assert result_exact["blocker"] is None

    # Wrong case should NOT match.
    result_lower = resolve_label_query("side a #7", candidate_labels, config=cfg)
    assert result_lower["blocker"] == "candidate_label_not_found"


if __name__ == "__main__":
    test_label_query_resolves_human_readable_label_deterministically()
    test_label_query_raw_key_passthrough()
    test_label_query_not_found_blocker()
    test_label_query_ambiguous_blocker()
    test_label_query_disabled_returns_empty()
    test_label_query_preserves_existing_candidate_query()
    test_label_query_case_insensitive_by_default()
    test_label_query_case_sensitive_when_configured()
    print("PASS: test_batch69_candidate_label_queries")
