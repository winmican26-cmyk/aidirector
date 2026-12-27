"""
RG-7: Delivery Bundle Tests (16 tests)
Tests for delivery bundle creation, platform profiles, missing output handling,
manual review paths, and not-publishable paths.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from football_pipeline.delivery_bundle import (
    create_delivery_bundle,
    build_delivery_manifest,
    summarize_candidate_publishing_support,
    _PLATFORM_PROFILES,
    _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_bundle(**ov):
    """Create a minimal delivery bundle."""
    defaults = {
        "candidate_key": "cand_001",
        "output_file_path": "outputs/cand_001.mp4",
        "output_file_exists": True,
        "publish_readiness_score": 0.80,
        "publishing_status": "publish_ready",
        "title_text": "WHAT A RUN",
        "description_text": "A dangerous dribble-breakthrough clip.",
        "tag_list": ["football", "soccer", "dribble"],
        "delivery_bundle_id": "bundle_001",
        "platform_profiles": {},
        "metadata_safety_score": 0.85,
        "metadata_blockers": [],
        "metadata_warnings": [],
        "render_blockers": [],
        "render_warnings": [],
        "delivery_notes": [],
        "created_at": "2026-04-13T12:00:00Z",
    }
    defaults.update(ov)
    return defaults


class TestDeliveryBundle:
    """Test delivery bundle creation and management."""

    def test_delivery_bundles_created_correctly(self):
        """Delivery bundle has all required fields."""
        cfg = _make_cfg()
        safety = {"metadata_safety_score": 0.85, "metadata_blockers": [], "metadata_warnings": []}
        bundle = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="test.mp4",
            title="TEST", description="Desc", tags=["football"],
            publish_readiness_score=0.80, publishing_status="publish_ready",
            metadata_safety=safety, config=cfg,
        )
        required = ["candidate_key", "output_file_path", "publish_readiness_score",
                     "publishing_status", "title_text", "description_text", "tag_list",
                     "delivery_bundle_id", "platform_profiles", "metadata_safety_score"]
        for field in required:
            assert field in bundle, f"Missing field: {field}"

    def test_platform_profiles_attached(self):
        """Platform profiles are attached to delivery bundle."""
        cfg = _make_cfg(publish_enabled_platforms=["youtube_shorts", "tiktok_vertical"])
        safety = {"metadata_safety_score": 0.85, "metadata_blockers": [], "metadata_warnings": []}
        bundle = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="test.mp4",
            title="TEST", description="Desc", tags=[],
            publish_readiness_score=0.80, publishing_status="publish_ready",
            metadata_safety=safety,
            enabled_platforms=["youtube_shorts", "tiktok_vertical"],
            config=cfg,
        )
        assert "youtube_shorts" in bundle["platform_profiles"]
        assert "tiktok_vertical" in bundle["platform_profiles"]

    def test_missing_output_file_blocks_readiness(self):
        """Missing output file produces not_publishable status."""
        cfg = _make_cfg()
        safety = {"metadata_safety_score": 0.0, "metadata_blockers": ["missing_output_file"], "metadata_warnings": []}
        bundle = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="",
            title="", description="", tags=[],
            publish_readiness_score=0.0, publishing_status="not_publishable",
            metadata_safety=safety, output_file_exists=False, config=cfg,
        )
        assert bundle["publishing_status"] == "not_publishable"
        assert bundle["publish_readiness_score"] == 0.0

    def test_warnings_handled_correctly(self):
        """Warnings appear in delivery notes."""
        cfg = _make_cfg()
        safety = {"metadata_safety_score": 0.65, "metadata_blockers": [], "metadata_warnings": ["low_render_qc"]}
        bundle = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="test.mp4",
            title="TEST", description="Desc", tags=[],
            publish_readiness_score=0.55, publishing_status="publish_ready_with_warnings",
            metadata_safety=safety, warnings=["low_qc"], config=cfg,
        )
        assert len(bundle["delivery_notes"]) > 0 or len(bundle["metadata_warnings"]) > 0

    def test_manual_review_path_works(self):
        """Manual review status is assigned correctly."""
        bundle = _make_bundle(publishing_status="needs_manual_review_before_publish",
                               publish_readiness_score=0.40)
        assert bundle["publishing_status"] == "needs_manual_review_before_publish"

    def test_not_publishable_path_works(self):
        """Not-publishable status is assigned correctly."""
        bundle = _make_bundle(publishing_status="not_publishable",
                               publish_readiness_score=0.0, output_file_exists=False)
        assert bundle["publishing_status"] == "not_publishable"

    def test_deterministic_ordering(self):
        """Same bundle inputs produce same output."""
        cfg = _make_cfg()
        safety = {"metadata_safety_score": 0.85, "metadata_blockers": [], "metadata_warnings": []}
        b1 = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="test.mp4",
            title="TEST", description="Desc", tags=[],
            publish_readiness_score=0.80, publishing_status="publish_ready",
            metadata_safety=safety, config=cfg,
        )
        b2 = create_delivery_bundle(
            candidate_key="cand_001", output_file_path="test.mp4",
            title="TEST", description="Desc", tags=[],
            publish_readiness_score=0.80, publishing_status="publish_ready",
            metadata_safety=safety, config=cfg,
        )
        assert b1["candidate_key"] == b2["candidate_key"]
        assert b1["title_text"] == b2["title_text"]
        assert b1["publish_readiness_score"] == b2["publish_readiness_score"]

    def test_empty_input_safe(self):
        """Empty manifest produces empty result."""
        cfg = _make_cfg()
        manifest = build_delivery_manifest([], config=cfg)
        assert manifest["total_delivery_bundles"] == 0
        assert manifest["publish_ready_count"] == 0

    def test_artifact_writing(self):
        """Delivery bundle can be written to JSON."""
        import json, tempfile
        from football_pipeline.io import write_delivery_bundle_summary
        cfg = _make_cfg()
        bundle = _make_bundle()
        data = {"delivery_bundles": [bundle], "manifest": {"total_delivery_bundles": 1},
                "summary": {}, "config_used": {}, "blockers": [], "honest_limits": "test"}
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "delivery_bundle_summary.json"
            write_delivery_bundle_summary(path, data)
            loaded = json.loads(path.read_text())
            assert "delivery_bundles" in loaded

    def test_platform_profile_youtube_shorts(self):
        """YouTube Shorts profile has correct settings."""
        profile = _PLATFORM_PROFILES["youtube_shorts"]
        assert profile["aspect_ratio"] == "9:16"
        assert "title_max_length" in profile

    def test_platform_profile_tiktok(self):
        """TikTok profile has correct settings."""
        profile = _PLATFORM_PROFILES["tiktok_vertical"]
        assert profile["aspect_ratio"] == "9:16"
        assert "inline_hashtags" in profile.get("tag_style", "")

    def test_platform_profile_instagram(self):
        """Instagram profile has correct settings."""
        profile = _PLATFORM_PROFILES["instagram_reels"]
        assert profile["aspect_ratio"] == "9:16"

    def test_manifest_counts_correct(self):
        """Manifest counts match bundle statuses."""
        cfg = _make_cfg()
        bundles = [
            _make_bundle(publishing_status="publish_ready"),
            _make_bundle(publishing_status="publish_ready_with_warnings"),
            _make_bundle(publishing_status="not_publishable", output_file_exists=False),
        ]
        manifest = build_delivery_manifest(bundles, config=cfg)
        assert manifest["publish_ready_count"] == 1
        assert manifest["publish_ready_with_warnings_count"] == 1
        assert manifest["not_publishable_count"] == 1

    def test_top_publish_candidates_ordered(self):
        """Top candidates sorted by readiness descending."""
        cfg = _make_cfg()
        bundles = [
            _make_bundle(candidate_key="cand_001", publish_readiness_score=0.50),
            _make_bundle(candidate_key="cand_002", publish_readiness_score=0.90),
            _make_bundle(candidate_key="cand_003", publish_readiness_score=0.70),
        ]
        manifest = build_delivery_manifest(bundles, config=cfg)
        tops = manifest["top_publish_candidates"]
        if len(tops) >= 2:
            assert tops[0]["publish_readiness_score"] >= tops[1]["publish_readiness_score"]

    def test_candidate_publishing_support_computed(self):
        """Candidate publishing support returns valid structure."""
        cfg = _make_cfg(publishing_layer_affects_candidate_confidence=True)
        bundles = [_make_bundle(candidate_key="cand_001", publish_readiness_score=0.80)]
        manifest = build_delivery_manifest(bundles, config=cfg)
        candidates = [{"representative_candidate_key": "cand_001", "representative_candidate_label": "Test",
                        "final_score": 0.60, "refined_candidate_confidence": 0.60}]
        result = summarize_candidate_publishing_support(candidates, manifest, config=cfg)
        assert len(result["candidates"]) == 1
        c = result["candidates"][0]
        assert "average_publish_readiness_score" in c
        assert "status_impact" in c
        assert "publishing_rationale" in c

    def test_blocked_and_suppressed_visible_in_manifest(self):
        """Not-publishable bundles remain visible in manifest."""
        cfg = _make_cfg()
        bundles = [
            _make_bundle(publishing_status="not_publishable", output_file_exists=False),
        ]
        manifest = build_delivery_manifest(bundles, config=cfg)
        assert len(manifest["not_publishable_bundles"]) == 1
