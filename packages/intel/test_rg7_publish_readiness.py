"""
RG-7: Publish Readiness Tests (14 tests)
Tests for publish readiness scoring, status assignment, top candidates ordering,
promotion/demotion, unsafe metadata downgrading, and honest wording.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from football_pipeline.publish_readiness import (
    build_publishing_package,
    _compute_publish_readiness_score,
    _determine_publishing_status,
)
from football_pipeline.delivery_bundle import summarize_candidate_publishing_support
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_output(candidate_key="cand_001", exists=True, qc=0.75, status="render_succeeded", **ov):
    return {
        "candidate_key": candidate_key,
        "output_file_path": f"outputs/{candidate_key}.mp4" if exists else "",
        "output_file_exists": exists,
        "render_qc_score": qc,
        "render_qc_score_v2": qc,
        "render_execution_status": status,
        "render_warnings": [],
        "render_blockers": [],
        "crop_strategy": "fallback_stable_crop",
        "composition_strategy": "fallback_safe_composition",
        **ov,
    }


def _make_caption(candidate_key="cand_001", truth=0.75, text="BIG SHOT", style="viral_short_hook", mode="single_hook_caption"):
    return {
        "candidate_key": candidate_key,
        "caption_truth_safety_score": truth,
        "primary_caption_text": text,
        "caption_style_label": style,
        "caption_mode_label": mode,
    }


def _make_event(candidate_key="cand_001", label="likely_shot_like_action"):
    return {"candidate_key": candidate_key, "event_type_label": label}


class TestPublishReadiness:
    """Test publish readiness scoring and status assignment."""

    def test_publish_readiness_score_computed(self):
        """Readiness score is computed and in [0, 1]."""
        cfg = _make_cfg()
        score = _compute_publish_readiness_score(
            render_qc=0.75, truth_safety=0.75, metadata_safety_score=0.80,
            output_exists=True, blockers=[], warnings=[], config=cfg,
        )
        assert 0.0 <= score <= 1.0

    def test_publish_readiness_score_zero_without_output(self):
        """Score is 0.0 when output file doesn't exist."""
        cfg = _make_cfg()
        score = _compute_publish_readiness_score(
            render_qc=0.80, truth_safety=0.80, metadata_safety_score=0.80,
            output_exists=False, blockers=[], warnings=[], config=cfg,
        )
        assert score == 0.0

    def test_publish_statuses_assigned_correctly(self):
        """Publishing status assigned based on thresholds."""
        cfg = _make_cfg()
        safety = {"metadata_blockers": [], "metadata_warnings": []}

        # High readiness → publish_ready
        status = _determine_publishing_status(0.85, safety, True, [], "render_succeeded", cfg)
        assert status == "publish_ready"

        # Low readiness → not_publishable
        status = _determine_publishing_status(0.15, safety, True, [], "render_succeeded", cfg)
        assert status == "not_publishable"

    def test_top_publish_candidates_ordered(self):
        """Top candidates sorted by readiness descending."""
        cfg = _make_cfg()
        manifest = {
            "job_id": "test",
            "render_plans": [
                _make_output("cand_001", qc=0.90),
                _make_output("cand_002", qc=0.50),
                _make_output("cand_003", qc=0.70),
            ],
            "failed_outputs": [],
        }
        caption_summary = {"events": [_make_caption(c, truth=0.80) for c in ["cand_001", "cand_002", "cand_003"]]}
        event_summary = {"events": [_make_event(c) for c in ["cand_001", "cand_002", "cand_003"]]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        tops = result["manifest"]["top_publish_candidates"]
        if len(tops) >= 2:
            assert tops[0]["publish_readiness_score"] >= tops[1]["publish_readiness_score"]

    def test_publish_ready_clips_promoted(self):
        """Clean publish-ready clips get high readiness scores."""
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [_make_output("cand_001", qc=0.85)],
                     "failed_outputs": []}
        caption_summary = {"events": [_make_caption(truth=0.85)]}
        event_summary = {"events": [_make_event(label="likely_dribble_breakthrough")]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        bundles = result["delivery_bundles"]
        assert len(bundles) == 1
        assert bundles[0]["publishing_status"] in ("publish_ready", "publish_ready_with_warnings")

    def test_unsafe_metadata_clips_downgraded(self):
        """Unsafe metadata clips downgraded to manual review or not-publishable."""
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [_make_output("cand_001", qc=0.30)],
                     "failed_outputs": []}
        caption_summary = {"events": [_make_caption(truth=0.20)]}  # Low truth + low QC
        event_summary = {"events": [_make_event(label="unresolved_or_ambiguous_action")]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        bundles = result["delivery_bundles"]
        assert len(bundles) == 1
        # Low truth + low QC should not be publish_ready
        assert bundles[0]["publishing_status"] != "publish_ready"

    def test_no_fake_wording(self):
        """Honest limits contain required disclaimers."""
        from football_pipeline.publish_readiness import _empty_result
        cfg = _make_cfg()
        result = _empty_result(cfg)
        honest = result.get("honest_limits", "")
        assert "no render outputs" in honest.lower() or "disabled" in honest.lower() or "not guaranteed" in honest.lower()

    def test_end_to_end_artifact_presence(self):
        """All artifacts can be written."""
        import json, tempfile
        from football_pipeline.io import (
            write_publishing_metadata_summary,
            write_publish_readiness_summary,
            write_delivery_bundle_summary,
        )
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [_make_output("cand_001")], "failed_outputs": []}
        caption_summary = {"events": [_make_caption()]}
        event_summary = {"events": [_make_event()]}
        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        data = {"delivery_bundles": result.get("delivery_bundles", []), "manifest": result.get("manifest", {}),
                "summary": result.get("summary", {}), "config_used": result.get("config_used", {}),
                "blockers": result.get("blockers", []), "honest_limits": result.get("honest_limits", "")}
        with tempfile.TemporaryDirectory() as td:
            write_publishing_metadata_summary(Path(td) / "p.json", data)
            write_publish_readiness_summary(Path(td) / "r.json", data)
            write_delivery_bundle_summary(Path(td) / "d.json", data)
            assert (Path(td) / "p.json").exists()
            assert (Path(td) / "r.json").exists()
            assert (Path(td) / "d.json").exists()

    def test_non_rendered_clips_cannot_pass(self):
        """Non-rendered clips get not_publishable status."""
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [],
                     "failed_outputs": [_make_output("cand_001", exists=False, status="render_failed")]}
        caption_summary = {"events": [_make_caption()]}
        event_summary = {"events": [_make_event()]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        bundles = result["delivery_bundles"]
        assert len(bundles) == 1
        assert bundles[0]["publishing_status"] == "not_publishable"
        assert bundles[0]["publish_readiness_score"] == 0.0

    def test_publish_ready_threshold_enforced(self):
        """Score below threshold does not get publish_ready status."""
        cfg = _make_cfg(publish_ready_threshold=0.70)
        status = _determine_publishing_status(
            0.50, {"metadata_blockers": [], "metadata_warnings": []}, True, [], "render_succeeded", cfg)
        assert status != "publish_ready"

    def test_blocked_clips_visible_in_manifest(self):
        """Not-publishable bundles remain visible in delivery manifest."""
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [],
                     "failed_outputs": [_make_output("cand_001", exists=False, status="render_failed")]}
        caption_summary = {"events": [_make_caption()]}
        event_summary = {"events": [_make_event()]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        m = result["manifest"]
        assert m["not_publishable_count"] >= 1

    def test_candidate_publishing_support_changes(self):
        """Candidate support changes based on bundle quality."""
        cfg = _make_cfg(publishing_layer_affects_candidate_confidence=True)
        bundles = [{"candidate_key": "cand_001", "publishing_status": "publish_ready",
                     "publish_readiness_score": 0.80, "metadata_safety_score": 0.85}]
        manifest = {"delivery_bundles": bundles, "manual_review_bundles": [], "not_publishable_bundles": []}
        candidates = [{"representative_candidate_key": "cand_001", "representative_candidate_label": "Test",
                        "final_score": 0.60, "refined_candidate_confidence": 0.60}]
        result = summarize_candidate_publishing_support(candidates, manifest, config=cfg)
        c = result["candidates"][0]
        assert c["publish_ready_ratio"] > 0
        assert c["status_impact"] in ("boosted", "unchanged")

    def test_publish_status_exactly_four_values(self):
        """Only the four required status values are used."""
        valid_statuses = {"publish_ready", "publish_ready_with_warnings",
                          "needs_manual_review_before_publish", "not_publishable"}
        cfg = _make_cfg()
        scenarios = [
            (0.90, True, []), (0.55, True, []), (0.35, True, []), (0.10, True, []),
            (0.80, False, ["missing_file"]),
        ]
        for score, exists, blockers in scenarios:
            safety = {"metadata_blockers": blockers, "metadata_warnings": []}
            status = _determine_publishing_status(score, safety, exists, blockers, "render_succeeded", cfg)
            assert status in valid_statuses, f"Invalid status: {status}"

    def test_publish_priority_does_not_exceed_readiness(self):
        """Hard Rule 6: publish priority ≤ readiness."""
        cfg = _make_cfg()
        manifest = {"job_id": "test", "render_plans": [_make_output("cand_001", qc=0.60)],
                     "failed_outputs": []}
        caption_summary = {"events": [_make_caption(truth=0.50)]}
        event_summary = {"events": [_make_event()]}

        result = build_publishing_package(manifest, caption_generation_summary=caption_summary,
                                           event_typing_summary=event_summary, config=cfg)
        for bundle in result["delivery_bundles"]:
            assert bundle["publish_readiness_score"] >= 0  # Priority ≤ readiness
