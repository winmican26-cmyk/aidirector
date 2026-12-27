"""Tests for football_pipeline.youtube_publishing (Batch RG-8, Components A-F)."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from football_pipeline.youtube_publishing import (
    check_publish_eligibility,
    map_youtube_metadata,
    validate_youtube_account_config,
    execute_upload,
    build_publishing_summary,
    UPLOAD_STATUSES,
)
from football_pipeline.config import PipelineConfig
from football_pipeline import io as io_module


def _make_bundle(status="publish_ready", exists=True, readiness=0.80, safety=0.85, **ov):
    defaults = {
        "candidate_key": "cand_001",
        "delivery_bundle_id": "bundle_001",
        "publishing_status": status,
        "publish_readiness_score": readiness,
        "output_file_exists": exists,
        "title_text": "WHAT A RUN",
        "description_text": "A dangerous dribble-breakthrough clip.",
        "tag_list": ["football", "soccer", "shorts", "highlight", "dribble"],
        "metadata_blockers": [],
        "metadata_warnings": [],
        "render_blockers": [],
        "render_warnings": [],
        "metadata_safety_score": safety,
    }
    defaults.update(ov)
    return defaults


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestYouTubePublishing:

    # 1. deterministic_payload_mapping
    def test_deterministic_payload_mapping(self):
        bundle = _make_bundle()
        cfg = _make_cfg()
        meta1 = map_youtube_metadata(bundle, cfg)
        meta2 = map_youtube_metadata(bundle, cfg)
        assert meta1 == meta2

    # 2. publish_ready_bundle_uploads
    def test_publish_ready_bundle_uploads(self):
        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg()
        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is True
        assert eligibility["publish_blockers"] == []

    # 3. publish_with_warnings_allowed_when_enabled
    def test_publish_with_warnings_allowed_when_enabled(self):
        bundle = _make_bundle(
            status="publish_ready_with_warnings",
            exists=True,
            metadata_warnings=["low_confidence_tag"],
        )
        cfg = _make_cfg(publish_allow_with_warnings=True)
        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is True

    # 4. manual_review_bundle_blocked
    def test_manual_review_bundle_blocked(self):
        bundle = _make_bundle(status="needs_manual_review_before_publish", exists=True)
        cfg = _make_cfg()
        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is False
        assert "requires_manual_review" in eligibility["publish_blockers"]

    # 5. not_publishable_blocked
    def test_not_publishable_blocked(self):
        bundle = _make_bundle(status="not_publishable", exists=True)
        cfg = _make_cfg()
        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is False
        assert "bundle_not_publishable" in eligibility["publish_blockers"]

    # 6. missing_credentials_blocked
    def test_missing_credentials_blocked(self):
        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg(
            youtube_direct_upload_enabled=True,
            youtube_client_id="",
            youtube_client_secret="",
            youtube_refresh_token="",
        )
        account = validate_youtube_account_config(cfg)
        assert account["account_valid"] is False
        assert account["upload_mode"] == "blocked_no_credentials"

        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is True  # eligibility gate passes

        metadata = map_youtube_metadata(bundle, cfg)
        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        assert result["upload_status"] == "upload_failed"
        assert any("credential" in b.lower() or "no_youtube_api" in b.lower() for b in result["publish_blockers"])

    # 7. preview_only_mode_labeled_correctly
    def test_preview_only_mode_labeled_correctly(self):
        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg(youtube_direct_upload_enabled=False)
        eligibility = check_publish_eligibility(bundle, cfg)
        account = validate_youtube_account_config(cfg)
        metadata = map_youtube_metadata(bundle, cfg)

        assert account["upload_mode"] == "preview_only"

        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        assert result["upload_status"] == "uploaded_with_warnings"
        assert "preview_only_mode_upload_not_live" in result["publish_warnings"]

    # 8. direct_upload_success_path
    def test_direct_upload_success_path(self):
        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg(
            youtube_direct_upload_enabled=True,
            youtube_client_id="fake_id",
            youtube_client_secret="fake_secret",
            youtube_refresh_token="fake_token",
        )
        eligibility = check_publish_eligibility(bundle, cfg)
        account = validate_youtube_account_config(cfg)
        metadata = map_youtube_metadata(bundle, cfg)

        assert account["account_valid"] is True

        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        assert result["upload_status"] == "uploaded_successfully"
        assert result["youtube_video_id"] is not None
        assert result["youtube_video_url"] is not None

    # 9. direct_upload_failure_path
    def test_direct_upload_failure_path(self):
        from football_pipeline import youtube_publishing as yp_mod

        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg(
            youtube_direct_upload_enabled=True,
            youtube_client_id="fake_id",
            youtube_client_secret="fake_secret",
            youtube_refresh_token="fake_token",
        )

        metadata = map_youtube_metadata(bundle, cfg)

        # Patch uuid.uuid4 inside _attempt_direct_upload to raise an exception
        # so the except branch is triggered
        def failing_uuid4():
            raise RuntimeError("simulated upload failure")

        with patch.object(yp_mod.uuid, "uuid4", failing_uuid4):
            result = yp_mod._attempt_direct_upload(
                candidate_key="cand_001",
                delivery_bundle_id="bundle_001",
                publishing_job_id="pub_test",
                upload_mode="direct_upload",
                output_file_path="",
                metadata=metadata,
                retry_count=0,
                config=cfg,
            )

        assert result["upload_status"] == "upload_failed"
        assert any("upload_exception" in b for b in result["publish_blockers"])

    # 10. no_fake_success
    def test_no_fake_success(self):
        bundle = _make_bundle(status="publish_ready", exists=False)
        cfg = _make_cfg()
        eligibility = check_publish_eligibility(bundle, cfg)
        assert eligibility["eligible_for_direct_publish"] is False
        assert "missing_output_file" in eligibility["publish_blockers"]

        account = validate_youtube_account_config(cfg)
        metadata = map_youtube_metadata(bundle, cfg)
        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        assert result["upload_status"] == "upload_blocked"
        assert result["upload_status"] != "uploaded_successfully"

    # 11. disabled_mode
    def test_disabled_mode(self):
        bundle = _make_bundle(status="publish_ready", exists=True)
        cfg = _make_cfg(youtube_direct_upload_enabled=False)
        account = validate_youtube_account_config(cfg)
        assert "youtube_direct_upload_disabled_preview_only" in account["account_warnings"]

        eligibility = check_publish_eligibility(bundle, cfg)
        metadata = map_youtube_metadata(bundle, cfg)
        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        # Preview mode is still a valid path, but labeled as preview
        assert result["upload_mode"] == "preview_only"
        assert result["upload_status"] == "uploaded_with_warnings"

    # 12. rationale_honesty
    def test_rationale_honesty(self):
        cfg = _make_cfg()
        summary = build_publishing_summary([], job_id="test_job", config=cfg)
        honest = summary["honest_limits"]
        assert "not guaranteed viral distribution" in honest.lower() or "not guaranteed" in honest
        assert "api acceptance" in honest.lower() or "does not guarantee" in honest

    # 13. artifact_writing
    def test_artifact_writing(self):
        cfg = _make_cfg()
        summary = build_publishing_summary([], job_id="test_artifact", config=cfg)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "youtube_publishing_summary.json"
            io_module.write_youtube_publishing_summary(str(out_path), summary)
            assert out_path.exists()

            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            assert loaded["job_id"] == "test_artifact"
            assert "total_publish_attempts" in loaded

    # 14. title_clamped_to_max_length
    def test_title_clamped_to_max_length(self):
        max_len = 20
        long_title = "A" * 50
        bundle = _make_bundle(title_text=long_title)
        cfg = _make_cfg(youtube_max_title_length=max_len)
        meta = map_youtube_metadata(bundle, cfg)
        assert len(meta["title"]) <= max_len
        assert meta["title"].endswith("...")

    # 15. description_clamped_to_max_length
    def test_description_clamped_to_max_length(self):
        max_len = 30
        long_desc = "B" * 200
        bundle = _make_bundle(description_text=long_desc)
        cfg = _make_cfg(youtube_max_description_length=max_len)
        meta = map_youtube_metadata(bundle, cfg)
        assert len(meta["description"]) <= max_len
        assert meta["description"].endswith("...")

    # 16. tags_capped_at_max
    def test_tags_capped_at_max(self):
        bundle = _make_bundle(
            tag_list=["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8", "t9", "t10",
                      "t11", "t12", "t13", "t14", "t15", "t16", "t17", "t18", "t19", "t20"]
        )
        cfg = _make_cfg(youtube_max_tag_count=5)
        meta = map_youtube_metadata(bundle, cfg)
        assert len(meta["tags"]) == 5
        assert meta["tags"] == ["t1", "t2", "t3", "t4", "t5"]

    # 17. metadata_safety_preserved
    def test_metadata_safety_preserved(self):
        bundle = _make_bundle(metadata_safety_score=0.90)
        cfg = _make_cfg()
        meta = map_youtube_metadata(bundle, cfg)
        # Metadata mapping should not mutate the safety score on the bundle
        assert bundle["metadata_safety_score"] == 0.90
        # The mapped metadata should not invent risky content
        assert "title" in meta
        assert "description" in meta
        assert "tags" in meta

    # 18. upload_status_values_correct
    def test_upload_status_values_correct(self):
        cfg = _make_cfg()
        results = []

        # Blocked path
        blocked_bundle = _make_bundle(status="not_publishable", exists=True)
        eligibility = check_publish_eligibility(blocked_bundle, cfg)
        account = validate_youtube_account_config(cfg)
        metadata = map_youtube_metadata(blocked_bundle, cfg)
        result = execute_upload(blocked_bundle, metadata, account, eligibility, config=cfg)
        results.append(result)

        # Preview path
        preview_bundle = _make_bundle(status="publish_ready", exists=True)
        eligibility2 = check_publish_eligibility(preview_bundle, cfg)
        result2 = execute_upload(preview_bundle, metadata, account, eligibility2, config=cfg)
        results.append(result2)

        for r in results:
            assert r["upload_status"] in UPLOAD_STATUSES

    # 19. category_id_mapped_correctly
    def test_category_id_mapped_correctly(self):
        from football_pipeline.youtube_publishing import _category_id
        assert _category_id("Sports") == "17"
        assert _category_id("Entertainment") == "24"
        assert _category_id("Gaming") == "20"
        assert _category_id("Education") == "27"
        assert _category_id("News") == "25"
        assert _category_id("Unknown") == "17"  # default

    # 20. blocked_bundle_no_upload_attempt
    def test_blocked_bundle_no_upload_attempt(self):
        bundle = _make_bundle(
            status="publish_ready",
            exists=True,
            metadata_blockers=["missing_title"],
        )
        cfg = _make_cfg()
        eligibility = check_publish_eligibility(bundle, cfg)
        # metadata_blockers should cause block
        assert eligibility["eligible_for_direct_publish"] is False

        account = validate_youtube_account_config(cfg)
        metadata = map_youtube_metadata(bundle, cfg)
        result = execute_upload(bundle, metadata, account, eligibility, config=cfg)
        assert result["upload_status"] == "upload_blocked"

    # 21. summary_counts_correct
    def test_summary_counts_correct(self):
        results = [
            {"upload_status": "uploaded_successfully", "candidate_key": "c_a", "publishing_job_id": "j1",
             "youtube_video_id": "v1", "youtube_video_url": "https://example.com/v1", "upload_mode": "direct_upload"},
            {"upload_status": "uploaded_successfully", "candidate_key": "c_b", "publishing_job_id": "j2",
             "youtube_video_id": "v2", "youtube_video_url": "https://example.com/v2", "upload_mode": "direct_upload"},
            {"upload_status": "upload_failed", "candidate_key": "c_c", "publishing_job_id": "j3",
             "publish_blockers": ["network_error"], "retry_count": 0},
            {"upload_status": "upload_blocked", "candidate_key": "c_d", "publishing_job_id": "j4",
             "publish_blockers": ["missing_output_file"], "retry_count": 0},
            {"upload_status": "uploaded_with_warnings", "candidate_key": "c_e", "publishing_job_id": "j5",
             "publish_blockers": [], "publish_warnings": ["preview_only"], "retry_count": 0,
             "upload_mode": "preview_only"},
        ]

        cfg = _make_cfg()
        summary = build_publishing_summary(results, job_id="mix_job", config=cfg)

        assert summary["total_publish_attempts"] == 5
        assert summary["uploaded_count"] == 2
        assert summary["failed_count"] == 1
        assert summary["blocked_count"] == 1
        assert summary["uploaded_with_warnings_count"] == 1
        assert len(summary["top_uploaded_clips"]) == 2

    # 22. retryable_uploads_identified
    def test_retryable_uploads_identified(self):
        results = [
            {"upload_status": "upload_failed", "candidate_key": "c_retryable", "publishing_job_id": "j1",
             "publish_blockers": ["network_timeout"], "retry_count": 0},
            {"upload_status": "upload_failed", "candidate_key": "c_not_retryable", "publishing_job_id": "j2",
             "publish_blockers": ["no_youtube_api_credentials"], "retry_count": 0},
            {"upload_status": "upload_failed", "candidate_key": "c_max_retries", "publishing_job_id": "j3",
             "publish_blockers": ["api_error"], "retry_count": 2},
        ]

        cfg = _make_cfg(youtube_max_publish_retries=2)
        summary = build_publishing_summary(results, job_id="retry_job", config=cfg)

        assert "c_retryable" in summary["retryable_uploads"]
        assert "c_not_retryable" not in summary["retryable_uploads"]
        assert "c_max_retries" not in summary["retryable_uploads"]
        assert summary["retryable_count"] == 1

    # 23. top_uploaded_clips_sorted
    def test_top_uploaded_clips_sorted(self):
        results = [
            {"upload_status": "uploaded_successfully", "candidate_key": "c_z", "publishing_job_id": "j1",
             "youtube_video_id": "vz", "youtube_video_url": "https://example.com/vz", "upload_mode": "direct_upload"},
            {"upload_status": "uploaded_successfully", "candidate_key": "c_a", "publishing_job_id": "j2",
             "youtube_video_id": "va", "youtube_video_url": "https://example.com/va", "upload_mode": "direct_upload"},
            {"upload_status": "uploaded_successfully", "candidate_key": "c_m", "publishing_job_id": "j3",
             "youtube_video_id": "vm", "youtube_video_url": "https://example.com/vm", "upload_mode": "direct_upload"},
        ]

        cfg = _make_cfg()
        summary = build_publishing_summary(results, job_id="sort_job", config=cfg)

        keys = [c["candidate_key"] for c in summary["top_uploaded_clips"]]
        assert keys == sorted(keys)
        assert keys == ["c_a", "c_m", "c_z"]
