"""
Tests for RG-3: Final Render Plan, Export Readiness, and Final Export Manifest.

Covers:
  - build_final_render_plan
  - assess_export_readiness
  - build_final_export_manifest
  - summarize_candidate_render_export_support
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest

from football_pipeline.final_render_plan import build_final_render_plan
from football_pipeline.export_readiness import assess_export_readiness
from football_pipeline.final_export_manifest import (
    build_final_export_manifest,
    summarize_candidate_render_export_support,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {"event_id": f"evt_{idx:03d}", "candidate_key": f"cand_{idx:03d}",
            "clip_start_sec": start, "clip_end_sec": end, "clip_peak_sec": peak,
            "event_type_label": et_label, "packaging_quality_score": 0.7, **ov}


def _make_sc_event(event_id="evt_000", crop_strategy="ball_locked_attack_crop", framing_quality=0.75, frame_guidance=None):
    if frame_guidance is None:
        frame_guidance = [{"frame_index": i, "time_sec": 100.0 + i * 0.5, "crop_center_x": 0.5 + i * 0.01,
                           "crop_center_y": 0.5, "crop_width": 0.56, "crop_height": 1.0,
                           "anchor_source_type": "observed_ball", "ball_observed": True,
                           "anchor_reliability": 0.75, "crop_confidence": 0.75} for i in range(20)]
    return {"event_id": event_id, "candidate_key": "cand_000",
            "crop_strategy_label": crop_strategy, "frame_crop_guidance": frame_guidance,
            "framing_quality_score": framing_quality}


def _make_rc_event(event_id="evt_000", comp_strategy="balanced_action_first_composition", render_quality=0.70,
                   text_region="lower_third_center", layout_conf=0.80):
    return {"event_id": event_id, "candidate_key": "cand_000",
            "composition_strategy_label": comp_strategy, "render_quality_score": render_quality,
            "text_recommended_region": {"recommended_text_region_label": text_region,
                "recommended_text_box": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98},
                "text_layout_confidence": layout_conf},
            "subtitle_safe_regions": {"lower_third_safe": {"safe": True}},
            "scoreboard_protected_region": {"protected": False, "protected_bottom": 0.08}}


def _make_cg_event(event_id="evt_000", mode="single_hook_caption", style="viral_short_hook",
                   primary="BIG SHOT", caption_quality=0.75, caption_truth=0.70,
                   timing_plan=None, layout_plan=None, suppression_reason=None):
    if timing_plan is None:
        timing_plan = {"primary": {"start_sec": 104.0, "end_sec": 107.5, "phase": "pre_peak"},
                       "secondary": None, "commentary": None, "timing_fit_score": 0.75}
    if layout_plan is None:
        layout_plan = {"recommended_region_label": "lower_third_center",
                       "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
                       "layout_confidence": 0.80, "safe_for_two_line": True, "scoreboard_conflict": False}
    return {"event_id": event_id, "candidate_key": "cand_000",
            "caption_mode_label": mode, "caption_style_label": style,
            "primary_caption_text": primary, "secondary_caption_text": "",
            "commentary_text": None, "caption_quality_score": caption_quality,
            "caption_truth_safety_score": caption_truth,
            "caption_timing_plan": timing_plan, "caption_layout_plan": layout_plan,
            "text_suppression_reason": suppression_reason}


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_summaries(pkg_events, sc_events=None, rc_events=None, cg_events=None, et_events=None):
    """Wrap individual events into the summary dicts expected by build_final_render_plan."""
    def _wrap(evs):
        return {"events": evs} if evs else None
    return (_wrap(sc_events), _wrap(rc_events), _wrap(cg_events), _wrap(et_events))


def _build_render_plan_with_one_event(pkg_start=100.0, pkg_end=112.0, **pkg_kwargs):
    pkg = _make_pkg_event(idx=0, start=pkg_start, end=pkg_end, **pkg_kwargs)
    sc = _make_sc_event()
    rc = _make_rc_event()
    cg = _make_cg_event()
    summaries = _make_summaries([pkg], [sc], [rc], [cg])
    return build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                    render_composition_summary=summaries[1],
                                    caption_generation_summary=summaries[2],
                                    event_typing_summary=summaries[3])


class TestExportReadiness(unittest.TestCase):

    # -----------------------------------------------------------------------
    # 1. readiness_score_computed_correctly
    # -----------------------------------------------------------------------
    def test_readiness_score_computed_correctly(self):
        """render_readiness_score is computed and in [0,1]."""
        plan = _build_render_plan_with_one_event()
        rp = plan["render_plans"][0]
        score = rp["render_readiness_score"]
        self.assertIsInstance(score, float)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)
        # Verify it is non-trivial for a healthy clip
        self.assertGreater(score, 0.3)

    # -----------------------------------------------------------------------
    # 2. warning_vs_blocked_distinction
    # -----------------------------------------------------------------------
    def test_warning_vs_blocked_distinction(self):
        """Clips above warning threshold get warnings, below get blocked."""
        # High-quality clip => ready_for_export
        cfg_high = _make_cfg(minimum_render_readiness_threshold=0.30,
                             warning_render_readiness_threshold=0.20)
        plan_high = _build_render_plan_with_one_event(config=cfg_high)
        status_high = plan_high["render_plans"][0]["export_status"]
        self.assertIn(status_high, ("ready_for_export", "ready_for_export_with_warnings"))

        # Low-quality crop/framing => blocked
        # We need readiness between suppression_threshold and warning_threshold
        # so that it triggers blocked (not suppressed, not ready).
        # With suppression at 0.05, framing=0.35 => readiness ~0.35,
        # which is < warning(0.45) and > suppression(0.05) => blocked.
        sc_bad = _make_sc_event(framing_quality=0.35)
        rc_bad = _make_rc_event(render_quality=0.35)
        cg_bad = _make_cg_event(caption_quality=0.35, caption_truth=0.35)
        pkg = _make_pkg_event(packaging_quality_score=0.35)
        summaries = _make_summaries([pkg], [sc_bad], [rc_bad], [cg_bad])
        cfg_low = _make_cfg(minimum_render_readiness_threshold=0.60,
                            warning_render_readiness_threshold=0.45,
                            suppression_render_readiness_threshold=0.05,
                            allow_ready_with_warnings=False)
        plan_low = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                            render_composition_summary=summaries[1],
                                            caption_generation_summary=summaries[2],
                                            event_typing_summary=summaries[3], config=cfg_low)
        status_low = plan_low["render_plans"][0]["export_status"]
        self.assertEqual(status_low, "blocked_from_export")

    # -----------------------------------------------------------------------
    # 3. blocker_free_clip_exported
    # -----------------------------------------------------------------------
    def test_blocker_free_clip_exported(self):
        """No blockers -> ready_for_export."""
        plan = _build_render_plan_with_one_event()
        rp = plan["render_plans"][0]
        self.assertEqual(rp["render_blockers"], [])
        self.assertEqual(rp["export_status"], "ready_for_export")

    # -----------------------------------------------------------------------
    # 4. clip_with_unresolved_conflicts_blocked
    # -----------------------------------------------------------------------
    def test_clip_with_unresolved_conflicts_blocked(self):
        """Critical blocker -> blocked_from_export."""
        sc = _make_sc_event(frame_guidance=[])  # missing crop guidance = critical blocker
        rc = _make_rc_event()
        cg = _make_cg_event()
        pkg = _make_pkg_event()
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        plan = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                        render_composition_summary=summaries[1],
                                        caption_generation_summary=summaries[2],
                                        event_typing_summary=summaries[3])
        rp = plan["render_plans"][0]
        self.assertIn("missing_crop_guidance", rp["render_blockers"])
        self.assertEqual(rp["export_status"], "blocked_from_export")

    # -----------------------------------------------------------------------
    # 5. low_publishability_penalized
    # -----------------------------------------------------------------------
    def test_low_publishability_penalized(self):
        """Low quality inputs -> readiness below threshold."""
        sc = _make_sc_event(framing_quality=0.15)
        rc = _make_rc_event(render_quality=0.15)
        cg = _make_cg_event(caption_quality=0.15, caption_truth=0.15)
        pkg = _make_pkg_event(packaging_quality_score=0.15)
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        cfg = _make_cfg(minimum_render_readiness_threshold=0.60)
        plan = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                        render_composition_summary=summaries[1],
                                        caption_generation_summary=summaries[2],
                                        event_typing_summary=summaries[3], config=cfg)
        rp = plan["render_plans"][0]
        self.assertLess(rp["render_readiness_score"], cfg.minimum_render_readiness_threshold)

    # -----------------------------------------------------------------------
    # 6. technical_renderability_not_enough_for_low_value
    # -----------------------------------------------------------------------
    def test_technical_renderability_not_enough_for_low_value(self):
        """Clearance type suppressed even if technically renderable."""
        sc = _make_sc_event(framing_quality=0.75)
        rc = _make_rc_event(render_quality=0.70)
        cg = _make_cg_event(mode="text_suppressed_for_visual_clarity")
        pkg = _make_pkg_event(et_label="likely_clearance_or_reset_touch")
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        cfg = _make_cfg(minimum_render_readiness_threshold=0.60)
        plan = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                        render_composition_summary=summaries[1],
                                        caption_generation_summary=summaries[2],
                                        event_typing_summary=summaries[3], config=cfg)
        rp = plan["render_plans"][0]
        self.assertEqual(rp["export_status"], "suppressed_from_export")

    # -----------------------------------------------------------------------
    # 7. export_priority_respects_readiness
    # -----------------------------------------------------------------------
    def test_export_priority_respects_readiness(self):
        """Hard Rule 6: priority <= readiness."""
        plan = _build_render_plan_with_one_event()
        rp = plan["render_plans"][0]
        self.assertLessEqual(rp["export_priority_score"], rp["render_readiness_score"])

    # -----------------------------------------------------------------------
    # 8. deterministic_ordering
    # -----------------------------------------------------------------------
    def test_deterministic_ordering(self):
        """Same input -> same output."""
        pkg1 = _make_pkg_event(idx=0)
        pkg2 = _make_pkg_event(idx=1)
        sc1 = _make_sc_event(event_id="evt_000")
        sc2 = _make_sc_event(event_id="evt_001")
        rc1 = _make_rc_event(event_id="evt_000")
        rc2 = _make_rc_event(event_id="evt_001")
        cg1 = _make_cg_event(event_id="evt_000")
        cg2 = _make_cg_event(event_id="evt_001")
        summaries1 = _make_summaries([pkg1, pkg2], [sc1, sc2], [rc1, rc2], [cg1, cg2])

        def _run():
            return build_final_render_plan([pkg1, pkg2],
                                            smart_crop_framing_summary=summaries1[0],
                                            render_composition_summary=summaries1[1],
                                            caption_generation_summary=summaries1[2],
                                            event_typing_summary=summaries1[3])

        result_a = _run()
        result_b = _run()
        # Compare readiness scores and statuses
        for ra, rb in zip(result_a["render_plans"], result_b["render_plans"]):
            self.assertEqual(ra["render_readiness_score"], rb["render_readiness_score"])
            self.assertEqual(ra["export_status"], rb["export_status"])
            self.assertEqual(ra["export_priority_score"], rb["export_priority_score"])

    # -----------------------------------------------------------------------
    # 9. empty_input_safe
    # -----------------------------------------------------------------------
    def test_empty_input_safe(self):
        """Empty events returns safe defaults."""
        cfg = _make_cfg()
        plan = build_final_render_plan([], config=cfg)
        self.assertEqual(plan["render_plans"], [])
        self.assertEqual(plan["summary"]["total_render_plans"], 0)
        self.assertEqual(plan["summary"]["ready_for_export_count"], 0)
        self.assertEqual(plan["summary"]["blocked_count"], 0)
        self.assertEqual(plan["summary"]["avg_render_readiness_score"], 0.0)

    # -----------------------------------------------------------------------
    # 10. manifest_generated_correctly
    # -----------------------------------------------------------------------
    def test_manifest_generated_correctly(self):
        """build_final_export_manifest produces valid structure with job_id, version, counts."""
        plan = _build_render_plan_with_one_event()
        manifest = build_final_export_manifest(plan, job_id="test_job_001")
        self.assertEqual(manifest["job_id"], "test_job_001")
        self.assertIn("export_manifest_version", manifest)
        self.assertIn("total_render_plans", manifest)
        self.assertIn("ready_for_export_count", manifest)
        self.assertIn("blocked_count", manifest)
        self.assertIn("suppressed_count", manifest)
        self.assertIsInstance(manifest["top_export_candidates"], list)
        self.assertIsInstance(manifest["render_plans"], list)

    # -----------------------------------------------------------------------
    # 11. manifest_counts_correct
    # -----------------------------------------------------------------------
    def test_manifest_counts_correct(self):
        """ready/blocked/suppressed counts match render plan statuses."""
        # Build a plan with 1 ready + 1 blocked
        pkg_ready = _make_pkg_event(idx=0)
        sc_ready = _make_sc_event(event_id="evt_000")
        rc_ready = _make_rc_event(event_id="evt_000")
        cg_ready = _make_cg_event(event_id="evt_000")

        pkg_blocked = _make_pkg_event(idx=1)
        sc_blocked = _make_sc_event(event_id="evt_001", frame_guidance=[])
        rc_blocked = _make_rc_event(event_id="evt_001")
        cg_blocked = _make_cg_event(event_id="evt_001")

        summaries = _make_summaries([pkg_ready, pkg_blocked],
                                     [sc_ready, sc_blocked],
                                     [rc_ready, rc_blocked],
                                     [cg_ready, cg_blocked])
        rp = build_final_render_plan([pkg_ready, pkg_blocked],
                                      smart_crop_framing_summary=summaries[0],
                                      render_composition_summary=summaries[1],
                                      caption_generation_summary=summaries[2],
                                      event_typing_summary=summaries[3])

        manifest = build_final_export_manifest(rp)
        # Count statuses from render_plans directly
        statuses = [p["export_status"] for p in rp["render_plans"]]
        ready_count = statuses.count("ready_for_export") + statuses.count("ready_for_export_with_warnings")
        blocked_count = statuses.count("blocked_from_export")
        suppressed_count = statuses.count("suppressed_from_export")

        self.assertEqual(manifest["ready_for_export_count"], ready_count)
        self.assertEqual(manifest["blocked_count"], blocked_count)
        self.assertEqual(manifest["suppressed_count"], suppressed_count)

    # -----------------------------------------------------------------------
    # 12. top_export_candidates_ordered
    # -----------------------------------------------------------------------
    def test_top_export_candidates_ordered(self):
        """Top candidates sorted by export_priority_score descending."""
        # Create two ready clips with different quality levels
        pkg1 = _make_pkg_event(idx=0, packaging_quality_score=0.90)
        sc1 = _make_sc_event(event_id="evt_000", framing_quality=0.90)
        rc1 = _make_rc_event(event_id="evt_000", render_quality=0.85)
        cg1 = _make_cg_event(event_id="evt_000", caption_quality=0.85, caption_truth=0.85)

        pkg2 = _make_pkg_event(idx=1, packaging_quality_score=0.50)
        sc2 = _make_sc_event(event_id="evt_001", framing_quality=0.60)
        rc2 = _make_rc_event(event_id="evt_001", render_quality=0.55)
        cg2 = _make_cg_event(event_id="evt_001", caption_quality=0.55, caption_truth=0.55)

        summaries = _make_summaries([pkg1, pkg2], [sc1, sc2], [rc1, rc2], [cg1, cg2])
        rp = build_final_render_plan([pkg1, pkg2],
                                      smart_crop_framing_summary=summaries[0],
                                      render_composition_summary=summaries[1],
                                      caption_generation_summary=summaries[2],
                                      event_typing_summary=summaries[3])

        manifest = build_final_export_manifest(rp)
        candidates = manifest["top_export_candidates"]
        scores = [c["export_priority_score"] for c in candidates]
        self.assertEqual(scores, sorted(scores, reverse=True))

    # -----------------------------------------------------------------------
    # 13. blocked_clips_remain_visible
    # -----------------------------------------------------------------------
    def test_blocked_clips_remain_visible(self):
        """Blocked plans appear in manifest's blocked_render_plans."""
        pkg = _make_pkg_event()
        sc = _make_sc_event(frame_guidance=[])
        rc = _make_rc_event()
        cg = _make_cg_event()
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        rp = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                      render_composition_summary=summaries[1],
                                      caption_generation_summary=summaries[2],
                                      event_typing_summary=summaries[3])
        manifest = build_final_export_manifest(rp)
        self.assertGreater(len(manifest["blocked_render_plans"]), 0)
        self.assertEqual(manifest["blocked_render_plans"][0]["export_status"], "blocked_from_export")

    # -----------------------------------------------------------------------
    # 14. suppressed_clips_remain_visible
    # -----------------------------------------------------------------------
    def test_suppressed_clips_remain_visible(self):
        """Suppressed plans appear in manifest's suppressed_render_plans."""
        pkg = _make_pkg_event(et_label="likely_clearance_or_reset_touch")
        sc = _make_sc_event(framing_quality=0.75)
        rc = _make_rc_event(render_quality=0.70)
        cg = _make_cg_event(mode="text_suppressed_for_visual_clarity")
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        rp = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                      render_composition_summary=summaries[1],
                                      caption_generation_summary=summaries[2],
                                      event_typing_summary=summaries[3])
        manifest = build_final_export_manifest(rp)
        self.assertGreater(len(manifest["suppressed_render_plans"]), 0)
        self.assertEqual(manifest["suppressed_render_plans"][0]["export_status"], "suppressed_from_export")

    # -----------------------------------------------------------------------
    # 15. candidate_export_support_summary_works
    # -----------------------------------------------------------------------
    def test_candidate_export_support_summary_works(self):
        """summarize_candidate_render_export_support produces valid output with required fields."""
        plan = _build_render_plan_with_one_event()
        candidates = [{"representative_candidate_key": "cand_000",
                       "representative_candidate_label": "Test Candidate",
                       "final_score": 0.72}]
        result = summarize_candidate_render_export_support(candidates, plan)
        self.assertIn("candidates", result)
        self.assertIn("summary", result)
        self.assertIn("config_used", result)
        self.assertGreaterEqual(len(result["candidates"]), 1)
        cand = result["candidates"][0]
        for field in ("representative_candidate_key", "average_render_readiness_score",
                       "top_render_readiness_score", "export_ready_clip_ratio",
                       "render_export_confidence_adjustment", "status_impact",
                       "downstream_effect", "export_rationale"):
            self.assertIn(field, cand)

    # -----------------------------------------------------------------------
    # 16. artifact_writing
    # -----------------------------------------------------------------------
    def test_artifact_writing(self):
        """Can write all 3 RG-3 artifacts as JSON files."""
        pkg = _make_pkg_event()
        sc = _make_sc_event()
        rc = _make_rc_event()
        cg = _make_cg_event()
        summaries = _make_summaries([pkg], [sc], [rc], [cg])

        render_plan = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                               render_composition_summary=summaries[1],
                                               caption_generation_summary=summaries[2],
                                               event_typing_summary=summaries[3])
        readiness = assess_export_readiness(render_plan["render_plans"][0])
        manifest = build_final_export_manifest(render_plan, job_id="artifact_test_job")

        with tempfile.TemporaryDirectory() as tmpdir:
            paths = {
                "final_render_plan_summary.json": render_plan,
                "export_readiness_summary.json": readiness,
                "final_export_manifest_summary.json": manifest,
            }
            for filename, data in paths.items():
                fpath = os.path.join(tmpdir, filename)
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
                self.assertTrue(os.path.exists(fpath))
                # Verify round-trip
                with open(fpath, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                self.assertIsInstance(loaded, dict)

    # -----------------------------------------------------------------------
    # 17. assess_export_readiness_classification
    # -----------------------------------------------------------------------
    def test_assess_export_readiness_classification(self):
        """assess_export_readiness returns correct classification for each status."""
        for status, expected_class in [
            ("ready_for_export", "ready"),
            ("ready_for_export_with_warnings", "ready_with_warnings"),
            ("blocked_from_export", "blocked"),
            ("suppressed_from_export", "suppressed"),
        ]:
            plan = _build_render_plan_with_one_event()
            # Mutate export_status to test all branches
            plan["render_plans"][0]["export_status"] = status
            result = assess_export_readiness(plan["render_plans"][0])
            self.assertEqual(result["readiness_classification"], expected_class)

    # -----------------------------------------------------------------------
    # 18. readiness_score_formula_weights_produce_expected_range
    # -----------------------------------------------------------------------
    def test_readiness_score_formula_weights_produce_expected_range(self):
        """Render readiness formula with max-quality inputs yields score >= 0.80."""
        pkg = _make_pkg_event(packaging_quality_score=1.0)
        sc = _make_sc_event(framing_quality=1.0)
        rc = _make_rc_event(render_quality=1.0)
        cg = _make_cg_event(caption_quality=1.0, caption_truth=1.0)
        summaries = _make_summaries([pkg], [sc], [rc], [cg])
        plan = build_final_render_plan([pkg], smart_crop_framing_summary=summaries[0],
                                        render_composition_summary=summaries[1],
                                        caption_generation_summary=summaries[2],
                                        event_typing_summary=summaries[3])
        rp = plan["render_plans"][0]
        # With no penalties and all qualities at 1.0, score should be near 1.0
        self.assertGreaterEqual(rp["render_readiness_score"], 0.80)


if __name__ == "__main__":
    unittest.main()
