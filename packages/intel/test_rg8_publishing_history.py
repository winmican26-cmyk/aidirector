import json
import os
import tempfile
from pathlib import Path

import pytest

from football_pipeline.publishing_history import (
    append_publish_history_entries,
    get_retry_history_for_candidate,
    classify_failure_types,
)
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_publishing_history_summary


def _make_result(candidate_key="cand_001", status="uploaded_successfully", **ov):
    return {
        "candidate_key": candidate_key,
        "publishing_job_id": ov.get("job_id", f"pub_{candidate_key}"),
        "delivery_bundle_id": ov.get("bundle_id", "bundle_001"),
        "platform_target": "youtube_shorts",
        "upload_status": status,
        "upload_mode": ov.get("mode", "preview_only"),
        "upload_started_at": "2026-04-13T12:00:00Z",
        "upload_finished_at": "2026-04-13T12:00:12Z",
        "youtube_video_id": ov.get("video_id"),
        "youtube_video_url": ov.get("video_url"),
        "platform_response_summary": ov.get("response", {}),
        "publish_blockers": ov.get("blockers", []),
        "publish_warnings": ov.get("warnings", []),
        "publishing_rationale": ov.get("rationale", ""),
        "retry_count": ov.get("retry_count", 0),
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestPublishingHistory:

    # -- 1 -- history_records_created
    def test_history_records_created(self):
        results = [_make_result()]
        history = append_publish_history_entries(results, config=_make_cfg())
        assert "publishing_history_entries" in history
        assert isinstance(history["publishing_history_entries"], list)
        assert len(history["publishing_history_entries"]) == 1
        assert history["total_entries"] == 1

    # -- 2 -- success_record_has_video_id
    def test_success_record_has_video_id(self):
        results = [
            _make_result(
                video_id="yt_abc123",
                video_url="https://youtube.com/shorts/abc123",
            )
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        entry = history["publishing_history_entries"][0]
        assert entry["youtube_video_id"] == "yt_abc123"
        assert entry["youtube_video_url"] == "https://youtube.com/shorts/abc123"

    # -- 3 -- failure_record_has_blockers
    def test_failure_record_has_blockers(self):
        results = [_make_result(status="upload_failed", blockers=["api_timeout"])]
        history = append_publish_history_entries(results, config=_make_cfg())
        entry = history["publishing_history_entries"][0]
        assert entry["upload_status"] == "upload_failed"
        assert entry["publish_blockers"] == ["api_timeout"]

    # -- 4 -- blocked_record_visible
    def test_blocked_record_visible(self):
        results = [_make_result(status="upload_blocked", blockers=["eligibility_check_failed"])]
        history = append_publish_history_entries(results, config=_make_cfg())
        statuses = [e["upload_status"] for e in history["publishing_history_entries"]]
        assert "upload_blocked" in statuses

    # -- 5 -- failures_remain_visible
    def test_failures_remain_visible(self):
        results = [
            _make_result(candidate_key="c1", status="uploaded_successfully", video_id="yt_ok"),
            _make_result(candidate_key="c2", status="upload_failed", blockers=["no_credentials"]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        statuses = [e["upload_status"] for e in history["publishing_history_entries"]]
        assert "upload_failed" in statuses
        assert len(history["publishing_history_entries"]) == 2

    # -- 6 -- retries_append_new_entry
    def test_retries_append_new_entry(self):
        first = append_publish_history_entries(
            [_make_result(candidate_key="c1", status="upload_failed", retry_count=0)],
            config=_make_cfg(),
        )
        second = append_publish_history_entries(
            [_make_result(candidate_key="c1", status="uploaded_successfully", retry_count=1, video_id="yt_retry")],
            existing_history=first["publishing_history_entries"],
            config=_make_cfg(),
        )
        assert len(second["publishing_history_entries"]) == 2
        assert second["publishing_history_entries"][1]["upload_status"] == "uploaded_successfully"

    # -- 7 -- no_fake_wording
    def test_no_fake_wording(self):
        history = append_publish_history_entries([_make_result()], config=_make_cfg())
        text = history["honest_limits"]
        assert "not guaranteed" in text.lower()
        assert "does not guarantee" in text.lower()

    # -- 8 -- end_to_end_artifact_presence
    def test_end_to_end_artifact_presence(self):
        results = [_make_result(video_id="yt_disk", video_url="https://example.com/v")]
        history = append_publish_history_entries(results, config=_make_cfg())
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "history.json")
            write_publishing_history_summary(path, history)
            assert os.path.exists(path)
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            assert loaded["publishing_history_entries"][0]["youtube_video_id"] == "yt_disk"

    # -- 9 -- get_retry_history_for_candidate
    def test_get_retry_history_for_candidate(self):
        results = [
            _make_result(candidate_key="cand_A", status="upload_failed", retry_count=0),
            _make_result(candidate_key="cand_B", status="uploaded_successfully", video_id="yt_b"),
            _make_result(candidate_key="cand_A", status="uploaded_successfully", retry_count=1, video_id="yt_a2"),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        cand_a_entries = get_retry_history_for_candidate(history, "cand_A")
        assert len(cand_a_entries) == 2
        assert all(e["candidate_key"] == "cand_A" for e in cand_a_entries)

    # -- 10 -- classify_failure_types_credentials
    def test_classify_failure_types_credentials(self):
        results = [
            _make_result(status="upload_failed", blockers=["missing OAuth credential"]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        failures = classify_failure_types(history)
        assert failures.get("missing_credentials", 0) == 1

    # -- 11 -- classify_failure_types_upload
    def test_classify_failure_types_upload(self):
        results = [
            _make_result(status="upload_failed", blockers=["api rate limit exceeded"]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        failures = classify_failure_types(history)
        assert failures.get("platform_upload_failure", 0) == 1

    # -- 12 -- classify_failure_types_blocked
    def test_classify_failure_types_blocked(self):
        results = [
            _make_result(status="upload_blocked", blockers=["not eligible"]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        failures = classify_failure_types(history)
        assert failures.get("blocked_by_eligibility", 0) == 1

    # -- 13 -- classify_failure_types_skipped
    def test_classify_failure_types_skipped(self):
        results = [
            _make_result(status="upload_skipped_not_publishable", blockers=[]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        failures = classify_failure_types(history)
        assert failures.get("skipped_not_publishable", 0) == 1

    # -- 14 -- history_summary_counts_correct
    def test_history_summary_counts_correct(self):
        results = [
            _make_result(candidate_key="c1", status="uploaded_successfully", video_id="yt1"),
            _make_result(candidate_key="c2", status="upload_failed", blockers=["api_err"]),
            _make_result(candidate_key="c3", status="upload_blocked", blockers=["blocked"]),
            _make_result(candidate_key="c4", status="upload_skipped_not_publishable", blockers=[]),
            _make_result(candidate_key="c5", status="uploaded_successfully", video_id="yt5"),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        s = history["summary"]
        assert s["uploaded_count"] == 2
        assert s["failed_count"] == 1
        assert s["blocked_count"] == 1
        assert s["skipped_count"] == 1

    # -- 15 -- history_version_present
    def test_history_version_present(self):
        cfg = _make_cfg()
        cfg.publishing_history_version = "2.5"
        history = append_publish_history_entries([_make_result()], config=cfg)
        assert history["history_version"] == "2.5"

    # -- 16 -- multiple_candidates_tracked
    def test_multiple_candidates_tracked(self):
        results = [
            _make_result(candidate_key="alpha", status="uploaded_successfully", video_id="yt_a"),
            _make_result(candidate_key="beta", status="upload_failed", blockers=["timeout"]),
            _make_result(candidate_key="gamma", status="upload_blocked", blockers=["policy"]),
        ]
        history = append_publish_history_entries(results, config=_make_cfg())
        keys = {e["candidate_key"] for e in history["publishing_history_entries"]}
        assert keys == {"alpha", "beta", "gamma"}
