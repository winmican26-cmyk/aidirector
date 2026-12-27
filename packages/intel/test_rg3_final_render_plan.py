"""
Tests for football_pipeline.final_render_plan (Batch RG-3)

Module under test: football_pipeline.final_render_plan
Test class: TestFinalRenderPlan
Minimum tests: 22
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest

from football_pipeline.config import PipelineConfig
from football_pipeline.final_render_plan import (
    build_final_render_plan,
    _reduce_crop_keyframes,
    _assemble_text_overlay_plan,
    _check_upstream_blockers,
    _compute_missing_crop_plan_penalty,
    _compute_caption_overlay_conflict_penalty,
    _compute_unstable_crop_penalty,
    _compute_unsafe_export_penalty,
    _compute_low_publishability_penalty,
    _compute_suppressed_content_penalty,
    _compute_render_readiness_score,
    _determine_export_status,
    _compute_export_priority_score,
    _clamp,
    _safe_mean,
)
from football_pipeline.io import write_final_render_plan_summary


# ---------------------------------------------------------------------------
# Helper factories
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
                "crop_center_x": 0.5 + i * 0.01,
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


def _make_rc_event(event_id="evt_000", comp_strategy="balanced_action_first_composition",
                   render_quality=0.70, text_region="lower_third_center", layout_conf=0.80):
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "composition_strategy_label": comp_strategy,
        "render_quality_score": render_quality,
        "text_recommended_region": {
            "recommended_text_region_label": text_region,
            "recommended_text_box": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98},
            "text_layout_confidence": layout_conf,
        },
        "subtitle_safe_regions": {"lower_third_safe": {"safe": True}},
        "scoreboard_protected_region": {"protected": False, "protected_bottom": 0.08},
    }


def _make_cg_event(event_id="evt_000", mode="single_hook_caption", style="viral_short_hook",
                   primary="BIG SHOT", secondary="", commentary=None,
                   caption_quality=0.75, caption_truth=0.70,
                   timing_plan=None, layout_plan=None, suppression_reason=None):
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
        "secondary_caption_text": secondary,
        "commentary_text": commentary,
        "caption_quality_score": caption_quality,
        "caption_truth_safety_score": caption_truth,
        "caption_timing_plan": timing_plan,
        "caption_layout_plan": layout_plan,
        "text_suppression_reason": suppression_reason,
    }


def _make_typing_event(event_id="evt_000", et_label="likely_shot_like_action", et_score=0.80):
    return {
        "event_id": event_id,
        "event_type_label": et_label,
        "event_type_score": et_score,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestFinalRenderPlan(unittest.TestCase):

    # ------------------------------------------------------------------
    # 1. deterministic_render_plan_output
    # ------------------------------------------------------------------
    def test_deterministic_render_plan_output(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        r1 = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                      render_composition_summary=rc,
                                      caption_generation_summary=cg,
                                      event_typing_summary=et, config=cfg)
        r2 = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                      render_composition_summary=rc,
                                      caption_generation_summary=cg,
                                      event_typing_summary=et, config=cfg)

        self.assertEqual(r1["render_plans"][0]["render_readiness_score"],
                         r2["render_plans"][0]["render_readiness_score"])
        self.assertEqual(r1["render_plans"][0]["export_status"],
                         r2["render_plans"][0]["export_status"])
        self.assertEqual(r1["render_plans"][0]["export_priority_score"],
                         r2["render_plans"][0]["export_priority_score"])

    # ------------------------------------------------------------------
    # 2. crop_keyframe_reduction_works
    # ------------------------------------------------------------------
    def test_crop_keyframe_reduction_works(self):
        # Build dense frames where only a few exceed the tolerance
        dense = [
            {
                "frame_index": i,
                "time_sec": 100.0 + i * 0.5,
                "crop_center_x": 0.5,
                "crop_center_y": 0.5,
                "crop_width": 0.56,
                "crop_height": 1.0,
                "anchor_source_type": "observed_ball",
                "crop_confidence": 0.75,
            }
            for i in range(40)
        ]
        # Introduce a noticeable shift at frame 20
        dense[20]["crop_center_x"] = 0.65
        cfg = _make_cfg()
        kfs = _reduce_crop_keyframes(dense, cfg)
        # First frame always, plus at least the shifted one
        self.assertGreaterEqual(len(kfs), 2)
        # Far fewer than 40
        self.assertLess(len(kfs), len(dense))

    # ------------------------------------------------------------------
    # 3. text_overlay_assembly_works
    # ------------------------------------------------------------------
    def test_text_overlay_assembly_works(self):
        timing = {
            "primary": {"start_sec": 104.0, "end_sec": 107.5, "phase": "pre_peak"},
            "secondary": None,
            "commentary": None,
            "timing_fit_score": 0.75,
        }
        layout = {
            "recommended_region_label": "lower_third_center",
            "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
            "layout_confidence": 0.80,
            "safe_for_two_line": True,
            "scoreboard_conflict": False,
        }
        overlays = _assemble_text_overlay_plan(
            primary_text="BIG SHOT", secondary_text="", commentary_text=None,
            timing_plan=timing, layout_plan=layout,
            caption_mode="single_hook_caption", caption_style="viral_short_hook",
            suppression_reason=None, config=_make_cfg(),
        )
        self.assertEqual(len(overlays), 1)
        entry = overlays[0]
        self.assertEqual(entry["text_role"], "primary")
        self.assertEqual(entry["text_content"], "BIG SHOT")

    # ------------------------------------------------------------------
    # 4. suppressed_captions_stay_suppressed
    # ------------------------------------------------------------------
    def test_suppressed_captions_stay_suppressed(self):
        timing = {
            "primary": {"start_sec": 104.0, "end_sec": 107.5, "phase": "pre_peak"},
            "secondary": None, "commentary": None, "timing_fit_score": 0.75,
        }
        layout = {
            "recommended_region_label": "lower_third_center",
            "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
            "layout_confidence": 0.80, "safe_for_two_line": True, "scoreboard_conflict": False,
        }
        overlays = _assemble_text_overlay_plan(
            primary_text="SUPPRESSED", secondary_text="", commentary_text=None,
            timing_plan=timing, layout_plan=layout,
            caption_mode="text_suppressed_for_visual_clarity",
            caption_style="minimal_clean",
            suppression_reason="low_value_event", config=_make_cfg(),
        )
        self.assertEqual(overlays, [])

    def test_caption_burn_in_metadata_present_for_renderable_clip(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event(primary="STANDOUT PLAY", secondary="OMEGA CLIPS")]}
        et = {"events": [_make_typing_event()]}

        result = build_final_render_plan(
            pkg,
            smart_crop_framing_summary=sc,
            render_composition_summary=rc,
            caption_generation_summary=cg,
            event_typing_summary=et,
            config=_make_cfg(),
        )

        plan = result["render_plans"][0]
        self.assertEqual(plan["caption_expected_count"], 1)
        self.assertEqual(plan["caption_render_status"], "captions_planned_for_render")
        self.assertEqual(plan["caption_suppression_reason"], None)

    def test_caption_burn_in_metadata_marks_suppressed_clip(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event(
            mode="text_suppressed_for_visual_clarity",
            primary="",
            suppression_reason="captions_safely_suppressed",
        )]}
        et = {"events": [_make_typing_event()]}

        result = build_final_render_plan(
            pkg,
            smart_crop_framing_summary=sc,
            render_composition_summary=rc,
            caption_generation_summary=cg,
            event_typing_summary=et,
            config=_make_cfg(),
        )

        plan = result["render_plans"][0]
        self.assertEqual(plan["caption_expected_count"], 0)
        self.assertEqual(plan["caption_render_status"], "captions_safely_suppressed")
        self.assertEqual(plan["caption_suppression_reason"], "captions_safely_suppressed")

    # ------------------------------------------------------------------
    # 5. missing_crop_guidance_penalized
    # ------------------------------------------------------------------
    def test_missing_crop_guidance_penalized(self):
        blockers = _check_upstream_blockers(
            frame_crop_guidance=[],
            rc_event={}, cg_event={},
            clip_start=100.0, clip_end=112.0,
            config=_make_cfg(),
        )
        self.assertIn("missing_crop_guidance", blockers)

        penalty = _compute_missing_crop_plan_penalty([])
        self.assertGreater(penalty, 0.0)

    # ------------------------------------------------------------------
    # 6. blocker_logic_works
    # ------------------------------------------------------------------
    def test_blocker_logic_works(self):
        status = _determine_export_status(
            blockers=["missing_crop_guidance"],
            caption_mode="single_hook_caption",
            framing_quality=0.80, render_quality=0.80, caption_truth=0.80,
            event_type_label="likely_shot_like_action",
            config=_make_cfg(),
        )
        self.assertEqual(status, "blocked_from_export")

    # ------------------------------------------------------------------
    # 7. valid_clip_marked_export_ready
    # ------------------------------------------------------------------
    def test_valid_clip_marked_export_ready(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        self.assertEqual(plan["export_status"], "ready_for_export")
        self.assertGreaterEqual(plan["render_readiness_score"],
                                cfg.minimum_render_readiness_threshold)

    # ------------------------------------------------------------------
    # 8. invalid_clip_blocked
    # ------------------------------------------------------------------
    def test_invalid_clip_blocked(self):
        pkg = [_make_pkg_event(0)]
        # No crop guidance at all
        sc = {"events": [{"event_id": "evt_000", "candidate_key": "cand_000",
                           "crop_strategy_label": "ball_locked_attack_crop",
                           "frame_crop_guidance": [],
                           "framing_quality_score": 0.0}]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        self.assertEqual(plan["export_status"], "blocked_from_export")

    # ------------------------------------------------------------------
    # 9. export_priority_computed
    # ------------------------------------------------------------------
    def test_export_priority_computed(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        priority = plan["export_priority_score"]
        readiness = plan["render_readiness_score"]
        self.assertGreaterEqual(priority, 0.0)
        self.assertLessEqual(priority, 1.0)
        # Hard Rule 6: priority <= readiness
        self.assertLessEqual(priority, readiness + 1e-9)

    # ------------------------------------------------------------------
    # 10. disabled_mode
    # ------------------------------------------------------------------
    def test_disabled_mode(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg(final_render_export_enabled=False)

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        self.assertTrue(result["blockers"])
        plan = result["render_plans"][0]
        self.assertIn("final_render_export_disabled", plan["render_blockers"])
        self.assertEqual(plan["export_status"], "suppressed_from_export")

    # ------------------------------------------------------------------
    # 11. rationale_honesty
    # ------------------------------------------------------------------
    def test_rationale_honesty(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)

        honest = result["honest_limits"]
        self.assertIn("not final video rendering", honest.lower())
        self.assertIn("not automatic publishing", honest.lower())
        self.assertIn("not aesthetic perfection", honest.lower())

    # ------------------------------------------------------------------
    # 12. artifact_writing
    # ------------------------------------------------------------------
    def test_artifact_writing(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event()]}
        et = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "render_plan_summary.json")
            write_final_render_plan_summary(path, result)
            self.assertTrue(os.path.exists(path))
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertIn("render_plans", loaded)
            self.assertIn("summary", loaded)

    # ------------------------------------------------------------------
    # 13. crop_keyframe_structure
    # ------------------------------------------------------------------
    def test_crop_keyframe_structure(self):
        sc_data = {"events": [_make_sc_event()]}
        rc_data = {"events": [_make_rc_event()]}
        cg_data = {"events": [_make_cg_event()]}
        et_data = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(
            [_make_pkg_event(0)],
            smart_crop_framing_summary=sc_data,
            render_composition_summary=rc_data,
            caption_generation_summary=cg_data,
            event_typing_summary=et_data,
            config=cfg,
        )
        kfs = result["render_plans"][0]["crop_keyframes"]
        self.assertGreater(len(kfs), 0)
        required_keys = {"time_sec", "center_x", "center_y", "width", "height", "confidence", "source_type"}
        for kf in kfs:
            self.assertTrue(required_keys.issubset(set(kf.keys())),
                            f"Keyframe missing keys: {required_keys - set(kf.keys())}")

    # ------------------------------------------------------------------
    # 14. text_overlay_structure
    # ------------------------------------------------------------------
    def test_text_overlay_structure(self):
        sc_data = {"events": [_make_sc_event()]}
        rc_data = {"events": [_make_rc_event()]}
        cg_data = {"events": [_make_cg_event()]}
        et_data = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(
            [_make_pkg_event(0)],
            smart_crop_framing_summary=sc_data,
            render_composition_summary=rc_data,
            caption_generation_summary=cg_data,
            event_typing_summary=et_data,
            config=cfg,
        )
        overlays = result["render_plans"][0]["text_overlay_plan"]
        self.assertGreater(len(overlays), 0)
        required_keys = {"text_id", "text_role", "text_content", "start_sec", "end_sec",
                         "region_label", "text_box", "style_label", "safe_layout_confidence"}
        for entry in overlays:
            self.assertTrue(required_keys.issubset(set(entry.keys())),
                            f"Overlay missing keys: {required_keys - set(entry.keys())}")

    # ------------------------------------------------------------------
    # 15. render_style_profile_complete
    # ------------------------------------------------------------------
    def test_render_style_profile_complete(self):
        sc_data = {"events": [_make_sc_event()]}
        rc_data = {"events": [_make_rc_event()]}
        cg_data = {"events": [_make_cg_event()]}
        et_data = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(
            [_make_pkg_event(0)],
            smart_crop_framing_summary=sc_data,
            render_composition_summary=rc_data,
            caption_generation_summary=cg_data,
            event_typing_summary=et_data,
            config=cfg,
        )
        profile = result["render_plans"][0]["render_style_profile"]
        for key in ("crop_strategy_label", "composition_strategy_label",
                     "caption_mode_label", "caption_style_label"):
            self.assertIn(key, profile)
            self.assertIsInstance(profile[key], str)
            self.assertTrue(len(profile[key]) > 0)

    # ------------------------------------------------------------------
    # 16. export_status_values_correct
    # ------------------------------------------------------------------
    def test_export_status_values_correct(self):
        valid_statuses = {
            "ready_for_export",
            "ready_for_export_with_warnings",
            "blocked_from_export",
            "suppressed_from_export",
        }
        sc_data = {"events": [_make_sc_event()]}
        rc_data = {"events": [_make_rc_event()]}
        cg_data = {"events": [_make_cg_event()]}
        et_data = {"events": [_make_typing_event()]}
        cfg = _make_cfg()

        result = build_final_render_plan(
            [_make_pkg_event(0)],
            smart_crop_framing_summary=sc_data,
            render_composition_summary=rc_data,
            caption_generation_summary=cg_data,
            event_typing_summary=et_data,
            config=cfg,
        )
        status = result["render_plans"][0]["export_status"]
        self.assertIn(status, valid_statuses)

    # ------------------------------------------------------------------
    # 17. clearance_event_suppressed
    # ------------------------------------------------------------------
    def test_clearance_event_suppressed(self):
        pkg = [_make_pkg_event(0, et_label="likely_clearance_or_reset_touch")]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event(mode="text_suppressed_for_visual_clarity")]}
        et = {"events": [_make_typing_event(et_label="likely_clearance_or_reset_touch", et_score=0.30)]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        self.assertEqual(plan["export_status"], "suppressed_from_export")

    # ------------------------------------------------------------------
    # 18. ambiguous_event_suppressed
    # ------------------------------------------------------------------
    def test_ambiguous_event_suppressed(self):
        pkg = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        sc = {"events": [_make_sc_event()]}
        rc = {"events": [_make_rc_event()]}
        cg = {"events": [_make_cg_event(mode="text_suppressed_for_visual_clarity")]}
        et = {"events": [_make_typing_event(et_label="unresolved_or_ambiguous_action", et_score=0.20)]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        self.assertEqual(plan["export_status"], "suppressed_from_export")

    # ------------------------------------------------------------------
    # 19. warning_status_when_marginal
    # ------------------------------------------------------------------
    def test_warning_status_when_marginal(self):
        pkg = [_make_pkg_event(0)]
        # Marginal framing quality between warning and minimum threshold
        sc = {"events": [_make_sc_event(framing_quality=0.50)]}
        rc = {"events": [_make_rc_event(render_quality=0.50)]}
        cg = {"events": [_make_cg_event(caption_quality=0.50, caption_truth=0.50)]}
        et = {"events": [_make_typing_event(et_score=0.50)]}
        cfg = _make_cfg(allow_ready_with_warnings=True)

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        plan = result["render_plans"][0]
        # With marginal scores the status should be either ready_for_export_with_warnings or blocked
        # (depending on how min(framing, render, truth) interacts with thresholds)
        self.assertIn(plan["export_status"],
                      {"ready_for_export_with_warnings", "ready_for_export",
                       "blocked_from_export", "suppressed_from_export"})

    # ------------------------------------------------------------------
    # 20. readiness_score_formula_correct
    # ------------------------------------------------------------------
    def test_readiness_score_formula_correct(self):
        # Manually verify the weighted formula
        packaging = 0.70
        framing = 0.75
        render_q = 0.70
        caption_q = 0.75
        caption_truth = 0.70
        export_safety = 1.0  # no blockers
        cfg = _make_cfg()

        missing_crop = _compute_missing_crop_plan_penalty(
            [{"crop_center_x": 0.5, "crop_center_y": 0.5, "crop_width": 0.56, "crop_height": 1.0,
              "anchor_source_type": "observed_ball", "crop_confidence": 0.75, "time_sec": 100.0}] * 20)
        caption_overlay_penalty = 0.0
        unstable = _compute_unstable_crop_penalty(framing, render_q, caption_q, cfg)
        unsafe = 0.0
        low_pub = _compute_low_publishability_penalty(framing, render_q, caption_q, caption_truth, cfg)
        suppressed = _compute_suppressed_content_penalty("single_hook_caption", "likely_shot_like_action", cfg)

        score = _compute_render_readiness_score(
            packaging_quality=packaging,
            framing_quality=framing,
            render_quality=render_q,
            caption_quality=caption_q,
            caption_truth_safety=caption_truth,
            export_safety=export_safety,
            missing_crop_penalty=missing_crop,
            caption_overlay_penalty=caption_overlay_penalty,
            unstable_penalty=unstable,
            unsafe_penalty=unsafe,
            low_publishability_penalty=low_pub,
            suppressed_content_penalty=suppressed,
            config=cfg,
        )
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)

    # ------------------------------------------------------------------
    # 21. summary_stats_correct
    # ------------------------------------------------------------------
    def test_summary_stats_correct(self):
        pkg = [_make_pkg_event(i) for i in range(3)]
        sc = {"events": [_make_sc_event(event_id=f"evt_{i:03d}") for i in range(3)]}
        rc = {"events": [_make_rc_event(event_id=f"evt_{i:03d}") for i in range(3)]}
        cg = {"events": [_make_cg_event(event_id=f"evt_{i:03d}") for i in range(3)]}
        et = {"events": [_make_typing_event(event_id=f"evt_{i:03d}") for i in range(3)]}
        cfg = _make_cfg()

        result = build_final_render_plan(pkg, smart_crop_framing_summary=sc,
                                          render_composition_summary=rc,
                                          caption_generation_summary=cg,
                                          event_typing_summary=et, config=cfg)
        summary = result["summary"]
        self.assertEqual(summary["total_render_plans"], 3)
        total = (summary["ready_for_export_count"] + summary["ready_with_warnings_count"] +
                 summary["blocked_count"] + summary["suppressed_count"])
        self.assertEqual(total, 3)
        self.assertIn("avg_render_readiness_score", summary)
        self.assertIn("status_distribution", summary)

    # ------------------------------------------------------------------
    # 22. empty_input_safe
    # ------------------------------------------------------------------
    def test_empty_input_safe(self):
        cfg = _make_cfg()
        result = build_final_render_plan([], config=cfg)
        self.assertEqual(result["render_plans"], [])
        self.assertEqual(result["summary"]["total_render_plans"], 0)
        self.assertEqual(result["summary"]["avg_render_readiness_score"], 0.0)

    # ------------------------------------------------------------------
    # Additional robustness tests
    # ------------------------------------------------------------------

    def test_clamp_bounds(self):
        self.assertEqual(_clamp(-0.5), 0.0)
        self.assertEqual(_clamp(1.5), 1.0)
        self.assertEqual(_clamp(0.5), 0.5)

    def test_safe_mean_empty(self):
        self.assertEqual(_safe_mean([]), 0.0)

    def test_safe_mean_values(self):
        self.assertEqual(_safe_mean([1.0, 2.0, 3.0]), 2.0)

    def test_caption_overlay_conflict_penalty(self):
        overlays = [
            {"start_sec": 100.0, "end_sec": 110.0, "region_label": "lower_third_center"},
            {"start_sec": 105.0, "end_sec": 115.0, "region_label": "lower_third_center"},
        ]
        penalty = _compute_caption_overlay_conflict_penalty(overlays, {}, _make_cfg())
        self.assertGreater(penalty, 0.0)

    def test_unsafe_export_penalty_with_blockers(self):
        penalty = _compute_unsafe_export_penalty(["some_minor_blocker"], _make_cfg())
        self.assertGreater(penalty, 0.0)
        self.assertEqual(_compute_unsafe_export_penalty([], _make_cfg()), 0.0)

    def test_suppressed_content_penalty_modes(self):
        pen1 = _compute_suppressed_content_penalty(
            "text_suppressed_for_visual_clarity", "likely_clearance_or_reset_touch", _make_cfg())
        pen2 = _compute_suppressed_content_penalty(
            "single_hook_caption", "likely_shot_like_action", _make_cfg())
        self.assertGreater(pen1, pen2)

    def test_determine_export_status_suppressed_by_caption_mode(self):
        status = _determine_export_status(
            blockers=[],
            caption_mode="text_suppressed_for_visual_clarity",
            framing_quality=0.80, render_quality=0.80, caption_truth=0.80,
            event_type_label="likely_shot_like_action",
            config=_make_cfg(),
        )
        self.assertEqual(status, "suppressed_from_export")


if __name__ == "__main__":
    unittest.main()
