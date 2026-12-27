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
    }


def test_candidate_labels_generated_deterministically() -> None:
    """Confirm that human-readable labels are generated deterministically."""
    root = Path("temp_batch68_candidate_labels")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    labels = results["candidate_label_summary"]["candidate_labels"]
    assert labels, "candidate_labels must not be empty"

    side_a_7_label = next((e for e in labels if e["candidate_key"] == "side_a_7"), None)
    assert side_a_7_label is not None, "side_a_7 must have a label entry"
    assert side_a_7_label["candidate_label"], "candidate_label must be non-empty"
    assert side_a_7_label["label_confidence_mode"] in {"strong", "moderate", "weak"}
    assert side_a_7_label["label_rationale"]
    # Raw key must remain intact.
    assert side_a_7_label["candidate_key"] == "side_a_7"


def test_candidate_labels_propagate_to_discovery() -> None:
    """Confirm that labels are propagated into candidate_discovery_summary.json."""
    root = Path("temp_batch68_candidate_labels_discovery")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    saved = json.loads((root / "candidate_discovery_summary.json").read_text(encoding="utf-8"))

    side_a_7 = next((c for c in saved["discovered_candidates"] if c["candidate_key"] == "side_a_7"), None)
    assert side_a_7 is not None
    assert side_a_7.get("candidate_label"), "discovery entry must have candidate_label injected"
    assert side_a_7.get("label_confidence_mode"), "discovery entry must have label_confidence_mode injected"
    assert side_a_7.get("label_rationale"), "discovery entry must have label_rationale injected"


def test_candidate_labels_propagate_to_query() -> None:
    """Confirm that labels are propagated into candidate_query_summary.json."""
    root = Path("temp_batch68_candidate_labels_query")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    saved = json.loads((root / "candidate_query_summary.json").read_text(encoding="utf-8"))

    all_query = next(
        (item for item in saved["query_results"] if item["query_candidate_key"] == "side_a_7" and item["query_filters_used"]["event_type_filter"] is None),
        None,
    )
    assert all_query is not None
    assert all_query.get("candidate_label"), "query result must have candidate_label injected"
    assert all_query.get("label_confidence_mode"), "query result must have label_confidence_mode injected"
    assert all_query.get("label_rationale"), "query result must have label_rationale injected"


def test_candidate_labels_raw_keys_preserved() -> None:
    """Confirm that raw candidate keys remain intact after label generation."""
    root = Path("temp_batch68_candidate_labels_raw_keys")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg())
    labels = results["candidate_label_summary"]["candidate_labels"]

    # Every label entry must have the original candidate_key intact.
    for entry in labels:
        assert entry["candidate_key"], "candidate_key must be present and non-empty"
        # The candidate_label should NOT be the same as the raw key (it should be human-readable).
        assert entry["candidate_label"] != entry["candidate_key"], (
            "candidate_label should be a human-readable alias, not the raw key"
        )


def test_candidate_labels_fallback_when_disabled_likely_prefix() -> None:
    """Confirm label behavior when likely_prefix is disabled."""
    root = Path("temp_batch68_candidate_labels_no_likely")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    results = _run_pipeline(root, asset, _cfg(candidate_label_include_likely_prefix=False))
    labels = results["candidate_label_summary"]["candidate_labels"]
    side_a_7 = next((e for e in labels if e["candidate_key"] == "side_a_7"), None)
    assert side_a_7 is not None
    # Without likely prefix, the label should be just the display name.
    assert side_a_7["candidate_label"] == "Side A #7"
    assert side_a_7["label_rationale"]


def test_candidate_labels_disabled_returns_empty() -> None:
    """Confirm that when labels are disabled, the summary is empty with a blocker."""
    root = Path("temp_batch68_candidate_labels_disabled")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    asset = root / "source.mp4"
    _make_numbered_progression_clip(asset, "7")

    _run_pipeline(root, asset, _cfg(candidate_labels_enabled=False))
    saved = json.loads((root / "candidate_label_summary.json").read_text(encoding="utf-8"))

    assert saved["candidate_labels"] == []
    assert any(b["reason"] == "candidate_labels_disabled" for b in saved["blockers"])


def test_candidate_labels_preserve_retrieval_query_discovery() -> None:
    """Confirm that adding labels does not break retrieval, query, or discovery."""
    root = Path("temp_batch68_candidate_labels_full_preservation")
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

    # Query still works.
    query = results["candidate_query_summary"]
    assert query["query_results"]
    all_query = next(
        (item for item in query["query_results"] if item["query_candidate_key"] == "side_a_7" and item["query_filters_used"]["event_type_filter"] is None),
        None,
    )
    assert all_query is not None
    assert len(all_query["matching_clips_events"]) == 2

    # Discovery still works.
    discovery = results["candidate_discovery_summary"]
    assert discovery["discovered_candidates"]
    assert any(c["candidate_key"] == "side_a_7" for c in discovery["discovered_candidates"])

    # Labels are present.
    labels = results["candidate_label_summary"]
    assert labels["candidate_labels"]
    assert any(e["candidate_key"] == "side_a_7" for e in labels["candidate_labels"])


if __name__ == "__main__":
    test_candidate_labels_generated_deterministically()
    test_candidate_labels_propagate_to_discovery()
    test_candidate_labels_propagate_to_query()
    test_candidate_labels_raw_keys_preserved()
    test_candidate_labels_fallback_when_disabled_likely_prefix()
    test_candidate_labels_disabled_returns_empty()
    test_candidate_labels_preserve_retrieval_query_discovery()
    print("PASS: test_batch68_candidate_labels")
