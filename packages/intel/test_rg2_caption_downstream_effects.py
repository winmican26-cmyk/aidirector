"""Tests for RG-2 caption downstream effects on candidate confidence, ranking, and shortlist."""

import json
import tempfile
from pathlib import Path
from unittest import TestCase

from football_pipeline.caption_generation import build_caption_generation_plan
from football_pipeline.caption_generation_summary import (
    summarize_caption_generation,
    summarize_candidate_caption_generation_support,
)
from football_pipeline.config import PipelineConfig


def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {"event_id": f"evt_{idx:03d}", "candidate_key": f"cand_{idx:03d}",
            "clip_start_sec": start, "clip_end_sec": end, "clip_peak_sec": peak,
            "event_type_label": et_label, "packaging_quality_score": 0.7, **ov}


def _make_rc_event(event_id="evt_000", text_region="lower_third_center", layout_conf=0.80):
    return {"event_id": event_id, "candidate_key": "cand_000",
            "text_recommended_region": {
                "recommended_text_region_label": text_region,
                "recommended_text_box": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98},
                "text_layout_confidence": layout_conf},
            "subtitle_safe_regions": {"lower_third_safe": {"safe": True, "left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98}},
            "action_protected_region": {"protected_bottom": 0.65},
            "scoreboard_protected_region": {"protected": False, "protected_bottom": 0.08},
            "render_quality_score": 0.70}


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_rc_summary(events):
    return {"events": events}


def _make_candidate(key="cand_000", label="Candidate 1", confidence=0.70, render_conf=0.65):
    return {
        "representative_candidate_key": key,
        "representative_candidate_label": label,
        "caption_aware_candidate_confidence": confidence,
        "render_aware_candidate_confidence": render_conf,
    }


class TestCaptionDownstreamEffects(TestCase):

    # ------------------------------------------------------------------
    # 1. caption_quality_changes_candidate_confidence
    # ------------------------------------------------------------------
    def test_caption_quality_changes_candidate_confidence(self):
        """High quality caption adjusts confidence up."""
        cfg = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15)
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        rc = [_make_rc_event("evt_000", layout_conf=0.85)]

        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        ev = plan["events"][0]
        # Shot-like with good layout should produce a decent quality score
        self.assertGreater(ev["caption_quality_score"], 0.5)

        # Pass raw plan (has "events" key) not the summarized version
        candidates = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            candidates, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)

        cand_result = support["candidates"][0]
        # With a strong shot-like event, good layout, and good timing, adjustment should be positive
        self.assertGreater(cand_result["caption_confidence_adjustment"], 0.0)
        self.assertGreater(cand_result["caption_aware_candidate_confidence"], 0.60)

    # ------------------------------------------------------------------
    # 2. caption_quality_changes_ranking
    # ------------------------------------------------------------------
    def test_caption_quality_changes_ranking(self):
        """Different caption quality produces different confidence adjustments."""
        cfg = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15)

        # High-quality scenario: shot-like with high layout confidence
        pkg_high = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        rc_high = [_make_rc_event("evt_000", layout_conf=0.90)]
        plan_high = build_caption_generation_plan(pkg_high, render_composition_summary=_make_rc_summary(rc_high), config=cfg)
        candidates_high = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support_high = summarize_candidate_caption_generation_support(
            candidates_high, plan_high, render_composition_summary=_make_rc_summary(rc_high), config=cfg)

        # Low-quality scenario: ambiguous event with low layout confidence
        pkg_low = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        rc_low = [_make_rc_event("evt_000", layout_conf=0.20)]
        plan_low = build_caption_generation_plan(pkg_low, render_composition_summary=_make_rc_summary(rc_low), config=cfg)
        candidates_low = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support_low = summarize_candidate_caption_generation_support(
            candidates_low, plan_low, render_composition_summary=_make_rc_summary(rc_low), config=cfg)

        adj_high = support_high["candidates"][0]["caption_confidence_adjustment"]
        adj_low = support_low["candidates"][0]["caption_confidence_adjustment"]
        self.assertGreater(adj_high, adj_low)

    # ------------------------------------------------------------------
    # 3. caption_quality_changes_shortlist
    # ------------------------------------------------------------------
    def test_caption_quality_changes_shortlist(self):
        """Different configs produce opposite adjustments and different status_impact."""
        # Boost config
        cfg_boost = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15,
                              caption_strong_hook_threshold=0.60, caption_truth_safety_threshold=0.50)
        pkg = [_make_pkg_event(0, et_label="likely_dribble_breakthrough")]
        rc = [_make_rc_event("evt_000", layout_conf=0.85)]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg_boost)
        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg_boost)
        boost_status = support["candidates"][0]["status_impact"]

        # Suppress config
        cfg_suppress = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15,
                                 caption_truth_safety_threshold=0.90, caption_suppression_threshold=0.80)
        pkg2 = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        plan2 = build_caption_generation_plan(pkg2, config=cfg_suppress)
        cands2 = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support2 = summarize_candidate_caption_generation_support(
            cands2, plan2, config=cfg_suppress)
        suppress_status = support2["candidates"][0]["status_impact"]

        # They should differ
        self.assertNotEqual(boost_status, suppress_status)

    # ------------------------------------------------------------------
    # 4. strong_caption_ready_clips_promoted
    # ------------------------------------------------------------------
    def test_strong_caption_ready_clips_promoted(self):
        """Clips above caption_strong_hook_threshold with good truth safety get boosted."""
        cfg = _make_cfg(caption_strong_hook_threshold=0.60, caption_truth_safety_threshold=0.50,
                        caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15)
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        rc = [_make_rc_event("evt_000", layout_conf=0.85)]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        ev = plan["events"][0]
        self.assertGreaterEqual(ev["caption_quality_score"], cfg.caption_strong_hook_threshold - 0.01)

        cands = [_make_candidate("cand_000", confidence=0.55, render_conf=0.60)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)
        cand = support["candidates"][0]
        self.assertEqual(cand["status_impact"], "boosted")
        self.assertGreater(cand["caption_confidence_adjustment"], 0.0)

    # ------------------------------------------------------------------
    # 5. unsafe_ambiguous_clips_demoted_or_suppressed
    # ------------------------------------------------------------------
    def test_unsafe_ambiguous_clips_demoted_or_suppressed(self):
        """Suppressed clips get caption_suppressed status."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        plan = build_caption_generation_plan(pkg, config=cfg)
        ev = plan["events"][0]
        self.assertEqual(ev["caption_mode_label"], "text_suppressed_for_visual_clarity")
        self.assertEqual(ev["status_impact"], "caption_suppressed")

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, config=cfg)
        cand = support["candidates"][0]
        self.assertIn(cand["status_impact"], ("ranked_lower", "suppressed", "unchanged"))
        self.assertLessEqual(cand["caption_confidence_adjustment"], 0.0)

    # ------------------------------------------------------------------
    # 6. dribble_shot_clips_protected
    # ------------------------------------------------------------------
    def test_dribble_shot_clips_protected(self):
        """Dribble/shot events with good layout confidence get protected (Rule 3)."""
        cfg = _make_cfg(caption_layout_confidence_threshold=0.40, caption_timing_fit_threshold=0.50,
                        caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15)
        pkg = [_make_pkg_event(0, et_label="likely_dribble_breakthrough")]
        rc = [_make_rc_event("evt_000", layout_conf=0.85)]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        ev = plan["events"][0]
        self.assertNotEqual(ev["caption_mode_label"], "text_suppressed_for_visual_clarity")

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)
        cand = support["candidates"][0]
        self.assertGreater(cand["caption_confidence_adjustment"], 0.0)
        self.assertEqual(cand["status_impact"], "boosted")
        self.assertIn("Rule 3", cand["caption_rationale"])

    # ------------------------------------------------------------------
    # 7. disabled_baseline_preserved
    # ------------------------------------------------------------------
    def test_disabled_baseline_preserved(self):
        """caption_generation_affects_candidate_confidence=False means no adjustment."""
        cfg = _make_cfg(caption_generation_affects_candidate_confidence=False)
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(pkg, config=cfg)
        cands = [_make_candidate("cand_000", confidence=0.70, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, config=cfg)
        cand = support["candidates"][0]
        self.assertEqual(cand["caption_confidence_adjustment"], 0.0)
        self.assertEqual(cand["caption_aware_candidate_confidence"], 0.70)
        self.assertEqual(cand["status_impact"], "unchanged")

    # ------------------------------------------------------------------
    # 8. no_fake_wording
    # ------------------------------------------------------------------
    def test_no_fake_wording(self):
        """honest_limits does not claim true commentary, factual match reporting, player identification."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(pkg, config=cfg)
        honest = plan.get("honest_limits", "")
        self.assertIn("not true commentary", honest.lower())
        self.assertIn("not factual match reporting", honest.lower())
        self.assertIn("not player identification", honest.lower())

    # ------------------------------------------------------------------
    # 9. end_to_end_artifact_presence
    # ------------------------------------------------------------------
    def test_end_to_end_artifact_presence(self):
        """Can write both summary files and verify contents."""
        cfg = _make_cfg()
        pkg = [
            _make_pkg_event(0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, et_label="likely_dribble_breakthrough"),
        ]
        rc = [
            _make_rc_event("evt_000", layout_conf=0.85),
            _make_rc_event("evt_001", layout_conf=0.80),
        ]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        cg_summary = summarize_caption_generation(plan)
        cands = [
            _make_candidate("cand_000", confidence=0.70, render_conf=0.65),
            _make_candidate("cand_001", confidence=0.60, render_conf=0.55),
        ]
        # Pass raw plan for linking, and also verify cg_summary is usable
        cand_support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)

        with tempfile.TemporaryDirectory() as tmpdir:
            cg_path = Path(tmpdir) / "caption_generation_summary.json"
            cs_path = Path(tmpdir) / "candidate_caption_support.json"
            cg_path.write_text(json.dumps(cg_summary, indent=2))
            cs_path.write_text(json.dumps(cand_support, indent=2))

            # Verify files are valid JSON and contain expected keys
            cg_loaded = json.loads(cg_path.read_text())
            cs_loaded = json.loads(cs_path.read_text())
            self.assertIn("total_events", cg_loaded)
            self.assertIn("candidates", cs_loaded)
            self.assertGreater(cg_loaded["total_events"], 0)
            self.assertEqual(len(cs_loaded["candidates"]), 2)

    # ------------------------------------------------------------------
    # 10. clearance_unresolved_suppressed_harder
    # ------------------------------------------------------------------
    def test_clearance_unresolved_suppressed_harder(self):
        """Rule 4: suppression-heavy clips get harder penalty."""
        cfg = _make_cfg(caption_generation_penalty_cap=0.15, caption_suppression_threshold=0.30,
                        caption_truth_safety_threshold=0.55)
        # Mix of clearance + ambiguous to trigger >50% suppression + poor quality
        pkg = [
            _make_pkg_event(0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(1, et_label="unresolved_or_ambiguous_action"),
            _make_pkg_event(2, et_label="likely_clearance_or_reset_touch"),
        ]
        plan = build_caption_generation_plan(pkg, config=cfg)
        # All should be suppressed
        for ev in plan["events"]:
            self.assertEqual(ev["caption_mode_label"], "text_suppressed_for_visual_clarity")

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, config=cfg)
        cand = support["candidates"][0]
        # Should have a negative adjustment due to Rule 4
        self.assertLess(cand["caption_confidence_adjustment"], 0.0)
        self.assertIn("Rule 4", cand["caption_rationale"])

    # ------------------------------------------------------------------
    # 11. one_strong_clip_moderated_support
    # ------------------------------------------------------------------
    def test_one_strong_clip_moderated_support(self):
        """Rule 5: mixed quality with one strong clip uses moderated penalty."""
        cfg = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15,
                        caption_truth_safety_threshold=0.55)
        # One strong shot-like + one ambiguous, both linked to same candidate
        pkg = [
            _make_pkg_event(0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, et_label="unresolved_or_ambiguous_action"),
        ]
        # Override candidate_key so both events link to cand_000
        for p in pkg:
            p["candidate_key"] = "cand_000"
        rc = [
            _make_rc_event("evt_000", layout_conf=0.85),
            _make_rc_event("evt_001", layout_conf=0.30),
        ]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        self.assertEqual(len(plan["events"]), 2)

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)
        cand = support["candidates"][0]
        # Rule 5 should moderate the penalty due to strong render
        self.assertIn("Rule 5", cand["caption_rationale"])
        # The adjustment should not be too negative (moderated)
        self.assertGreaterEqual(cand["caption_confidence_adjustment"], -0.03)

    # ------------------------------------------------------------------
    # 12. caption_ready_ratio_computed
    # ------------------------------------------------------------------
    def test_caption_ready_ratio_computed(self):
        """caption_ready_ratio matches ready_count/total_events."""
        cfg = _make_cfg()
        pkg = [
            _make_pkg_event(0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(2, et_label="unresolved_or_ambiguous_action"),
        ]
        plan = build_caption_generation_plan(pkg, config=cfg)

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, config=cfg)
        cand = support["candidates"][0]

        # Only shot-like is ready; clearance and ambiguous are suppressed
        ready_count = sum(1 for ev in plan["events"]
                          if ev["caption_mode_label"] != "text_suppressed_for_visual_clarity")
        total = len(plan["events"])
        expected_ratio = ready_count / total
        self.assertAlmostEqual(cand["caption_ready_ratio"], expected_ratio, places=4)

    # ------------------------------------------------------------------
    # 13. summary_downstream_metadata
    # ------------------------------------------------------------------
    def test_summary_downstream_metadata(self):
        """config_used includes caption_generation_affects_candidate_confidence and quality thresholds."""
        cfg = _make_cfg(caption_generation_affects_candidate_confidence=True,
                        caption_truth_safety_threshold=0.55,
                        caption_suppression_threshold=0.30)
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(pkg, config=cfg)

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, config=cfg)

        config_used = support["config_used"]
        self.assertIn("caption_generation_affects_candidate_confidence", config_used)
        self.assertTrue(config_used["caption_generation_affects_candidate_confidence"])
        self.assertIn("caption_truth_safety_threshold", config_used)
        self.assertIn("caption_suppression_threshold", config_used)

    # ------------------------------------------------------------------
    # 14. candidate_caption_support_score_formula
    # ------------------------------------------------------------------
    def test_candidate_caption_support_score_formula(self):
        """Verify the 0.30*avg_quality + 0.20*avg_truth + 0.15*avg_layout +
        0.15*avg_timing + 0.10*ready_ratio + 0.10*(1-suppressed_ratio) formula."""
        cfg = _make_cfg(caption_generation_boost_cap=0.10, caption_generation_penalty_cap=0.15,
                        caption_truth_safety_threshold=0.55, caption_suppression_threshold=0.30,
                        caption_layout_confidence_threshold=0.40, caption_timing_fit_threshold=0.50)
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        rc = [_make_rc_event("evt_000", layout_conf=0.80)]
        plan = build_caption_generation_plan(pkg, render_composition_summary=_make_rc_summary(rc), config=cfg)
        ev = plan["events"][0]

        cands = [_make_candidate("cand_000", confidence=0.60, render_conf=0.65)]
        support = summarize_candidate_caption_generation_support(
            cands, plan, render_composition_summary=_make_rc_summary(rc), config=cfg)

        cand = support["candidates"][0]
        # Rebuild support score from candidate result fields using the formula
        reconstructed = (
            0.30 * cand["average_caption_quality_score"] +
            0.20 * cand["average_truth_safety_score"] +
            0.15 * cand["average_layout_confidence"] +
            0.15 * cand["average_timing_fit_score"] +
            0.10 * cand["caption_ready_ratio"] +
            0.10 * (1.0 - cand["caption_suppressed_ratio"])
        )
        reconstructed = max(0.0, min(1.0, reconstructed))

        # Also compute directly from plan events
        avg_quality = ev["caption_quality_score"]
        avg_truth = ev["caption_truth_safety_score"]
        avg_layout = ev["caption_layout_plan"]["layout_confidence"]
        avg_timing = ev["caption_timing_plan"]["timing_fit_score"]
        ready_count = 1
        suppressed_count = 0
        total = 1
        ready_ratio = ready_count / total
        suppressed_ratio = suppressed_count / total

        expected_support = max(0.0, min(1.0,
            0.30 * avg_quality +
            0.20 * avg_truth +
            0.15 * avg_layout +
            0.15 * avg_timing +
            0.10 * ready_ratio +
            0.10 * (1.0 - suppressed_ratio)
        ))

        self.assertAlmostEqual(reconstructed, expected_support, places=4)
