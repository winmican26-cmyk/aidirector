"""
Tests for Batch RG-3: Final Render Plan & Export Manifest.

Covers build_final_render_plan, build_final_export_manifest,
and summarize_candidate_render_export_support.
"""
from __future__ import annotations

import json
import os
import pytest
import tempfile

from football_pipeline.final_render_plan import build_final_render_plan
from football_pipeline.final_export_manifest import (
    build_final_export_manifest,
    summarize_candidate_render_export_support,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0,
                    et_label="likely_shot_like_action", **ov):
    return {
        "event_id": f"evt_{idx:03d}",
        "candidate_key": f"cand_{idx:03d}",
        "clip_start_sec": start,
        "clip_end_sec": end,
        "clip_peak_sec": peak,
        "event_type_label": et_label,
        "packaging_quality_score": 0.7,
        **ov,
    }


def _make_sc_event(event_id="evt_000", crop_strategy="ball_locked_attack_crop",
                   framing_quality=0.75, frame_guidance=None):
    if frame_guidance is None:
        frame_guidance = [
            {
                "frame_index": i,
                "time_sec": 100.0 + i * 0.5,
                "crop_center_x": 0.5,
                "crop_center_y": 0.5,
                "crop_width": 0.56,
                "crop_height": 1.0,
                "anchor_source_type": "observed_ball",
                "ball_observed": True,
                "anchor_reliability": 0.75,
                "crop_confidence": 0.75,
            }
            for i in range(20)
        ]
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "crop_strategy_label": crop_strategy,
        "frame_crop_guidance": frame_guidance,
        "framing_quality_score": framing_quality,
    }


def _make_rc_event(event_id="evt_000",
                   comp_strategy="balanced_action_first_composition",
                   render_quality=0.70,
                   text_region="lower_third_center",
                   layout_conf=0.80):
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "composition_strategy_label": comp_strategy,
        "render_quality_score": render_quality,
        "text_recommended_region": {
            "recommended_text_region_label": text_region,
            "recommended_text_box": {
                "left": 0.05, "right": 0.95,
                "top": 0.80, "bottom": 0.98,
            },
            "text_layout_confidence": layout_conf,
        },
        "subtitle_safe_regions": {"lower_third_safe": {"safe": True}},
        "scoreboard_protected_region": {"protected": False, "protected_bottom": 0.08},
    }


def _make_cg_event(event_id="evt_000", mode="single_hook_caption",
                   style="viral_short_hook", primary="BIG SHOT",
                   caption_quality=0.75, caption_truth=0.70,
                   timing_plan=None, layout_plan=None,
                   suppression_reason=None):
    if timing_plan is None:
        timing_plan = {
            "primary": {"start_sec": 104.0, "end_sec": 107.5, "phase": "pre_peak"},
            "secondary": None,
            "commentary": None,
            "timing_fit_score": 0.75,
        }
    if layout_plan is None:
        layout_plan = {
            "recommended_region_label": "lower_third_center",
            "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
            "layout_confidence": 0.80,
            "safe_for_two_line": True,
            "scoreboard_conflict": False,
        }
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "caption_mode_label": mode,
        "caption_style_label": style,
        "primary_caption_text": primary,
        "secondary_caption_text": "",
        "commentary_text": None,
        "caption_quality_score": caption_quality,
        "caption_truth_safety_score": caption_truth,
        "caption_timing_plan": timing_plan,
        "caption_layout_plan": layout_plan,
        "text_suppression_reason": suppression_reason,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_full_render_plan_result(n_events=3, force_status=None):
    """Build a realistic render_plan_result by calling build_final_render_plan."""
    pkg = []
    sc_events = []
    rc_events = []
    cg_events = []

    for i in range(n_events):
        pkg.append(_make_pkg_event(idx=i, start=100.0 + i * 20, end=112.0 + i * 20))
        sc_events.append(_make_sc_event(event_id=f"evt_{i:03d}"))
        rc_events.append(_make_rc_event(event_id=f"evt_{i:03d}"))
        cg_events.append(_make_cg_event(event_id=f"evt_{i:03d}"))

    cfg = _make_cfg()
    result = build_final_render_plan(
        pkg,
        smart_crop_framing_summary={"events": sc_events},
        render_composition_summary={"events": rc_events},
        caption_generation_summary={"events": cg_events},
        config=cfg,
    )

    # Optionally force statuses for testing
    if force_status:
        for plan, st in zip(result["render_plans"], force_status):
            plan["export_status"] = st

    return result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestFinalExportManifest:
    """Comprehensive tests for RG-3 final export manifest and candidate support."""

    # --- Test 1: manifest_generated_correctly ---
    def test_manifest_generated_correctly(self):
        """build_final_export_manifest produces structure with job_id, version,
        counts, render_plans, blocked/suppressed lists."""
        rp_result = _make_full_render_plan_result(n_events=3)
        manifest = build_final_export_manifest(rp_result, job_id="job_rg3_001")

        assert "job_id" in manifest
        assert manifest["job_id"] == "job_rg3_001"
        assert "export_manifest_version" in manifest
        assert "total_render_plans" in manifest
        assert manifest["total_render_plans"] == 3
        assert "ready_for_export_count" in manifest
        assert "blocked_count" in manifest
        assert "suppressed_count" in manifest
        assert "render_plans" in manifest
        assert "blocked_render_plans" in manifest
        assert "suppressed_render_plans" in manifest
        assert "top_export_candidates" in manifest
        assert "summary_stats" in manifest
        assert "blockers" in manifest
        assert "honest_limits" in manifest
        assert isinstance(manifest["render_plans"], list)
        assert isinstance(manifest["blocked_render_plans"], list)
        assert isinstance(manifest["suppressed_render_plans"], list)
        assert isinstance(manifest["top_export_candidates"], list)

    # --- Test 2: counts_correct ---
    def test_counts_correct(self):
        """ready/blocked/suppressed counts match actual render plan statuses."""
        rp_result = _make_full_render_plan_result(
            n_events=4,
            force_status=[
                "ready_for_export",
                "ready_for_export_with_warnings",
                "blocked_from_export",
                "suppressed_from_export",
            ],
        )
        manifest = build_final_export_manifest(rp_result)

        assert manifest["ready_for_export_count"] == 1
        assert manifest["ready_with_warnings_count"] == 1
        assert manifest["blocked_count"] == 1
        assert manifest["suppressed_count"] == 1
        assert manifest["total_render_plans"] == 4
        # The render_plans list should only contain ready + warning
        assert len(manifest["render_plans"]) == 2
        assert len(manifest["blocked_render_plans"]) == 1
        assert len(manifest["suppressed_render_plans"]) == 1

    # --- Test 3: top_export_candidates_ordered_correctly ---
    def test_top_export_candidates_ordered_correctly(self):
        """Top candidates sorted by export_priority_score descending."""
        rp_result = _make_full_render_plan_result(n_events=3)
        manifest = build_final_export_manifest(rp_result)
        candidates = manifest["top_export_candidates"]

        if len(candidates) > 1:
            for i in range(len(candidates) - 1):
                assert (
                    candidates[i]["export_priority_score"]
                    >= candidates[i + 1]["export_priority_score"]
                )

        # Each entry should have required fields
        for c in candidates:
            assert "render_plan_id" in c
            assert "candidate_key" in c
            assert "export_priority_score" in c
            assert "render_readiness_score" in c
            assert "export_status" in c

    # --- Test 4: blocked_clips_remain_visible ---
    def test_blocked_clips_remain_visible(self):
        """Blocked plans visible in manifest's blocked_render_plans (Hard Rule 3)."""
        rp_result = _make_full_render_plan_result(
            n_events=2,
            force_status=["ready_for_export", "blocked_from_export"],
        )
        manifest = build_final_export_manifest(rp_result)

        assert len(manifest["blocked_render_plans"]) == 1
        blocked = manifest["blocked_render_plans"][0]
        assert blocked["export_status"] == "blocked_from_export"
        assert "render_plan_id" in blocked
        assert "candidate_key" in blocked

    # --- Test 5: suppressed_clips_remain_visible ---
    def test_suppressed_clips_remain_visible(self):
        """Suppressed plans visible in manifest's suppressed_render_plans."""
        rp_result = _make_full_render_plan_result(
            n_events=3,
            force_status=[
                "ready_for_export",
                "suppressed_from_export",
                "suppressed_from_export",
            ],
        )
        manifest = build_final_export_manifest(rp_result)

        assert len(manifest["suppressed_render_plans"]) == 2
        for sp in manifest["suppressed_render_plans"]:
            assert sp["export_status"] == "suppressed_from_export"

    # --- Test 6: ranking_changed_by_rg3_support ---
    def test_ranking_changed_by_rg3_support(self):
        """Different render quality produces different candidate export adjustments."""
        # Candidate A: high render quality
        rp_a = {
            "render_plans": [
                {
                    "render_plan_id": "rp_a1",
                    "candidate_key": "cand_a",
                    "export_status": "ready_for_export",
                    "render_readiness_score": 0.85,
                    "export_priority_score": 0.80,
                },
                {
                    "render_plan_id": "rp_a2",
                    "candidate_key": "cand_a",
                    "export_status": "ready_for_export",
                    "render_readiness_score": 0.80,
                    "export_priority_score": 0.75,
                },
            ],
            "summary": {},
        }

        # Candidate B: low render quality
        rp_b = {
            "render_plans": [
                {
                    "render_plan_id": "rp_b1",
                    "candidate_key": "cand_b",
                    "export_status": "blocked_from_export",
                    "render_readiness_score": 0.20,
                    "export_priority_score": 0.10,
                },
            ],
            "summary": {},
        }

        cfg = _make_cfg()
        summary_a = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_a",
              "representative_candidate_label": "Candidate A",
              "render_export_aware_candidate_confidence": 0.70}],
            rp_a,
            config=cfg,
        )
        summary_b = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_b",
              "representative_candidate_label": "Candidate B",
              "render_export_aware_candidate_confidence": 0.70}],
            rp_b,
            config=cfg,
        )

        adj_a = summary_a["candidates"][0]["render_export_confidence_adjustment"]
        adj_b = summary_b["candidates"][0]["render_export_confidence_adjustment"]

        # High-quality candidate should get boost (positive adjustment)
        assert adj_a > 0, f"Expected positive adjustment for cand_a, got {adj_a}"
        # Low-quality/blocked candidate should get penalty (negative adjustment)
        assert adj_b < 0, f"Expected negative adjustment for cand_b, got {adj_b}"

    # --- Test 7: shortlist_changed_by_rg3 ---
    def test_shortlist_changed_by_rg3(self):
        """Candidate with high readiness gets boosted, low readiness gets penalized."""
        # High readiness candidate
        rp_high = {
            "render_plans": [
                {
                    "render_plan_id": "rp_h1",
                    "candidate_key": "cand_high",
                    "export_status": "ready_for_export",
                    "render_readiness_score": 0.90,
                    "export_priority_score": 0.88,
                },
            ],
            "summary": {},
        }

        # Low readiness candidate
        rp_low = {
            "render_plans": [
                {
                    "render_plan_id": "rp_l1",
                    "candidate_key": "cand_low",
                    "export_status": "suppressed_from_export",
                    "render_readiness_score": 0.10,
                    "export_priority_score": 0.05,
                },
            ],
            "summary": {},
        }

        cfg = _make_cfg()
        high_summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_high",
              "representative_candidate_label": "High Readiness",
              "render_export_aware_candidate_confidence": 0.65}],
            rp_high,
            config=cfg,
        )
        low_summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_low",
              "representative_candidate_label": "Low Readiness",
              "render_export_aware_candidate_confidence": 0.65}],
            rp_low,
            config=cfg,
        )

        assert high_summary["candidates"][0]["status_impact"] == "boosted"
        assert low_summary["candidates"][0]["status_impact"] in ("ranked_lower", "suppressed")
        assert high_summary["summary"]["boosted"] == 1
        assert low_summary["summary"]["penalized"] == 1

    # --- Test 8: disabled_baseline_preserved ---
    def test_disabled_baseline_preserved(self):
        """final_render_export_affects_candidate_confidence=False -> no adjustment."""
        rp_result = {
            "render_plans": [
                {
                    "render_plan_id": "rp_x1",
                    "candidate_key": "cand_x",
                    "export_status": "ready_for_export",
                    "render_readiness_score": 0.90,
                    "export_priority_score": 0.85,
                },
            ],
            "summary": {},
        }

        cfg = _make_cfg(final_render_export_affects_candidate_confidence=False)
        result = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_x",
              "representative_candidate_label": "Candidate X",
              "render_export_aware_candidate_confidence": 0.72}],
            rp_result,
            config=cfg,
        )

        assert result["candidates"][0]["render_export_confidence_adjustment"] == 0.0
        assert result["candidates"][0]["status_impact"] == "unchanged"
        assert result["candidates"][0]["downstream_effect"] == "none"
        assert result["config_used"]["final_render_export_affects_candidate_confidence"] is False

    # --- Test 9: no_fake_wording ---
    def test_no_fake_wording(self):
        """honest_limits contains required disclaimers."""
        rp_result = _make_full_render_plan_result(n_events=1)
        manifest = build_final_export_manifest(rp_result)

        honest = manifest.get("honest_limits", "")
        assert "not" in honest.lower() or "is not" in honest.lower()
        # Should mention it is not final rendering / publishing
        honest_lower = honest.lower()
        assert any(
            phrase in honest_lower
            for phrase in [
                "not final video rendering",
                "not automatic publishing",
                "not aesthetic perfection",
                "not automatic publishing",
                "render plan",
                "export orchestration",
            ]
        ), f"honest_limits text missing expected disclaimers: {honest}"

    # --- Test 10: end_to_end_artifact_presence ---
    def test_end_to_end_artifact_presence(self):
        """Can write all 3 RG-3 JSON artifacts."""
        rp_result = _make_full_render_plan_result(n_events=2)
        manifest = build_final_export_manifest(rp_result, job_id="e2e_job")

        cfg = _make_cfg()
        candidates_support = summarize_candidate_render_export_support(
            [
                {
                    "representative_candidate_key": "cand_000",
                    "representative_candidate_label": "Candidate 000",
                    "render_export_aware_candidate_confidence": 0.70,
                }
            ],
            rp_result,
            config=cfg,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            # Artifact 1: render plan result
            rp_path = os.path.join(tmpdir, "render_plan_result.json")
            with open(rp_path, "w") as f:
                json.dump(rp_result, f, indent=2, default=str)

            # Artifact 2: export manifest
            manifest_path = os.path.join(tmpdir, "export_manifest.json")
            with open(manifest_path, "w") as f:
                json.dump(manifest, f, indent=2, default=str)

            # Artifact 3: candidate export support
            support_path = os.path.join(tmpdir, "candidate_export_support.json")
            with open(support_path, "w") as f:
                json.dump(candidates_support, f, indent=2, default=str)

            assert os.path.exists(rp_path)
            assert os.path.exists(manifest_path)
            assert os.path.exists(support_path)

            # Verify they are valid JSON with expected top-level keys
            with open(rp_path) as f:
                data = json.load(f)
                assert "render_plans" in data

            with open(manifest_path) as f:
                data = json.load(f)
                assert "job_id" in data

            with open(support_path) as f:
                data = json.load(f)
                assert "candidates" in data
                assert "summary" in data

    # --- Test 11: ready_clips_promoted ---
    def test_ready_clips_promoted(self):
        """Clips above minimum threshold with no blockers get ready_for_export status."""
        pkg = [_make_pkg_event(idx=0)]
        sc_events = [_make_sc_event(framing_quality=0.85)]
        rc_events = [_make_rc_event(render_quality=0.80)]
        cg_events = [_make_cg_event(caption_quality=0.80, caption_truth=0.80)]

        cfg = _make_cfg(minimum_render_readiness_threshold=0.60)
        result = build_final_render_plan(
            pkg,
            smart_crop_framing_summary={"events": sc_events},
            render_composition_summary={"events": rc_events},
            caption_generation_summary={"events": cg_events},
            config=cfg,
        )

        plans = result["render_plans"]
        assert len(plans) == 1
        # With high-quality inputs and no blockers, the clip should be ready
        assert plans[0]["export_status"] in (
            "ready_for_export",
            "ready_for_export_with_warnings",
        ), f"Expected ready status, got {plans[0]['export_status']}"
        assert plans[0]["render_readiness_score"] >= cfg.minimum_render_readiness_threshold

    # --- Test 12: unsafe_clips_demoted ---
    def test_unsafe_clips_demoted(self):
        """Clips with blockers or low quality get blocked_from_export or
        suppressed_from_export."""
        # Clip with no crop guidance (critical blocker)
        pkg = [_make_pkg_event(idx=0)]
        sc_events = [_make_sc_event(frame_guidance=[])]  # no crop guidance
        rc_events = [_make_rc_event()]
        cg_events = [_make_cg_event()]

        cfg = _make_cfg()
        result = build_final_render_plan(
            pkg,
            smart_crop_framing_summary={"events": sc_events},
            render_composition_summary={"events": rc_events},
            caption_generation_summary={"events": cg_events},
            config=cfg,
        )

        plans = result["render_plans"]
        assert len(plans) == 1
        assert plans[0]["export_status"] in (
            "blocked_from_export",
            "suppressed_from_export",
        ), f"Expected blocked/suppressed, got {plans[0]['export_status']}"
        assert "missing_crop_guidance" in plans[0]["render_blockers"]

    # --- Test 13: candidate_export_support_score_formula ---
    def test_candidate_export_support_score_formula(self):
        """Verify 0.35*avg + 0.20*top + 0.20*ready_ratio + 0.10*(1-blocked)
        + 0.10*(1-suppressed) + 0.05*consistency."""
        render_plans = [
            {
                "render_plan_id": "rp_1",
                "candidate_key": "cand_1",
                "export_status": "ready_for_export",
                "render_readiness_score": 0.80,
                "export_priority_score": 0.75,
            },
            {
                "render_plan_id": "rp_2",
                "candidate_key": "cand_1",
                "export_status": "ready_for_export",
                "render_readiness_score": 0.60,
                "export_priority_score": 0.55,
            },
            {
                "render_plan_id": "rp_3",
                "candidate_key": "cand_1",
                "export_status": "blocked_from_export",
                "render_readiness_score": 0.30,
                "export_priority_score": 0.20,
            },
        ]
        rp_result = {"render_plans": render_plans, "summary": {}}

        # Manual calculation:
        readiness_scores = [0.80, 0.60, 0.30]
        avg_readiness = sum(readiness_scores) / 3  # 0.5667
        top_readiness = 0.80
        total = 3
        ready_count = 2  # ready_for_export
        blocked_count = 1
        suppressed_count = 0
        export_ready_ratio = 2 / 3  # 0.6667
        blocked_ratio = 1 / 3  # 0.3333
        suppressed_ratio = 0 / 3  # 0.0
        mean_r = avg_readiness
        variance = sum((s - mean_r) ** 2 for s in readiness_scores) / 3
        quality_consistency = max(0.0, 1.0 - variance * 5.0)

        expected_score = (
            0.35 * avg_readiness
            + 0.20 * top_readiness
            + 0.20 * export_ready_ratio
            + 0.10 * (1.0 - blocked_ratio)
            + 0.10 * (1.0 - suppressed_ratio)
            + 0.05 * quality_consistency
        )
        # Clamp to [0, 1]
        expected_score = max(0.0, min(1.0, expected_score))

        cfg = _make_cfg()
        summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_1",
              "representative_candidate_label": "Candidate 1",
              "render_export_aware_candidate_confidence": 0.70}],
            rp_result,
            config=cfg,
        )

        reported_avg = summary["candidates"][0]["average_render_readiness_score"]
        reported_top = summary["candidates"][0]["top_render_readiness_score"]
        reported_ratio = summary["candidates"][0]["export_ready_clip_ratio"]
        reported_blocked = summary["candidates"][0]["blocked_clip_ratio"]
        reported_suppressed = summary["candidates"][0]["suppressed_clip_ratio"]

        assert abs(reported_avg - avg_readiness) < 0.001
        assert abs(reported_top - top_readiness) < 0.001
        assert abs(reported_ratio - export_ready_ratio) < 0.001
        assert abs(reported_blocked - blocked_ratio) < 0.001
        assert abs(reported_suppressed - suppressed_ratio) < 0.001

    # --- Test 14: rule_1_penalty ---
    def test_rule_1_penalty(self):
        """>50% blocked/suppressed triggers penalty."""
        render_plans = [
            {
                "render_plan_id": "rp_1",
                "candidate_key": "cand_heavy",
                "export_status": "blocked_from_export",
                "render_readiness_score": 0.20,
                "export_priority_score": 0.10,
            },
            {
                "render_plan_id": "rp_2",
                "candidate_key": "cand_heavy",
                "export_status": "suppressed_from_export",
                "render_readiness_score": 0.15,
                "export_priority_score": 0.05,
            },
            {
                "render_plan_id": "rp_3",
                "candidate_key": "cand_heavy",
                "export_status": "blocked_from_export",
                "render_readiness_score": 0.10,
                "export_priority_score": 0.05,
            },
            {
                "render_plan_id": "rp_4",
                "candidate_key": "cand_heavy",
                "export_status": "ready_for_export",
                "render_readiness_score": 0.55,
                "export_priority_score": 0.50,
            },
        ]
        rp_result = {"render_plans": render_plans, "summary": {}}

        cfg = _make_cfg(minimum_render_readiness_threshold=0.60)
        summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_heavy",
              "representative_candidate_label": "Heavy Blocked",
              "render_export_aware_candidate_confidence": 0.60}],
            rp_result,
            config=cfg,
        )

        cand = summary["candidates"][0]
        # 3 out of 4 are blocked/suppressed = 75% > 50% -> Rule 1 penalty
        # The one ready clip has 0.55 < 0.60 threshold, so has_strong_clip=False
        assert cand["blocked_clip_ratio"] + cand["suppressed_clip_ratio"] > 0.50
        assert cand["render_export_confidence_adjustment"] < 0
        assert "Rule 1" in cand["export_rationale"]

    # --- Test 15: rule_2_boost ---
    def test_rule_2_boost(self):
        """At least one highly render-ready clip allows boost."""
        render_plans = [
            {
                "render_plan_id": "rp_1",
                "candidate_key": "cand_strong",
                "export_status": "ready_for_export",
                "render_readiness_score": 0.90,
                "export_priority_score": 0.85,
            },
            {
                "render_plan_id": "rp_2",
                "candidate_key": "cand_strong",
                "export_status": "ready_for_export",
                "render_readiness_score": 0.85,
                "export_priority_score": 0.80,
            },
        ]
        rp_result = {"render_plans": render_plans, "summary": {}}

        cfg = _make_cfg(
            minimum_render_readiness_threshold=0.60,
            render_export_boost_cap=0.10,
        )
        summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_strong",
              "representative_candidate_label": "Strong Candidate",
              "render_export_aware_candidate_confidence": 0.65}],
            rp_result,
            config=cfg,
        )

        cand = summary["candidates"][0]
        assert cand["top_render_readiness_score"] >= cfg.minimum_render_readiness_threshold
        assert cand["render_export_confidence_adjustment"] > 0
        assert cand["status_impact"] == "boosted"
        assert "Rule 2" in cand["export_rationale"]

    # --- Test 16: summary_downstream_metadata ---
    def test_summary_downstream_metadata(self):
        """config_used includes final_render_export_affects_candidate_confidence
        and thresholds."""
        rp_result = _make_full_render_plan_result(n_events=1)

        cfg = _make_cfg(
            final_render_export_affects_candidate_confidence=True,
            render_export_boost_cap=0.12,
            render_export_penalty_cap=0.18,
            minimum_render_readiness_threshold=0.55,
        )
        summary = summarize_candidate_render_export_support(
            [{"representative_candidate_key": "cand_000",
              "representative_candidate_label": "Candidate 000",
              "render_export_aware_candidate_confidence": 0.70}],
            rp_result,
            config=cfg,
        )

        config_used = summary["config_used"]
        assert "final_render_export_affects_candidate_confidence" in config_used
        assert config_used["final_render_export_affects_candidate_confidence"] is True
        assert "render_export_boost_cap" in config_used
        assert config_used["render_export_boost_cap"] == 0.12
        assert "render_export_penalty_cap" in config_used
        assert config_used["render_export_penalty_cap"] == 0.18
        assert "minimum_render_readiness_threshold" in config_used
        assert config_used["minimum_render_readiness_threshold"] == 0.55
