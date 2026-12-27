from __future__ import annotations

import pytest

from football_pipeline.stage_contracts import (
    BaseStageResult,
    CandidateStageResult,
    DistributionStageResult,
    PublishingStageResult,
    RenderStageResult,
    ReviewStageResult,
    UploadStageResult,
    build_stage_contract_summary,
)


def test_base_stage_result_serializes():
    result = BaseStageResult(stage_name="candidate", status="completed", truth_source="real")
    payload = result.to_dict()
    assert payload["stage_name"] == "candidate"
    assert payload["status"] == "completed"
    assert payload["truth_source"] == "real"


def test_base_stage_result_requires_stage_name():
    result = BaseStageResult(stage_name="", status="completed")
    with pytest.raises(ValueError):
        result.to_dict()


def test_base_stage_result_rejects_invalid_status():
    result = BaseStageResult(stage_name="render", status="done")
    with pytest.raises(ValueError):
        result.to_dict()


def test_base_stage_result_rejects_invalid_truth_source():
    result = BaseStageResult(stage_name="render", status="completed", truth_source="demo")
    with pytest.raises(ValueError):
        result.to_dict()


def test_upload_stage_requires_non_negative_duration():
    result = UploadStageResult(stage_name="upload", status="failed", upload_duration_ms=-1)
    with pytest.raises(ValueError):
        result.to_dict()


def test_upload_stage_result_serializes_extended_fields():
    result = UploadStageResult(
        stage_name="upload",
        status="completed",
        truth_source="real",
        upload_status="completed",
        job_id="job_1234",
        saved_file_path="workspace/uploads/job_1234.mp4",
        upload_duration_ms=12,
    )
    payload = result.to_dict()
    assert payload["job_id"] == "job_1234"
    assert payload["saved_file_path"].endswith(".mp4")


def test_candidate_stage_keeps_packaged_events():
    result = CandidateStageResult(
        stage_name="candidate",
        status="completed",
        packaged_events=[{"candidate_key": "a"}],
    )
    assert result.to_dict()["packaged_events"][0]["candidate_key"] == "a"


def test_review_stage_keeps_review_entries():
    result = ReviewStageResult(stage_name="review", status="completed", review_entries=[{"id": "r1"}])
    assert result.to_dict()["review_entries"][0]["id"] == "r1"


def test_render_stage_keeps_output_files():
    result = RenderStageResult(
        stage_name="render",
        status="completed",
        output_files=["clip.mp4"],
        rendered_clip_count=1,
    )
    payload = result.to_dict()
    assert payload["output_files"] == ["clip.mp4"]
    assert payload["rendered_clip_count"] == 1


def test_publishing_stage_keeps_publish_ready_count():
    result = PublishingStageResult(stage_name="publishing", status="completed", publish_ready_count=3)
    assert result.to_dict()["publish_ready_count"] == 3


def test_distribution_stage_keeps_distribution_entries():
    result = DistributionStageResult(
        stage_name="distribution",
        status="completed",
        distribution_entries=[{"distribution_entry_id": "d1"}],
    )
    assert result.to_dict()["distribution_entries"][0]["distribution_entry_id"] == "d1"


def test_stage_contract_summary_tracks_order_and_truth():
    summary = build_stage_contract_summary(
        [
            BaseStageResult(stage_name="upload", status="completed", truth_source="real"),
            BaseStageResult(stage_name="render", status="blocked", truth_source="fallback"),
        ]
    )
    assert summary["stage_order"] == ["upload", "render"]
    assert summary["blocked_stages"] == ["render"]
    assert summary["stage_truth_sources"]["render"] == "fallback"
