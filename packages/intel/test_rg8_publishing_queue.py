"""Tests for publishing_queue module (Batch RG-8)."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from football_pipeline.publishing_queue import (
    build_publishing_queue,
    classify_retry_eligibility,
    summarize_candidate_publishing_execution,
)
from football_pipeline.config import PipelineConfig
from football_pipeline import io as io_module


# ─── Helpers ──────────────────────────────────────────────────────────

def _make_bundle(status="publish_ready", readiness=0.80, exists=True, safety=0.85, **ov):
    return {
        "candidate_key": ov.get("candidate_key", "cand_001"),
        "delivery_bundle_id": ov.get("delivery_bundle_id", "bundle_001"),
        "publishing_status": status,
        "publish_readiness_score": readiness,
        "output_file_exists": exists,
        "title_text": "TEST",
        "description_text": "Test description.",
        "tag_list": ["football", "soccer"],
        "metadata_blockers": ov.get("blockers", []),
        "metadata_warnings": ov.get("warnings", []),
        "render_blockers": [],
        "render_warnings": [],
        "metadata_safety_score": safety,
    }


def _make_manifest(bundles):
    return {
        "delivery_bundles": [b for b in bundles if b["publishing_status"] == "publish_ready"],
        "manual_review_bundles": [b for b in bundles if b["publishing_status"] == "needs_manual_review_before_publish"],
        "not_publishable_bundles": [b for b in bundles if b["publishing_status"] == "not_publishable"],
        "job_id": "test_job",
    }


def _make_result(candidate_key="cand_001", status="uploaded_successfully", **ov):
    return {
        "candidate_key": candidate_key,
        "publishing_job_id": f"pub_{candidate_key}",
        "delivery_bundle_id": "bundle_001",
        "upload_status": status,
        "upload_mode": "preview_only",
        "publish_blockers": ov.get("blockers", []),
        "publish_warnings": ov.get("warnings", []),
        "retry_count": ov.get("retry_count", 0),
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


# ─── Mocking youtube_publishing helpers ───────────────────────────────

def _patch_eligibility(eligible=True, blockers=None, warnings=None):
    """Return a context manager that patches check_publish_eligibility."""
    if blockers is None:
        blockers = []
    if warnings is None:
        warnings = []
    return patch(
        "football_pipeline.publishing_queue.check_publish_eligibility",
        return_value={"eligible_for_direct_publish": eligible, "publish_blockers": blockers, "publish_warnings": warnings},
    )


def _patch_account_validation(valid=True, blockers=None, warnings=None, upload_mode="preview_only"):
    """Return a context manager that patches validate_youtube_account_config."""
    if blockers is None:
        blockers = []
    if warnings is None:
        warnings = []
    return patch(
        "football_pipeline.publishing_queue.validate_youtube_account_config",
        return_value={"account_valid": valid, "account_blockers": blockers, "account_warnings": warnings, "upload_mode": upload_mode},
    )


# ─── Tests ────────────────────────────────────────────────────────────

class TestPublishingQueue:

    # 1. queue_generated_correctly
    def test_queue_generated_correctly(self):
        bundles = [_make_bundle(candidate_key="cand_001", readiness=0.85)]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=True), _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        assert "queue_entries" in result
        assert "blocked_entries" in result
        assert "skipped_entries" in result
        assert len(result["queue_entries"]) == 1
        assert result["queue_entries"][0]["candidate_key"] == "cand_001"

    # 2. ordering_by_readiness_works
    def test_ordering_by_readiness_works(self):
        bundles = [
            _make_bundle(candidate_key="cand_low", readiness=0.50),
            _make_bundle(candidate_key="cand_high", readiness=0.95),
            _make_bundle(candidate_key="cand_mid", readiness=0.75),
        ]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=True), _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        keys = [e["candidate_key"] for e in result["queue_entries"]]
        assert keys == ["cand_high", "cand_mid", "cand_low"]

    # 3. blocked_entries_visible
    def test_blocked_entries_visible(self):
        bundles = [_make_bundle(candidate_key="cand_blocked", readiness=0.80)]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=False, blockers=["missing_metadata"]), _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        assert len(result["blocked_entries"]) == 1
        assert result["blocked_entries"][0]["candidate_key"] == "cand_blocked"
        assert len(result["queue_entries"]) == 0

    # 4. skipped_entries_visible
    def test_skipped_entries_visible(self):
        bundles = [_make_bundle(status="not_publishable", candidate_key="cand_skip", readiness=0.20)]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=False, blockers=[]), _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        assert len(result["skipped_entries"]) == 1
        assert result["skipped_entries"][0]["candidate_key"] == "cand_skip"
        assert len(result["queue_entries"]) == 0
        assert len(result["blocked_entries"]) == 0

    # 5. retry_eligibility_works
    def test_retry_eligibility_works(self):
        result = _make_result(status="upload_failed", retry_count=0, blockers=[])
        classification = classify_retry_eligibility(result, max_retries=2)
        assert classification["retry_eligible"] is True
        assert classification["next_recommended_step"] == "retry_upload"

    # 6. retry_cap_enforced
    def test_retry_cap_enforced(self):
        result = _make_result(status="upload_failed", retry_count=2, blockers=[])
        classification = classify_retry_eligibility(result, max_retries=2)
        assert classification["retry_eligible"] is False
        assert "Max retries" in classification["reason"]

    # 7. blocked_cannot_retry
    def test_blocked_cannot_retry(self):
        result = _make_result(status="upload_blocked", retry_count=0, blockers=["missing_title"])
        classification = classify_retry_eligibility(result, max_retries=2)
        assert classification["retry_eligible"] is False
        assert "not retryable" in classification["reason"]

    # 8. skipped_cannot_retry
    def test_skipped_cannot_retry(self):
        result = _make_result(status="upload_skipped_not_publishable", retry_count=0, blockers=[])
        classification = classify_retry_eligibility(result, max_retries=2)
        assert classification["retry_eligible"] is False
        assert "not retryable" in classification["reason"]

    # 9. deterministic_ordering
    def test_deterministic_ordering(self):
        bundles = [
            _make_bundle(candidate_key="cand_a", readiness=0.80),
            _make_bundle(candidate_key="cand_b", readiness=0.80),
            _make_bundle(candidate_key="cand_c", readiness=0.90),
        ]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=True), _patch_account_validation():
            result1 = build_publishing_queue(manifest, config=cfg)
            result2 = build_publishing_queue(manifest, config=cfg)
        keys1 = [e["candidate_key"] for e in result1["queue_entries"]]
        keys2 = [e["candidate_key"] for e in result2["queue_entries"]]
        assert keys1 == keys2

    # 10. empty_input_safe
    def test_empty_input_safe(self):
        manifest = {"delivery_bundles": [], "manual_review_bundles": [], "not_publishable_bundles": [], "job_id": "test"}
        cfg = _make_cfg()
        with _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        assert len(result["queue_entries"]) == 0
        assert len(result["blocked_entries"]) == 0
        assert len(result["skipped_entries"]) == 0
        assert result["summary_stats"]["total_entries"] == 0

    # 11. artifact_writing
    def test_artifact_writing(self):
        queue_result = {
            "queue_version": "1.0",
            "queue_entries": [],
            "blocked_entries": [],
            "skipped_entries": [],
            "summary_stats": {"total_entries": 0, "eligible_entries": 0, "blocked_entries": 0, "skipped_entries": 0},
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "publishing_queue_summary.json"
            io_module.write_publishing_queue_summary(path, queue_result)
            assert path.exists()
            data = json.loads(path.read_text(encoding="utf-8"))
            assert data["queue_version"] == "1.0"

    # 12. credential_blocker_not_retryable
    def test_credential_blocker_not_retryable(self):
        result = _make_result(status="upload_failed", retry_count=0, blockers=["oauth token expired"])
        classification = classify_retry_eligibility(result, max_retries=2)
        assert classification["retry_eligible"] is False
        assert "credential" in classification["reason"].lower() or "oauth" in classification["reason"].lower()

    # 13. queue_summary_stats_correct
    def test_queue_summary_stats_correct(self):
        bundles = [
            _make_bundle(candidate_key="cand_eligible", readiness=0.90),
            _make_bundle(candidate_key="cand_blocked", readiness=0.80),
            _make_bundle(status="not_publishable", candidate_key="cand_skip", readiness=0.10),
        ]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()

        def side_effect(bundle, config):
            if bundle["candidate_key"] == "cand_blocked":
                return {"eligible_for_direct_publish": False, "publish_blockers": ["bad_title"], "publish_warnings": []}
            if bundle["candidate_key"] == "cand_skip":
                return {"eligible_for_direct_publish": False, "publish_blockers": [], "publish_warnings": []}
            return {"eligible_for_direct_publish": True, "publish_blockers": [], "publish_warnings": []}

        with patch("football_pipeline.publishing_queue.check_publish_eligibility", side_effect=side_effect), \
             _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        stats = result["summary_stats"]
        assert stats["total_entries"] == 3
        assert stats["eligible_entries"] == 1
        assert stats["blocked_entries"] == 1
        assert stats["skipped_entries"] == 1

    # 14. candidate_publishing_execution_computed
    def test_candidate_publishing_execution_computed(self):
        candidates = [{"representative_candidate_key": "cand_001", "representative_candidate_label": "Test Candidate"}]
        publish_results = [_make_result(candidate_key="cand_001", status="uploaded_successfully")]
        cfg = _make_cfg()
        result = summarize_candidate_publishing_execution(candidates, publish_results, config=cfg)
        assert "candidates" in result
        assert "summary" in result
        assert "config_used" in result
        assert result["summary"]["total_candidates"] == 1

    # 15. candidate_boost_on_successful_publish
    def test_candidate_boost_on_successful_publish(self):
        candidates = [
            {
                "representative_candidate_key": "cand_001",
                "representative_candidate_label": "Boosted Candidate",
                "refined_candidate_confidence": 0.70,
            }
        ]
        publish_results = [_make_result(candidate_key="cand_001", status="uploaded_successfully")]
        manifest = {
            "delivery_bundles": [
                _make_bundle(candidate_key="cand_001", readiness=0.85, safety=0.90)
            ],
            "manual_review_bundles": [],
            "not_publishable_bundles": [],
        }
        cfg = _make_cfg()
        result = summarize_candidate_publishing_execution(candidates, publish_results, delivery_manifest=manifest, config=cfg)
        candidate_result = result["candidates"][0]
        assert candidate_result["status_impact"] == "boosted"
        assert candidate_result["publishing_execution_confidence_adjustment"] > 0

    # 16. candidate_penalty_on_failures
    def test_candidate_penalty_on_failures(self):
        candidates = [
            {
                "representative_candidate_key": "cand_001",
                "representative_candidate_label": "Penalized Candidate",
                "refined_candidate_confidence": 0.70,
            }
        ]
        publish_results = [
            _make_result(candidate_key="cand_001", status="upload_failed"),
            _make_result(candidate_key="cand_001", status="upload_blocked", blockers=["missing_metadata"]),
        ]
        cfg = _make_cfg()
        result = summarize_candidate_publishing_execution(candidates, publish_results, config=cfg)
        candidate_result = result["candidates"][0]
        assert candidate_result["status_impact"] in ("ranked_lower", "suppressed")
        assert candidate_result["publishing_execution_confidence_adjustment"] < 0

    # 17. account_validation_in_queue
    def test_account_validation_in_queue(self):
        bundles = [_make_bundle(candidate_key="cand_001", readiness=0.80)]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg()
        with _patch_eligibility(eligible=True), \
             _patch_account_validation(valid=True, upload_mode="live"):
            result = build_publishing_queue(manifest, config=cfg)
        assert result["account_valid"] is True
        assert result["upload_mode"] == "live"

    # 18. publish_priority_capped
    def test_publish_priority_capped(self):
        bundles = [_make_bundle(candidate_key="cand_001", readiness=0.98)]
        manifest = _make_manifest(bundles)
        cfg = _make_cfg(publish_priority_cap=0.90)
        with _patch_eligibility(eligible=True), _patch_account_validation():
            result = build_publishing_queue(manifest, config=cfg)
        priority = result["queue_entries"][0]["priority_score"]
        assert priority <= 0.90
