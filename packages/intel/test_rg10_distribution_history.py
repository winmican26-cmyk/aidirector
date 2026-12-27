import json
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.distribution_history import (
    append_distribution_history_entries,
    compute_distribution_repeat_risk,
    get_distribution_history_for_candidate,
)
from football_pipeline.io import write_distribution_history_summary


def _cfg(**overrides) -> PipelineConfig:
    cfg = PipelineConfig()
    for key, value in overrides.items():
        object.__setattr__(cfg, key, value)
    return cfg


def _entry(
    *,
    idx: int = 1,
    candidate_key: str = "cand_001",
    bundle_id: str = "bundle_001",
    status: str = "ready_for_distribution",
    targets: list[str] | None = None,
) -> dict:
    return {
        "distribution_entry_id": f"dist_{idx:03d}",
        "candidate_key": candidate_key,
        "delivery_bundle_id": bundle_id,
        "selected_title_variant": "WHAT A RUN",
        "distribution_status": status,
        "recommended_platform_targets": targets or ["youtube_shorts", "instagram_reels"],
        "recommended_publish_slot": "next_available",
        "scheduled_time": None,
        "distribution_warnings": [],
        "distribution_blockers": [],
        "distribution_rationale": "Safe distribution entry.",
    }


def _publishing_history() -> dict:
    return {
        "publishing_history_entries": [
            {
                "candidate_key": "cand_001",
                "delivery_bundle_id": "bundle_001",
                "platform_target": "youtube_shorts",
                "upload_status": "uploaded_successfully",
                "upload_finished_at": "2026-04-15T00:00:00Z",
            }
        ]
    }


def test_history_entries_created() -> None:
    summary = append_distribution_history_entries([_entry()], config=_cfg())
    assert summary["summary_stats"]["total_entries"] == 2


def test_history_tracks_executed_time_from_publish_history() -> None:
    summary = append_distribution_history_entries([_entry()], publishing_history=_publishing_history(), config=_cfg())
    assert any(item["executed_time"] == "2026-04-15T00:00:00Z" for item in summary["distribution_history_entries"])


def test_get_distribution_history_for_candidate() -> None:
    summary = append_distribution_history_entries([_entry(), _entry(idx=2, candidate_key="cand_002", bundle_id="bundle_002")], config=_cfg())
    entries = get_distribution_history_for_candidate(summary, "cand_001")
    assert all(item["candidate_key"] == "cand_001" for item in entries)


def test_repeat_risk_zero_for_empty_history() -> None:
    assert compute_distribution_repeat_risk({"distribution_history_entries": []}) == 0.0


def test_repeat_risk_rises_with_history_growth() -> None:
    summary = append_distribution_history_entries([_entry(idx=1), _entry(idx=2), _entry(idx=3)], config=_cfg())
    assert compute_distribution_repeat_risk(summary) > 0.0


def test_repeat_risk_can_be_candidate_specific() -> None:
    summary = append_distribution_history_entries(
        [_entry(idx=1, candidate_key="cand_001"), _entry(idx=2, candidate_key="cand_002", bundle_id="bundle_002")],
        config=_cfg(),
    )
    assert compute_distribution_repeat_risk(summary, candidate_key="cand_001") > 0.0


def test_held_entries_remain_visible() -> None:
    summary = append_distribution_history_entries([_entry(status="held_for_rotation")], config=_cfg())
    assert summary["summary_stats"]["held_entry_count"] >= 1


def test_blocked_entries_preserved() -> None:
    summary = append_distribution_history_entries([_entry(status="blocked_from_distribution")], config=_cfg())
    assert summary["summary_stats"]["blocked_entry_count"] >= 1


def test_already_distributed_entries_preserved() -> None:
    summary = append_distribution_history_entries([_entry(status="already_distributed")], config=_cfg())
    assert summary["summary_stats"]["already_distributed_count"] >= 1


def test_distribution_history_disabled() -> None:
    summary = append_distribution_history_entries([_entry()], config=_cfg(distribution_history_enabled=False))
    assert summary["blockers"][0]["reason"] == "distribution_history_disabled"


def test_history_entries_include_result_summary() -> None:
    summary = append_distribution_history_entries([_entry()], config=_cfg())
    assert "result_summary" in summary["distribution_history_entries"][0]


def test_artifact_writing() -> None:
    summary = append_distribution_history_entries([_entry()], config=_cfg())
    path = Path("test_rg10_distribution_history_artifact.json")
    try:
        write_distribution_history_summary(path, summary)
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert "distribution_history_entries" in loaded
        assert loaded["summary_stats"]["total_entries"] == 2
    finally:
        if path.exists():
            path.unlink()
