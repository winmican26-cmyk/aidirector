import json
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.distribution_planning import build_distribution_plan
from football_pipeline.io import write_distribution_planning_summary
from football_pipeline.metadata_variants import build_metadata_variants_summary


def _cfg(**overrides) -> PipelineConfig:
    cfg = PipelineConfig()
    for key, value in overrides.items():
        object.__setattr__(cfg, key, value)
    return cfg


def _bundle(
    *,
    candidate_key: str,
    bundle_id: str,
    readiness: float = 0.85,
    qc: float = 0.84,
    metadata: float = 0.82,
    status: str = "publish_ready",
    event_type: str = "likely_dribble_breakthrough",
    title: str = "WHAT A RUN",
) -> dict:
    return {
        "candidate_key": candidate_key,
        "delivery_bundle_id": bundle_id,
        "publish_readiness_score": readiness,
        "render_qc_score": qc,
        "render_qc_score_v2": qc,
        "metadata_safety_score": metadata,
        "publishing_status": status,
        "event_type_label": event_type,
        "title_text": title,
        "description_text": "Safe description.",
        "tag_list": ["football", "shorts"],
        "metadata_blockers": [],
        "render_blockers": [],
        "output_file_exists": True,
    }


def _manifest(*bundles: dict) -> dict:
    return {
        "job_id": "job_rg10",
        "delivery_bundles": list(bundles),
        "manual_review_bundles": [],
        "not_publishable_bundles": [],
    }


def _publishing_history(*entries: dict) -> dict:
    return {"publishing_history_entries": list(entries)}


def test_deterministic_priority_ordering() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001", readiness=0.92),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", readiness=0.72),
    )
    result = build_distribution_plan(manifest, config=_cfg())
    assert result["top_distribution_candidates"][0]["candidate_key"] == "cand_001"


def test_ready_status_produced() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    assert result["distribution_entries"][0]["distribution_status"] in {"ready_for_distribution", "ready_for_distribution_with_warnings"}


def test_ready_with_warnings_status_produced() -> None:
    result = build_distribution_plan(
        _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001", status="publish_ready_with_warnings")),
        config=_cfg(),
    )
    assert result["distribution_entries"][0]["distribution_status"] == "ready_for_distribution_with_warnings"


def test_blocked_status_for_not_publishable() -> None:
    result = build_distribution_plan(
        _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001", status="not_publishable")),
        config=_cfg(),
    )
    assert result["distribution_entries"][0]["distribution_status"] == "blocked_from_distribution"


def test_held_for_quality_when_low_readiness() -> None:
    result = build_distribution_plan(
        _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001", readiness=0.40, qc=0.40)),
        config=_cfg(),
    )
    assert result["distribution_entries"][0]["distribution_status"] == "held_for_quality"


def test_repetition_control_changes_ordering() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001", title="WHAT A RUN"),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", title="WHAT A RUN"),
        _bundle(candidate_key="cand_003", bundle_id="bundle_003", event_type="likely_shot_like_action", title="BIG CHANCE"),
    )
    with_repeat = build_distribution_plan(manifest, config=_cfg(anti_repetition_enabled=True))
    without_repeat = build_distribution_plan(manifest, config=_cfg(anti_repetition_enabled=False))
    assert with_repeat["top_distribution_candidates"][1]["candidate_key"] != without_repeat["top_distribution_candidates"][1]["candidate_key"]


def test_repetition_control_can_hold_entries() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001", title="WHAT A RUN"),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", title="WHAT A RUN"),
        _bundle(candidate_key="cand_003", bundle_id="bundle_003", title="WHAT A RUN"),
    )
    result = build_distribution_plan(manifest, config=_cfg())
    assert any(entry["distribution_status"] == "held_for_rotation" for entry in result["distribution_entries"])


def test_already_distributed_clips_get_deprioritized() -> None:
    manifest = _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001"))
    history = _publishing_history(
        {
            "candidate_key": "cand_001",
            "delivery_bundle_id": "bundle_001",
            "upload_status": "uploaded_successfully",
        }
    )
    result = build_distribution_plan(manifest, publishing_history=history, config=_cfg())
    assert result["distribution_entries"][0]["distribution_status"] == "already_distributed"


def test_platform_targeting_recommendations_work_for_strong_dribble() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    assert result["distribution_entries"][0]["recommended_platform_targets"] == ["youtube_shorts", "tiktok_vertical", "instagram_reels"]


def test_platform_targeting_recommendations_work_for_weaker_clip() -> None:
    result = build_distribution_plan(
        _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001", readiness=0.45, qc=0.45)),
        config=_cfg(),
    )
    assert result["distribution_entries"][0]["recommended_platform_targets"] == ["youtube_shorts"]


def test_empty_input_safe() -> None:
    result = build_distribution_plan({"delivery_bundles": [], "manual_review_bundles": [], "not_publishable_bundles": []}, config=_cfg())
    assert result["total_entries"] == 0
    assert result["blockers"][0]["reason"] == "no_delivery_bundles_available"


def test_rationale_honesty() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    assert "not guaranteed growth optimization" in result["honest_limits"].lower()
    assert "not trend prediction" in result["honest_limits"].lower()


def test_artifact_writing() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    path = Path("test_rg10_distribution_planning_artifact.json")
    try:
        write_distribution_planning_summary(path, result)
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert "distribution_entries" in loaded
        assert loaded["total_entries"] == 1
    finally:
        if path.exists():
            path.unlink()


def test_metadata_variants_are_selected() -> None:
    manifest = _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001"))
    variants = build_metadata_variants_summary(manifest, config=_cfg())
    result = build_distribution_plan(manifest, metadata_variants_summary=variants, config=_cfg())
    assert result["distribution_entries"][0]["selected_title_variant"]


def test_candidate_support_generated() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    assert result["candidate_distribution_support"][0]["candidate_key"] == "cand_001"


def test_top_distribution_candidates_capped() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001"),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", event_type="likely_shot_like_action", title="BIG CHANCE"),
        _bundle(candidate_key="cand_003", bundle_id="bundle_003", event_type="likely_save_like_aftermath", title="BIG SAVE"),
    )
    result = build_distribution_plan(manifest, config=_cfg(max_distribution_queued_entries=2, anti_repetition_enabled=False))
    assert len(result["top_distribution_candidates"]) == 2


def test_distribution_statuses_are_from_required_set() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg())
    assert result["distribution_entries"][0]["distribution_status"] in {
        "ready_for_distribution",
        "ready_for_distribution_with_warnings",
        "held_for_rotation",
        "held_for_quality",
        "already_distributed",
        "blocked_from_distribution",
    }


def test_blocked_clip_cannot_be_top_candidate() -> None:
    manifest = _manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001", status="not_publishable"))
    result = build_distribution_plan(manifest, config=_cfg())
    assert result["top_distribution_candidates"] == []


def test_next_available_slot_assigned_to_top_entry() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001", readiness=0.92),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", readiness=0.72, event_type="likely_shot_like_action"),
    )
    result = build_distribution_plan(manifest, config=_cfg())
    assert result["top_distribution_candidates"][0]["recommended_publish_slot"] == "next_available"


def test_delayed_slot_assigned_to_later_entries() -> None:
    manifest = _manifest(
        _bundle(candidate_key="cand_001", bundle_id="bundle_001", readiness=0.92),
        _bundle(candidate_key="cand_002", bundle_id="bundle_002", readiness=0.88, event_type="likely_shot_like_action"),
    )
    result = build_distribution_plan(manifest, config=_cfg(anti_repetition_enabled=False))
    assert result["top_distribution_candidates"][1]["recommended_publish_slot"].startswith("delayed_slot_")


def test_distribution_planning_disabled() -> None:
    result = build_distribution_plan(_manifest(_bundle(candidate_key="cand_001", bundle_id="bundle_001")), config=_cfg(distribution_planning_enabled=False))
    assert result["blockers"][0]["reason"] == "distribution_planning_disabled"
