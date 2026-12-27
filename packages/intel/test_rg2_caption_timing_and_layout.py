"""
RG-2 Caption Timing and Layout Tests

Covers:
- compute_caption_timing, compute_caption_layout (from caption_timing_and_layout)
- _compute_caption_timing, _compute_caption_layout, _determine_caption_mode,
  _compute_caption_quality (from caption_generation)
- build_caption_generation_plan (from caption_generation)
- summarize_caption_generation, summarize_candidate_caption_generation_support
  (from caption_generation_summary)
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from football_pipeline.caption_generation import (
    build_caption_generation_plan,
    _compute_caption_timing,
    _compute_caption_layout,
    _determine_caption_mode,
    _compute_caption_quality,
)
from football_pipeline.caption_timing_and_layout import (
    compute_caption_timing,
    compute_caption_layout,
)
from football_pipeline.caption_generation_summary import (
    summarize_caption_generation,
    summarize_candidate_caption_generation_support,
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


def _make_rc_event(event_id="evt_000", text_region="lower_third_center",
                   layout_conf=0.80, sb_active=False, sb_bottom=0.08):
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "text_recommended_region": {
            "recommended_text_region_label": text_region,
            "recommended_text_box": {"left": 0.05, "right": 0.95,
                                     "top": 0.80, "bottom": 0.98},
            "text_layout_confidence": layout_conf,
        },
        "subtitle_safe_regions": {
            "lower_third_safe": {
                "safe": True, "left": 0.05, "right": 0.95,
                "top": 0.80, "bottom": 0.98,
            },
        },
        "action_protected_region": {"protected_bottom": 0.65},
        "scoreboard_protected_region": {
            "protected": sb_active,
            "protected_bottom": sb_bottom,
        },
        "render_quality_score": 0.70,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCaptionTimingAndLayout(unittest.TestCase):

    # 1. primary_caption_appears_pre_peak
    def test_primary_caption_appears_pre_peak(self):
        cfg = _make_cfg()
        result = compute_caption_timing(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="single_hook_caption",
            event_type_label="likely_shot_like_action",
            config=cfg,
        )
        primary = result["primary"]
        self.assertIsNotNone(primary)
        self.assertLess(primary["start_sec"], 106.0)  # before peak
        self.assertEqual(primary["phase"], "pre_peak")

    # 2. secondary_caption_timing_works
    def test_secondary_caption_timing_works(self):
        cfg = _make_cfg(caption_allow_two_stage_caption=True)
        result = compute_caption_timing(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="two_stage_caption",
            event_type_label="likely_shot_like_action",
            config=cfg,
        )
        secondary = result["secondary"]
        self.assertIsNotNone(secondary)
        # secondary phase should be "peak" and near the peak
        self.assertEqual(secondary["phase"], "peak")
        self.assertLessEqual(secondary["start_sec"], 106.0)
        self.assertGreaterEqual(secondary["end_sec"], 106.0)

    # 3. commentary_light_mode_works
    def test_commentary_light_mode_works(self):
        cfg = _make_cfg(caption_allow_commentary_light_mode=True)
        result = compute_caption_timing(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="commentary_light_caption",
            event_type_label="likely_shot_like_action",
            config=cfg,
        )
        commentary = result["commentary"]
        self.assertIsNotNone(commentary)
        self.assertEqual(commentary["phase"], "post_peak")
        self.assertGreaterEqual(commentary["start_sec"], 106.0)

    # 4. lower_third_safe_layout_works
    def test_lower_third_safe_layout_works(self):
        cfg = _make_cfg()
        rc = _make_rc_event(
            text_region="lower_third_center",
            layout_conf=0.80,
            sb_active=False,
        )
        layout = compute_caption_layout(rc, config=cfg)
        self.assertEqual(layout["recommended_region_label"], "lower_third_center")
        self.assertTrue(layout["safe_for_two_line"])
        self.assertFalse(layout["scoreboard_conflict"])
        self.assertGreater(layout["layout_confidence"], 0.0)

    # 5. mid_safe_band_fallback_works
    def test_mid_safe_band_fallback_works(self):
        cfg = _make_cfg()
        rc = _make_rc_event(
            text_region="text_not_recommended",
            layout_conf=0.20,
            sb_active=False,
        )
        # Override subtitle_safe_regions lower_third_safe safe=False
        rc["subtitle_safe_regions"]["lower_third_safe"]["safe"] = False
        layout = compute_caption_layout(rc, config=cfg)
        self.assertFalse(layout["safe_for_two_line"])
        # text_box should still have valid coordinates
        tb = layout["text_box"]
        self.assertGreaterEqual(tb["w"], 0.0)
        self.assertGreaterEqual(tb["h"], 0.0)

    # 6. text_not_recommended_suppression_path_works
    def test_text_not_recommended_suppression_path_works(self):
        cfg = _make_cfg()
        rc = _make_rc_event(
            text_region="text_not_recommended",
            layout_conf=0.10,
            sb_active=False,
        )
        layout = compute_caption_layout(rc, config=cfg)
        self.assertEqual(layout["recommended_region_label"], "text_not_recommended")
        self.assertLess(layout["layout_confidence"], cfg.caption_layout_confidence_threshold)

    # 7. unstable_layout_penalized
    def test_unstable_layout_penalized(self):
        cfg = _make_cfg()
        # Low layout confidence
        low_quality = _compute_caption_quality(
            truth_safety_score=0.70,
            hook_strength=0.80,
            layout_confidence=0.15,  # low
            timing_fit=0.75,
            style_fit=0.70,
            overclaim_penalty=0.0,
            visual_conflict=0.0,
            timing_mismatch=0.0,
            verbosity=0.0,
            ambiguity=0.0,
            layout_instability=0.0,
            config=cfg,
        )
        # Compare with high layout confidence
        high_quality = _compute_caption_quality(
            truth_safety_score=0.70,
            hook_strength=0.80,
            layout_confidence=0.85,  # high
            timing_fit=0.75,
            style_fit=0.70,
            overclaim_penalty=0.0,
            visual_conflict=0.0,
            timing_mismatch=0.0,
            verbosity=0.0,
            ambiguity=0.0,
            layout_instability=0.0,
            config=cfg,
        )
        self.assertLess(low_quality, high_quality)

    # 8. deterministic_ordering
    def test_deterministic_ordering(self):
        cfg = _make_cfg()
        kwargs = dict(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="single_hook_caption",
            event_type_label="likely_shot_like_action",
            config=cfg,
        )
        r1 = compute_caption_timing(**kwargs)
        r2 = compute_caption_timing(**kwargs)
        self.assertEqual(r1, r2)

    # 9. empty_input_safe
    def test_empty_input_safe(self):
        cfg = _make_cfg()
        plan = build_caption_generation_plan([], config=cfg)
        self.assertEqual(plan["events"], [])
        self.assertEqual(plan["summary"]["total_events"], 0)

    # 10. timing_fit_score_in_range
    def test_timing_fit_score_in_range(self):
        cfg = _make_cfg()
        modes = [
            "single_hook_caption",
            "two_stage_caption",
            "commentary_light_caption",
            "minimal_reaction_caption",
            "text_suppressed_for_visual_clarity",
        ]
        for mode in modes:
            result = compute_caption_timing(
                clip_start_sec=100.0,
                clip_end_sec=112.0,
                clip_peak_sec=106.0,
                caption_mode=mode,
                event_type_label="likely_shot_like_action",
                config=cfg,
            )
            tfs = result["timing_fit_score"]
            self.assertGreaterEqual(tfs, 0.0, f"mode={mode}")
            self.assertLessEqual(tfs, 1.0, f"mode={mode}")

    # 11. layout_confidence_in_range
    def test_layout_confidence_in_range(self):
        cfg = _make_cfg()
        regions = ["lower_third_center", "mid_safe_band", "text_not_recommended"]
        for region in regions:
            rc = _make_rc_event(
                text_region=region,
                layout_conf=0.50,
                sb_active=False,
            )
            layout = compute_caption_layout(rc, config=cfg)
            lc = layout["layout_confidence"]
            self.assertGreaterEqual(lc, 0.0, f"region={region}")
            self.assertLessEqual(lc, 1.0, f"region={region}")

    # 12. scoreboard_conflict_detected
    def test_scoreboard_conflict_detected(self):
        cfg = _make_cfg()
        rc = _make_rc_event(
            text_region="lower_third_center",
            layout_conf=0.80,
            sb_active=True,
            sb_bottom=0.85,  # scoreboard extends into text area
        )
        layout = compute_caption_layout(rc, config=cfg)
        self.assertTrue(layout["scoreboard_conflict"])

    # 13. suppressed_timing_plan
    def test_suppressed_timing_plan(self):
        cfg = _make_cfg()
        result = compute_caption_timing(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="text_suppressed_for_visual_clarity",
            event_type_label="unresolved_or_ambiguous_action",
            config=cfg,
        )
        self.assertIsNone(result["primary"])
        self.assertIsNone(result["secondary"])
        self.assertIsNone(result["commentary"])

    # 14. two_stage_disabled_when_config_off
    def test_two_stage_disabled_when_config_off(self):
        cfg = _make_cfg(caption_allow_two_stage_caption=False)
        result = compute_caption_timing(
            clip_start_sec=100.0,
            clip_end_sec=112.0,
            clip_peak_sec=106.0,
            caption_mode="two_stage_caption",
            event_type_label="likely_shot_like_action",
            config=cfg,
        )
        # When two_stage is disabled, the mode falls through to else branch
        self.assertIsNone(result["primary"])
        self.assertIsNone(result["secondary"])
        self.assertIsNone(result["commentary"])
        self.assertEqual(result["timing_fit_score"], 0.0)

    # 15. candidate_caption_support_summary_works
    def test_candidate_caption_support_summary_works(self):
        cfg = _make_cfg()
        pkg_event = _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0)
        rc_event = _make_rc_event(event_id="evt_000", text_region="lower_third_center",
                                 layout_conf=0.80, sb_active=False)
        full_plan = build_caption_generation_plan(
            [pkg_event],
            render_composition_summary={"events": [rc_event]},
            config=cfg,
        )
        cg_summary = summarize_caption_generation(full_plan)
        self.assertIn("total_events", cg_summary)
        self.assertIn("avg_caption_quality_score", cg_summary)
        self.assertIn("mode_distribution", cg_summary)
        self.assertGreaterEqual(cg_summary["total_events"], 1)

    # 16. artifact_writing
    def test_artifact_writing(self):
        cfg = _make_cfg()
        pkg_event = _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0)
        rc_event = _make_rc_event(event_id="evt_000", text_region="lower_third_center",
                                 layout_conf=0.80, sb_active=False)
        full_plan = build_caption_generation_plan(
            [pkg_event],
            render_composition_summary={"events": [rc_event]},
            config=cfg,
        )

        cg_summary = summarize_caption_generation(full_plan)

        candidates = [
            {
                "representative_candidate_key": "cand_000",
                "representative_candidate_label": "Shot Event",
                "final_score": 0.75,
            },
        ]

        candidate_support = summarize_candidate_caption_generation_support(
            candidates, cg_summary, config=cfg,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            summary_path = os.path.join(tmpdir, "caption_generation_summary.json")
            support_path = os.path.join(
                tmpdir, "candidate_caption_generation_support_summary.json"
            )

            with open(summary_path, "w") as f:
                json.dump(cg_summary, f, indent=2)
            with open(support_path, "w") as f:
                json.dump(candidate_support, f, indent=2)

            self.assertTrue(os.path.exists(summary_path))
            self.assertTrue(os.path.exists(support_path))

            with open(summary_path) as f:
                loaded_summary = json.load(f)
            with open(support_path) as f:
                loaded_support = json.load(f)

            self.assertIn("total_events", loaded_summary)
            self.assertIn("candidates", loaded_support)


if __name__ == "__main__":
    unittest.main()
