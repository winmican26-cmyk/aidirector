import json
import tempfile
from pathlib import Path

import pytest

from football_pipeline.render_composition import (
    build_render_composition_plan,
    _compute_subtitle_safe_regions,
    _compute_action_protected_region,
    _compute_scoreboard_protected_region,
    _compute_composition_balance_score,
    _compute_render_stability_score,
    _compute_subtitle_overlap_penalty,
    _compute_scoreboard_overlap_penalty,
    _compute_edge_crowding_penalty,
    _compute_unstable_text_region_penalty,
    _compute_focal_conflict_penalty,
    _compute_low_render_confidence_penalty,
    _compute_render_quality_score,
    _select_composition_strategy,
    _get_composition_profile,
    _clamp,
    _safe_mean,
    COMPOSITION_STRATEGIES,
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


def _make_sc_event(event_id="evt_000", crop_strategy="ball_locked_attack_crop", frame_guidance=None):
    if frame_guidance is None:
        frame_guidance = [
            {"frame_index": i, "time_sec": 100.0 + i * 0.5, "crop_center_x": 0.5, "crop_center_y": 0.5,
             "crop_width": 0.56, "crop_height": 1.0, "action_anchor_x": 0.5, "action_anchor_y": 0.5,
             "anchor_source_type": "observed_ball", "ball_observed": True, "ball_interpolated": False,
             "ball_carried_forward": False, "anchor_reliability": 0.75, "crop_confidence": 0.75}
            for i in range(20)
        ]
    return {
        "event_id": event_id, "candidate_key": "cand_000",
        "clip_start_sec": 100.0, "clip_end_sec": 110.0,
        "crop_strategy_label": crop_strategy,
        "frame_crop_guidance": frame_guidance,
        "framing_quality_score": 0.70,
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

class TestRenderComposition:

    # 1. deterministic_composition_output
    def test_01_deterministic_composition_output(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result1 = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        result2 = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        assert result1["events"][0]["composition_strategy_label"] == result2["events"][0]["composition_strategy_label"]
        assert result1["events"][0]["render_quality_score"] == result2["events"][0]["render_quality_score"]
        assert result1["summary"]["total_events"] == result2["summary"]["total_events"]

    # 2. subtitle_safe_region_generation
    def test_02_subtitle_safe_region_generation(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        sr = ev["subtitle_safe_regions"]
        assert "lower_third_safe" in sr
        assert "mid_safe_band" in sr
        assert "unsafe_for_text" in sr
        assert isinstance(sr["unsafe_for_text"], list)

    # 3. action_protected_region_generation
    def test_03_action_protected_region_generation(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        apr = ev["action_protected_region"]
        assert "center_x" in apr
        assert "center_y" in apr
        assert "margin" in apr or ("margin_x" in apr and "margin_y" in apr)
        assert "protected" in apr
        assert apr["protected"] is True

    # 4. scoreboard_protected_region_generation
    def test_04_scoreboard_protected_region_generation(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        sb = {"events": [{
            "event_id": "evt_000",
            "scoreboard_state_confirmation_score": 0.8,
            "scoreboard_visibility_signal": 0.7,
            "scoreboard_stability_signal": 0.9,
        }]}
        cfg = _make_cfg()
        result = build_render_composition_plan(
            pkg, smart_crop_framing_summary=sc, scoreboard_state_summary=sb, config=cfg)
        ev = result["events"][0]
        spr = ev["scoreboard_protected_region"]
        assert "protected_top" in spr
        assert "protected_bottom" in spr
        assert "scoreboard_active" in spr

    # 5. all_strategy_labels_reachable
    def test_05_all_strategy_labels_reachable(self):
        cfg = _make_cfg()
        strategies_seen = set()

        # replay_safe_static_composition via replay_resilient_crop
        pkg = [_make_pkg_event(0, et_label="likely_shot_like_action")]
        sc = {"events": [_make_sc_event(crop_strategy="replay_resilient_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # scoreboard_protected_upper_band_composition via high scoreboard
        pkg = [_make_pkg_event(1, et_label="likely_shot_like_action")]
        sc = {"events": [_make_sc_event(event_id="evt_001", crop_strategy="ball_locked_attack_crop")]}
        sb = {"events": [{
            "event_id": "evt_001",
            "scoreboard_state_confirmation_score": 0.8,
            "scoreboard_visibility_signal": 0.7,
        }]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, scoreboard_state_summary=sb, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # scramble_safe_compact_composition via scramble_reactive_crop
        pkg = [_make_pkg_event(2, et_label="likely_scramble_box_action")]
        sc = {"events": [_make_sc_event(event_id="evt_002", crop_strategy="scramble_reactive_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # dribble_lane_preserving_composition via dribble_carry_crop
        pkg = [_make_pkg_event(3, et_label="likely_dribble_breakthrough")]
        sc = {"events": [_make_sc_event(event_id="evt_003", crop_strategy="dribble_carry_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # shot_aftermath_centered_composition via shot_aftermath_crop
        pkg = [_make_pkg_event(4, et_label="likely_save_like_aftermath")]
        sc = {"events": [_make_sc_event(event_id="evt_004", crop_strategy="shot_aftermath_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # fallback_safe_composition via fallback_stable_crop
        pkg = [_make_pkg_event(5, et_label="likely_clearance_or_reset_touch")]
        sc = {"events": [_make_sc_event(event_id="evt_005", crop_strategy="fallback_stable_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # balanced_action_first_composition via event type profile default
        pkg = [_make_pkg_event(6, et_label="likely_shot_like_action")]
        sc = {"events": [_make_sc_event(event_id="evt_006", crop_strategy="ball_locked_attack_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        # subtitle_safe_lower_band_composition via event type profile
        pkg = [_make_pkg_event(7, et_label="likely_cross_like_delivery")]
        sc = {"events": [_make_sc_event(event_id="evt_007", crop_strategy="ball_locked_attack_crop")]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        strategies_seen.add(r["events"][0]["composition_strategy_label"])

        for strat in COMPOSITION_STRATEGIES:
            assert strat in strategies_seen, f"Strategy {strat} was never produced"

    # 6. text_recommendation_labels_reachable
    def test_06_text_recommendation_labels_reachable(self):
        cfg = _make_cfg()
        # Normal scenario: should produce a text region like lower_third_center or mid_safe_band
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        r = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        normal_label = r["events"][0]["text_recommended_region"]["recommended_text_region_label"]

        # Unresolved/ambiguous: should produce more cautious label
        pkg2 = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        sc2 = {"events": [_make_sc_event()]}
        r2 = build_render_composition_plan(pkg2, smart_crop_framing_summary=sc2, config=cfg)
        ambiguous_label = r2["events"][0]["text_recommended_region"]["recommended_text_region_label"]

        assert normal_label != ambiguous_label or "lower" in normal_label

    # 7. edge_crowding_penalty_works
    def test_07_edge_crowding_penalty_works(self):
        cfg = _make_cfg()
        # Action in center — no penalty
        center_frames = [
            {"action_anchor_x": 0.5, "action_anchor_y": 0.5, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        penalty_center = _compute_edge_crowding_penalty(center_frames, cfg)

        # Action at edges — higher penalty
        edge_frames = [
            {"action_anchor_x": 0.02, "action_anchor_y": 0.5, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        penalty_edge = _compute_edge_crowding_penalty(edge_frames, cfg)

        assert penalty_edge > penalty_center

    # 8. subtitle_overlap_penalty_works
    def test_08_subtitle_overlap_penalty_works(self):
        cfg = _make_cfg()
        subtitle_safe = {
            "lower_third_safe": {"top": 0.80, "bottom": 0.98, "safe": False},
        }
        # Action anchor deep in lower third — should trigger penalty
        action_protected = {"protected_bottom": 0.85}
        frames = [{"action_anchor_x": 0.5, "action_anchor_y": 0.87} for _ in range(5)]

        penalty = _compute_subtitle_overlap_penalty(frames, subtitle_safe, action_protected, cfg)
        assert penalty > 0

    # 9. scoreboard_overlap_penalty_works
    def test_09_scoreboard_overlap_penalty_works(self):
        cfg = _make_cfg()
        # Scoreboard active with bottom at 0.12
        scoreboard_protected = {"protected": True, "protected_bottom": 0.12}
        # Action anchors in scoreboard zone
        frames = [{"action_anchor_y": 0.08} for _ in range(5)]
        penalty = _compute_scoreboard_overlap_penalty(frames, scoreboard_protected, cfg)
        assert penalty > 0

        # Scoreboard inactive — no penalty
        scoreboard_inactive = {"protected": False, "protected_bottom": 0.08}
        penalty_inactive = _compute_scoreboard_overlap_penalty(frames, scoreboard_inactive, cfg)
        assert penalty_inactive == 0.0

    # 10. disabled_mode
    def test_10_disabled_mode(self):
        cfg = _make_cfg(render_composition_enabled=False)
        pkg = [_make_pkg_event(0)]
        result = build_render_composition_plan(pkg, config=cfg)
        assert len(result["blockers"]) > 0
        blocker_reasons = [b.get("reason") for b in result["blockers"]]
        assert "render_composition_disabled" in blocker_reasons

    # 11. rationale_honesty
    def test_11_rationale_honesty(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        rationale = result["events"][0]["composition_rationale"]
        assert "not" in rationale.lower()
        assert "deterministic" in rationale.lower()

    # 12. artifact_writing
    def test_12_artifact_writing(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "render_composition_summary.json"
            pipeline_io.write_render_composition_summary(str(out_path), result)
            assert out_path.exists()
            written = json.loads(out_path.read_text(encoding="utf-8"))
            assert "events" in written
            assert "summary" in written

    # 13. empty_input_safe
    def test_13_empty_input_safe(self):
        cfg = _make_cfg()
        result = build_render_composition_plan([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    # 14. frame_level_composition_guidance
    def test_14_frame_level_composition_guidance(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        frames = result["events"][0]["frame_composition_guidance"]
        assert len(frames) > 0
        f0 = frames[0]
        required_keys = [
            "frame_index", "crop_left", "crop_top", "crop_right", "crop_bottom",
            "action_region", "subtitle_safe_region", "scoreboard_region",
            "text_avoidance_regions", "composition_center_x", "composition_center_y",
            "frame_render_confidence", "frame_composition_flags",
        ]
        for key in required_keys:
            assert key in f0, f"Missing key: {key}"

    # 15. composition_balance_composition_score_range
    def test_15_composition_balance_composition_score_range(self):
        cfg = _make_cfg()
        frames_good = [
            {"action_anchor_x": 0.5, "action_anchor_y": 0.5} for _ in range(10)
        ]
        score = _compute_composition_balance_score(frames_good, cfg)
        assert 0.0 <= score <= 1.0

        frames_bad = [
            {"action_anchor_x": 0.01, "action_anchor_y": 0.01} for _ in range(10)
        ]
        score_bad = _compute_composition_balance_score(frames_bad, cfg)
        assert 0.0 <= score_bad <= 1.0

    # 16. render_stability_score_range
    def test_16_render_stability_score_range(self):
        # Stable frames
        stable_frames = [
            {"composition_center_x": 0.5, "composition_center_y": 0.5, "frame_render_confidence": 0.8}
            for _ in range(10)
        ]
        score_stable = _compute_render_stability_score(stable_frames)
        assert 0.0 <= score_stable <= 1.0

        # Single frame
        score_single = _compute_render_stability_score([stable_frames[0]])
        assert 0.0 <= score_single <= 1.0

        # Empty
        score_empty = _compute_render_stability_score([])
        assert 0.0 <= score_empty <= 1.0

    # 17. render_quality_score_formula
    def test_17_render_quality_score_formula(self):
        cfg = _make_cfg()
        stability = 0.8
        readability = 0.7
        balance = 0.75
        safety = 0.9
        action_prot = 0.8
        text_conf = 0.7
        sub_overlap = 0.05
        sb_overlap = 0.0
        edge = 0.0
        unstable = 0.0
        focal = 0.0
        low_conf = 0.0

        score = _compute_render_quality_score(
            stability, readability, balance, safety, action_prot, text_conf,
            sub_overlap, sb_overlap, edge, unstable, focal, low_conf, cfg,
        )
        # Verify weights: 0.22*stability + 0.22*readability + 0.18*balance +
        #   0.18*safety + 0.10*action_prot + 0.10*text_conf - penalties
        expected_raw = (
            0.22 * stability +
            0.22 * readability +
            0.18 * balance +
            0.18 * safety +
            0.10 * action_prot +
            0.10 * text_conf -
            (sub_overlap * 0.25)
        )
        expected = _clamp(expected_raw)
        assert abs(score - expected) < 1e-6

    # 18. text_not_recommended_when_unsafe
    def test_18_text_not_recommended_when_unsafe(self):
        cfg = _make_cfg(render_min_text_confidence_threshold=0.95)
        pkg = [_make_pkg_event(0, et_label="unresolved_or_ambiguous_action")]
        sc = {"events": [_make_sc_event()]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        text_region = result["events"][0]["text_recommended_region"]
        assert text_region["recommended_text_region_label"] == "text_not_recommended"
        assert text_region["text_layout_confidence"] < 0.95

    # 19. event_type_profile_influences_strategy
    def test_19_event_type_profile_influences_strategy(self):
        cfg = _make_cfg()
        # Dribble event type with dribble_carry_crop should produce dribble strategy
        pkg_dribble = [_make_pkg_event(0, et_label="likely_dribble_breakthrough")]
        sc_dribble = {"events": [_make_sc_event(crop_strategy="dribble_carry_crop")]}
        r_dribble = build_render_composition_plan(
            pkg_dribble, smart_crop_framing_summary=sc_dribble, config=cfg)

        # Scramble event type with scramble_reactive_crop should produce scramble strategy
        pkg_scramble = [_make_pkg_event(1, et_label="likely_scramble_box_action")]
        sc_scramble = {"events": [_make_sc_event(event_id="evt_001", crop_strategy="scramble_reactive_crop")]}
        r_scramble = build_render_composition_plan(
            pkg_scramble, smart_crop_framing_summary=sc_scramble, config=cfg)

        assert r_dribble["events"][0]["composition_strategy_label"] == "dribble_lane_preserving_composition"
        assert r_scramble["events"][0]["composition_strategy_label"] == "scramble_safe_compact_composition"

    # 20. fallback_when_no_crop_guidance
    def test_20_fallback_when_no_crop_guidance(self):
        cfg = _make_cfg()
        pkg = [_make_pkg_event(0)]
        # Smart crop framing with empty frame_crop_guidance
        sc = {"events": [{
            "event_id": "evt_000", "candidate_key": "cand_000",
            "clip_start_sec": 100.0, "clip_end_sec": 104.0,
            "crop_strategy_label": "fallback_stable_crop",
            "frame_crop_guidance": [],
            "framing_quality_score": 0.50,
        }]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        ev = result["events"][0]
        frames = ev["frame_composition_guidance"]
        assert len(frames) > 0
        # Fallback composition should have center at 0.5, 0.5
        assert frames[0]["composition_center_x"] == 0.5
        assert frames[0]["composition_center_y"] == 0.5
        assert "fallback_layout" in frames[0]["frame_composition_flags"]

    # 21. honest_limits_section_present
    def test_21_honest_limits_section_present(self):
        pkg = [_make_pkg_event(0)]
        sc = {"events": [_make_sc_event()]}
        cfg = _make_cfg()
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        honest = result["honest_limits"]
        assert "not final video rendering" in honest.lower()
        assert "not subtitle generation" in honest.lower()
        assert "not true scene understanding" in honest.lower() or "not aesthetic perfection" in honest.lower()

    # 22. summary_stats_correctness
    def test_22_summary_stats_correctness(self):
        cfg = _make_cfg()
        pkg = [
            _make_pkg_event(0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, et_label="likely_dribble_breakthrough"),
            _make_pkg_event(2, et_label="likely_scramble_box_action"),
        ]
        sc = {"events": [
            _make_sc_event(event_id="evt_000"),
            _make_sc_event(event_id="evt_001", crop_strategy="dribble_carry_crop"),
            _make_sc_event(event_id="evt_002", crop_strategy="scramble_reactive_crop"),
        ]}
        result = build_render_composition_plan(pkg, smart_crop_framing_summary=sc, config=cfg)
        summary = result["summary"]

        assert summary["total_events"] == 3
        assert "avg_render_stability_score" in summary
        assert "avg_render_readability_score" in summary
        assert "avg_render_quality_score" in summary
        assert "max_render_quality_score" in summary
        assert "high_render_quality_count" in summary
        assert "low_render_quality_count" in summary
        assert "strategy_distribution" in summary

        # Verify strategy distribution sums to total
        dist = summary["strategy_distribution"]
        assert sum(dist.values()) == 3

        # Verify avg scores are within valid range
        assert 0.0 <= summary["avg_render_stability_score"] <= 1.0
        assert 0.0 <= summary["avg_render_quality_score"] <= 1.0
