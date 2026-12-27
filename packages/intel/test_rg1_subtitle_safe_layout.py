"""RG-1 Subtitle-Safe Layout Tests

Covers:
- football_pipeline.render_composition — main module
- football_pipeline.render_composition_summary — summary module
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from football_pipeline.render_composition import (
    build_render_composition_plan,
    _compute_subtitle_safe_regions,
    _check_lower_third_overlaps_action,
    _compute_text_recommended_region,
    _compute_unstable_text_region_penalty,
    _compute_action_protected_region,
    _select_composition_strategy,
    _get_composition_profile,
    _build_frame_composition_guidance,
    _build_fallback_frame_composition,
    _clamp,
    _safe_mean,
)
from football_pipeline.render_composition_summary import (
    summarize_render_composition,
    summarize_candidate_render_composition_support,
)
from football_pipeline.config import PipelineConfig
from football_pipeline import io as pipeline_io


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {
        "event_id": f"evt_{idx:03d}", "candidate_key": f"cand_{idx:03d}",
        "clip_start_sec": start, "clip_end_sec": end, "clip_peak_sec": peak,
        "event_type_label": et_label, "packaging_quality_score": 0.7, **ov,
    }


def _make_fc(frame_idx, anchor_x=0.5, anchor_y=0.5, crop_bottom=1.0, confidence=0.7):
    return {
        "frame_index": frame_idx, "time_sec": 100.0 + frame_idx * 0.5,
        "crop_center_x": 0.5, "crop_center_y": 0.5,
        "crop_width": 0.56, "crop_height": 1.0,
        "action_anchor_x": anchor_x, "action_anchor_y": anchor_y,
        "crop_bottom": crop_bottom,
        "anchor_source_type": "observed_ball", "ball_observed": True,
        "anchor_reliability": confidence, "crop_confidence": confidence,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _make_sc_event(event_id="evt_000", crop_strategy="ball_locked_attack_crop", frame_guidance=None):
    if frame_guidance is None:
        frame_guidance = [
            {"frame_index": i, "time_sec": 100.0 + i * 0.5,
             "crop_center_x": 0.5, "crop_center_y": 0.5,
             "crop_width": 0.56, "crop_height": 1.0,
             "action_anchor_x": 0.5, "action_anchor_y": 0.5,
             "anchor_source_type": "observed_ball", "ball_observed": True,
             "ball_interpolated": False, "ball_carried_forward": False,
             "anchor_reliability": 0.75, "crop_confidence": 0.75}
            for i in range(20)
        ]
    return {
        "event_id": event_id, "candidate_key": "cand_000",
        "clip_start_sec": 100.0, "clip_end_sec": 110.0,
        "crop_strategy_label": crop_strategy,
        "frame_crop_guidance": frame_guidance,
        "framing_quality_score": 0.70,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestSubtitleSafeLayout:

    # 1. lower_third_safe_layout_works
    def test_01_lower_third_safe_layout_works(self):
        """Subtitle safe regions includes valid lower_third_safe."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        sr = ev["subtitle_safe_regions"]
        assert "lower_third_safe" in sr
        lt = sr["lower_third_safe"]
        assert lt["top"] < lt["bottom"]
        assert lt["left"] >= 0.0
        assert lt["right"] <= 1.0
        # Default: lower-third should be safe when action is centered
        assert lt["safe"] is True

    # 2. mid_safe_band_fallback_works
    def test_02_mid_safe_band_fallback_works(self):
        """When lower-third overlaps action, mid_safe_band is primary."""
        cfg = _make_cfg()
        # Build frame_composition dicts with action_anchor_x/y in the lower third
        frames = [
            {
                "frame_index": i, "time_sec": 100.0 + i * 0.5,
                "crop_left": 0.2, "crop_top": 0.0, "crop_right": 0.8, "crop_bottom": 1.0,
                "action_anchor_x": 0.5, "action_anchor_y": 0.88,
                "action_region": {"center_x": 0.5, "center_y": 0.88},
                "subtitle_safe_region": {"top": 0.80, "bottom": 0.98},
                "scoreboard_region": {"active": False},
                "text_avoidance_regions": [],
                "composition_center_x": 0.5, "composition_center_y": 0.5,
                "frame_render_confidence": 0.75, "frame_composition_flags": [],
            }
            for i in range(20)
        ]
        sr = _compute_subtitle_safe_regions(frames, cfg)
        # When lower-third overlaps action, mid_safe_band becomes primary
        assert sr["primary_text_region"] == "mid_safe_band"
        assert "mid_safe_band" in sr
        mid = sr["mid_safe_band"]
        assert mid["top"] < mid["bottom"]

    # 3. text_not_recommended_path_works
    def test_03_text_not_recommended_path_works(self):
        """When no safe region exists, text_not_recommended is returned."""
        cfg = _make_cfg(render_min_text_confidence_threshold=0.95)
        pkg = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        sc = {"events": [_make_sc_event()]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        text_region = ev["text_recommended_region"]
        assert text_region["recommended_text_region_label"] == "text_not_recommended"
        assert text_region["text_layout_confidence"] < 0.95

    # 4. unstable_text_region_penalized
    def test_04_unstable_text_region_penalized(self):
        """When text space varies too much frame-to-frame, penalty > 0."""
        # Use a lower threshold so the penalty can actually fire
        # (max population std for values in [0,1] is 0.5)
        cfg = _make_cfg(render_text_stability_threshold=0.20)
        # Bimodal crop_bottom: half near 0, half near 1 => high text space variance
        unstable_frames = [
            _make_fc(i, anchor_x=0.5, anchor_y=0.5,
                     crop_bottom=0.10 if i < 5 else 0.90, confidence=0.7)
            for i in range(10)
        ]
        penalty = _compute_unstable_text_region_penalty(unstable_frames, cfg)
        assert penalty > 0

        # Stable crop_bottom: all the same => no penalty
        stable_frames = [
            _make_fc(i, anchor_x=0.5, anchor_y=0.5, crop_bottom=0.80, confidence=0.7)
            for i in range(10)
        ]
        penalty_stable = _compute_unstable_text_region_penalty(stable_frames, cfg)
        assert penalty_stable == 0.0

    # 5. dribble_lane_protection_works
    def test_05_dribble_lane_protection_works(self):
        """Dribble event type gets dribble_lane_preserving_composition strategy."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0, et_label="likely_dribble_breakthrough")]
        sc = {"events": [_make_sc_event(crop_strategy="dribble_carry_crop")]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        assert ev["composition_strategy_label"] == "dribble_lane_preserving_composition"

    # 6. scramble_safe_compact_layout_works
    def test_06_scramble_safe_compact_layout_works(self):
        """Scramble event gets scramble_safe_compact_composition."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0, et_label="likely_scramble_box_action")]
        sc = {"events": [_make_sc_event(crop_strategy="scramble_reactive_crop")]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        assert ev["composition_strategy_label"] == "scramble_safe_compact_composition"

    # 7. replay_safe_static_layout_works
    def test_07_replay_safe_static_layout_works(self):
        """Replay resilient crop triggers replay_safe_static_composition."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        sc = {"events": [_make_sc_event(crop_strategy="replay_resilient_crop")]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        assert ev["composition_strategy_label"] == "replay_safe_static_composition"

    # 8. deterministic_ordering
    def test_08_deterministic_ordering(self):
        """Same input produces same output twice."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        result1 = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        result2 = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        assert result1["events"][0]["composition_strategy_label"] == result2["events"][0]["composition_strategy_label"]
        assert result1["events"][0]["render_quality_score"] == result2["events"][0]["render_quality_score"]
        assert result1["summary"]["total_events"] == result2["summary"]["total_events"]
        assert result1["events"][0]["subtitle_safe_regions"] == result2["events"][0]["subtitle_safe_regions"]

    # 9. empty_input_safe
    def test_09_empty_input_safe(self):
        """Empty frame composition returns safe defaults."""
        cfg = _make_cfg()
        sr = _compute_subtitle_safe_regions([], cfg)
        assert "lower_third_safe" in sr
        assert "mid_safe_band" in sr
        assert "unsafe_for_text" in sr
        lt = sr["lower_third_safe"]
        assert lt["top"] == 0.80
        assert lt["bottom"] == 0.98

    # 10. action_protection_region_computed
    def test_10_action_protection_region_computed(self):
        """action_protected_region has valid bounds."""
        cfg = _make_cfg()
        frames = [_make_fc(i, anchor_x=0.45 + i * 0.005, anchor_y=0.50 + i * 0.003) for i in range(10)]
        region = _compute_action_protected_region(frames, cfg)
        assert "center_x" in region
        assert "center_y" in region
        assert "margin_x" in region
        assert "margin_y" in region
        assert "protected" in region
        assert region["protected"] is True
        assert 0.0 <= region["center_x"] <= 1.0
        assert 0.0 <= region["center_y"] <= 1.0
        assert "protected_left" in region
        assert "protected_right" in region
        assert "protected_top" in region
        assert "protected_bottom" in region

    # 11. scoreboard_protection_active_when_scoreboard_present
    def test_11_scoreboard_protection_active_when_scoreboard_present(self):
        """Scoreboard region marked active when sb_score high."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        sb = {"events": [{
            "event_id": "evt_000",
            "scoreboard_state_confirmation_score": 0.8,
            "scoreboard_visibility_signal": 0.7,
            "scoreboard_stability_signal": 0.9,
        }]}
        result = build_render_composition_plan(
            pkg, smart_crop_framing_summary=sc, scoreboard_state_summary=sb, config=cfg)
        ev = result["events"][0]
        sb_region = ev["scoreboard_protected_region"]
        assert sb_region["scoreboard_active"] is True
        assert sb_region["protected"] is True
        assert sb_region["protected_bottom"] > 0.0

    # 12. scoreboard_protection_inactive_when_no_scoreboard
    def test_12_scoreboard_protection_inactive_when_no_scoreboard(self):
        """Scoreboard region not active when sb_score low."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        # No scoreboard data
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        sb_region = ev["scoreboard_protected_region"]
        assert sb_region["scoreboard_active"] is False
        assert sb_region["protected"] is False

    # 13. composition_balance_rewards_centered_action
    def test_13_composition_balance_rewards_centered_action(self):
        """Centered action gets higher balance score."""
        from football_pipeline.render_composition import _compute_composition_balance_score
        cfg = _make_cfg()
        centered_frames = [
            {"action_anchor_x": 0.5, "action_anchor_y": 0.5, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        edge_frames = [
            {"action_anchor_x": 0.02, "action_anchor_y": 0.98, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        centered_score = _compute_composition_balance_score(centered_frames, cfg)
        edge_score = _compute_composition_balance_score(edge_frames, cfg)
        assert centered_score > edge_score

    # 14. render_stability_rewards_consistent_centers
    def test_14_render_stability_rewards_consistent_centers(self):
        """Consistent centers get higher stability."""
        from football_pipeline.render_composition import _compute_render_stability_score
        stable_frames = [
            {"composition_center_x": 0.5, "composition_center_y": 0.5, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        jitter_frames = [
            {"composition_center_x": 0.2 + (i % 3) * 0.3,
             "composition_center_y": 0.3 + (i % 4) * 0.15,
             "frame_render_confidence": 0.8}
            for i in range(10)
        ]
        stable_score = _compute_render_stability_score(stable_frames)
        jitter_score = _compute_render_stability_score(jitter_frames)
        assert stable_score > jitter_score

    # 15. candidate_render_support_summary_works
    def test_15_candidate_render_support_summary_works(self):
        """summarize_candidate_render_composition_support produces valid output."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        rc_result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)

        rc_summary = summarize_render_composition(rc_result)
        assert rc_summary["total_events"] == 1
        assert "avg_render_quality_score" in rc_summary
        assert "strategy_distribution" in rc_summary

        # Candidate-level summary
        candidates = [{"representative_candidate_key": "cand_000", "final_score": 0.7}]
        candidate_summary = summarize_candidate_render_composition_support(
            candidates, rc_result, config=cfg)
        assert "candidates" in candidate_summary
        assert "summary" in candidate_summary
        assert candidate_summary["summary"]["total_candidates"] == 1
        cand = candidate_summary["candidates"][0]
        assert "average_render_quality_score" in cand
        assert "status_impact" in cand
        assert "render_rationale" in cand

    # 16. artifact_writing
    def test_16_artifact_writing(self):
        """Can write via io.py writer functions."""
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "render_composition_summary.json"
            pipeline_io.write_render_composition_summary(str(out_path), result)
            assert out_path.exists()
            written = json.loads(out_path.read_text(encoding="utf-8"))
            assert "events" in written
            assert "summary" in written
            assert written["summary"]["total_events"] == 1


# ---------------------------------------------------------------------------
# Additional unit tests for internal functions
# ---------------------------------------------------------------------------

class TestSubtitleSafeLayoutInternals:

    def test_clamp_bounds(self):
        assert _clamp(-0.1) == 0.0
        assert _clamp(1.1) == 1.0
        assert _clamp(0.5) == 0.5

    def test_safe_mean_empty_and_single(self):
        assert _safe_mean([]) == 0.0
        assert _safe_mean([0.42]) == 0.42

    def test_safe_mean_multiple(self):
        assert _safe_mean([0.2, 0.4, 0.6]) == pytest.approx(0.4)

    def test_get_composition_profile_known_and_unknown(self):
        prof = _get_composition_profile("likely_dribble_breakthrough")
        assert prof["strategy"] == "dribble_lane_preserving_composition"
        default = _get_composition_profile("unknown_event_xyz")
        assert default["strategy"] == "fallback_safe_composition"

    def test_select_composition_strategy_replay(self):
        cfg = _make_cfg()
        strategy = _select_composition_strategy(
            "likely_shot_like_action", "replay_resilient_crop", {},
            _get_composition_profile("likely_shot_like_action"), cfg)
        assert strategy == "replay_safe_static_composition"

    def test_select_composition_strategy_scoreboard(self):
        cfg = _make_cfg()
        sb_ctx = {"scoreboard_state_confirmation_score": 0.8, "scoreboard_visibility_signal": 0.7}
        strategy = _select_composition_strategy(
            "likely_shot_like_action", "ball_locked_attack_crop", sb_ctx,
            _get_composition_profile("likely_shot_like_action"), cfg)
        assert strategy == "scoreboard_protected_upper_band_composition"

    def test_select_composition_strategy_dribble(self):
        cfg = _make_cfg()
        strategy = _select_composition_strategy(
            "likely_dribble_breakthrough", "dribble_carry_crop", {},
            _get_composition_profile("likely_dribble_breakthrough"), cfg)
        assert strategy == "dribble_lane_preserving_composition"

    def test_select_composition_strategy_scramble(self):
        cfg = _make_cfg()
        strategy = _select_composition_strategy(
            "likely_scramble_box_action", "scramble_reactive_crop", {},
            _get_composition_profile("likely_scramble_box_action"), cfg)
        assert strategy == "scramble_safe_compact_composition"

    def test_fallback_frame_composition_produces_frames(self):
        cfg = _make_cfg()
        frames = _build_fallback_frame_composition(100.0, 102.0, cfg)
        assert len(frames) > 0
        assert frames[0]["composition_center_x"] == 0.5
        assert frames[0]["composition_center_y"] == 0.5
        assert "fallback_layout" in frames[0]["frame_composition_flags"]

    def test_check_lower_third_no_overlap(self):
        cfg = _make_cfg()
        frames = [{"action_anchor_x": 0.5, "action_anchor_y": 0.40} for _ in range(10)]
        overlaps = _check_lower_third_overlaps_action(frames, 0.80, 0.98, cfg)
        assert overlaps is False

    def test_check_lower_third_with_overlap(self):
        cfg = _make_cfg()
        frames = [{"action_anchor_x": 0.5, "action_anchor_y": 0.88} for _ in range(10)]
        overlaps = _check_lower_third_overlaps_action(frames, 0.80, 0.98, cfg)
        assert overlaps is True

    def test_compute_text_recommended_empty_frames(self):
        cfg = _make_cfg()
        subtitle_safe = {
            "lower_third_safe": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98, "safe": True},
            "mid_safe_band": {"left": 0.05, "right": 0.95, "top": 0.60, "bottom": 0.75, "safe": True},
            "unsafe_for_text": [],
        }
        action_protected = {"protected_bottom": 0.65}
        result = _compute_text_recommended_region(
            [], subtitle_safe, action_protected,
            "likely_shot_like_action",
            _get_composition_profile("likely_shot_like_action"), cfg)
        assert result["recommended_text_region_label"] == "text_not_recommended"
        assert result["text_layout_confidence"] == 0.0

    def test_summarize_render_composition_structure(self):
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0), _make_pkg_event(1)]
        sc = {"events": [_make_sc_event(), _make_sc_event(event_id="evt_001")]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        summary = summarize_render_composition(result)
        assert summary["total_events"] == 2
        assert "top_events" in summary
        assert "blockers" in summary
        assert "honest_limits" in summary
        assert len(summary["top_events"]) <= 10
