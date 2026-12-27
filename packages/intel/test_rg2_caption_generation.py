"""Tests for football_pipeline.caption_generation — RG-2 caption generation."""
import json
import os
import tempfile
from pathlib import Path

import pytest

from football_pipeline.caption_generation import (
    build_caption_generation_plan,
    _event_type_to_caption_intent,
    _compute_truth_safety_score,
    _generate_primary_caption,
    _generate_secondary_caption,
    _generate_commentary_text,
    _determine_style_profile,
    _compute_caption_timing,
    _compute_caption_layout,
    _check_suppression,
    _determine_caption_mode,
    _compute_caption_quality,
    _compute_overclaim_penalty,
    _compute_verbosity_penalty,
    _compute_ambiguity_penalty,
    _clamp,
    _safe_mean,
    CAPTION_MODES,
    STYLE_LABELS,
)
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_caption_generation_summary


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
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


def _make_rc_event(event_id="evt_000", text_region="lower_third_center", layout_conf=0.80):
    return {
        "event_id": event_id,
        "candidate_key": "cand_000",
        "text_recommended_region": {
            "recommended_text_region_label": text_region,
            "recommended_text_box": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98},
            "text_layout_confidence": layout_conf,
        },
        "subtitle_safe_regions": {
            "lower_third_safe": {"safe": True, "left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98}
        },
        "action_protected_region": {"protected_bottom": 0.65},
        "scoreboard_protected_region": {"protected": False, "protected_bottom": 0.08},
        "render_quality_score": 0.70,
    }


def _make_et(event_id="evt_000", label="likely_shot_like_action"):
    return {"event_id": event_id, "event_type_label": label, "event_type_score": 0.70}


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


def _full_plan_inputs(pkg_events, rc_events=None, et_events=None, cfg=None):
    """Build the full kwarg dict for build_caption_generation_plan."""
    cfg = cfg or _make_cfg()
    render_comp = {"events": rc_events or [_make_rc_event()]}
    et_summary = {"events": et_events or [_make_et()]}
    return {
        "packaged_events": pkg_events,
        "event_typing_summary": et_summary,
        "render_composition_summary": render_comp,
        "smart_crop_framing_summary": {"events": []},
        "highlight_packaging_summary": {"events": []},
        "broadcast_payoff_summary": {"events": []},
        "scoreboard_state_summary": {"events": []},
        "config": cfg,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCaptionGeneration:

    # --- test_01: deterministic_caption_output ---
    def test_01_deterministic_caption_output(self):
        pkg = [_make_pkg_event(idx=0)]
        plan1 = build_caption_generation_plan(**_full_plan_inputs(pkg))
        plan2 = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev1 = plan1["events"][0]
        ev2 = plan2["events"][0]
        assert ev1["primary_caption_text"] == ev2["primary_caption_text"]
        assert ev1["caption_mode_label"] == ev2["caption_mode_label"]
        assert ev1["caption_quality_score"] == ev2["caption_quality_score"]
        assert ev1["caption_truth_safety_score"] == ev2["caption_truth_safety_score"]

    # --- test_02: shot_like_caption_path ---
    def test_02_shot_like_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        assert ev["caption_mode_label"] in CAPTION_MODES
        assert ev["caption_style_label"] in STYLE_LABELS
        assert ev["caption_truth_safety_score"] >= 0.0

    # --- test_03: cross_like_caption_path ---
    def test_03_cross_like_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_cross_like_delivery")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        # Cross-like should produce service-oriented caption (non-empty, captionable)
        intent = _event_type_to_caption_intent("likely_cross_like_delivery", _make_cfg())
        assert intent["intent"] == "service_danger_arriving"
        assert intent["captionable"] is True

    # --- test_04: cutback_final_pass_caption_path ---
    def test_04_cutback_final_pass_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_cutback_or_final_pass")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        intent = _event_type_to_caption_intent("likely_cutback_or_final_pass", _make_cfg())
        assert intent["intent"] == "setup_final_ball"
        assert intent["captionable"] is True

    # --- test_05: dribble_breakthrough_caption_path ---
    def test_05_dribble_breakthrough_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_dribble_breakthrough")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        intent = _event_type_to_caption_intent("likely_dribble_breakthrough", _make_cfg())
        assert intent["intent"] == "carry_breakthrough_momentum"
        assert intent["captionable"] is True

    # --- test_06: scramble_caption_path ---
    def test_06_scramble_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_scramble_box_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        intent = _event_type_to_caption_intent("likely_scramble_box_action", _make_cfg())
        assert intent["intent"] == "chaos_loose_ball_danger"
        assert intent["captionable"] is True

    # --- test_07: save_like_aftermath_caption_path ---
    def test_07_save_like_aftermath_caption_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_save_like_aftermath")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["primary_caption_text"] != ""
        intent = _event_type_to_caption_intent("likely_save_like_aftermath", _make_cfg())
        assert intent["intent"] == "denial_reaction"
        assert intent["captionable"] is True

    # --- test_08: clearance_reset_suppression_path ---
    def test_08_clearance_reset_suppression_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_clearance_or_reset_touch")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["caption_mode_label"] == "text_suppressed_for_visual_clarity"
        assert ev["primary_caption_text"] == ""
        assert ev["text_suppression_reason"] is not None

    # --- test_09: ambiguous_suppression_path ---
    def test_09_ambiguous_suppression_path(self):
        pkg = [_make_pkg_event(idx=0, et_label="unresolved_or_ambiguous_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        assert ev["caption_mode_label"] == "text_suppressed_for_visual_clarity"
        assert ev["primary_caption_text"] == ""
        assert ev["text_suppression_reason"] is not None

    # --- test_10: overclaim_penalty_works ---
    def test_10_overclaim_penalty_works(self):
        cfg = _make_cfg()
        # Low truth safety + multi-word factual text -> penalty > 0
        penalty = _compute_overclaim_penalty("likely_scramble_box_action", "BOX ACTION DANGER", 0.30, cfg)
        assert penalty > 0.0

    # --- test_11: verbosity_penalty_works ---
    def test_11_verbosity_penalty_works(self):
        cfg = _make_cfg(caption_max_primary_words=5)
        # Caption exceeding word limit -> penalty > 0
        long_text = "THIS IS A VERY LONG CAPTION TEXT THAT EXCEEDS LIMIT"
        penalty = _compute_verbosity_penalty(long_text, "", cfg)
        assert penalty > 0.0

    # --- test_12: disabled_mode ---
    def test_12_disabled_mode(self):
        cfg = _make_cfg(caption_generation_enabled=False)
        pkg = [_make_pkg_event(idx=0)]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg, cfg=cfg))
        assert plan["blockers"] != []
        assert len(plan["events"]) == 1
        ev = plan["events"][0]
        assert ev["text_suppression_reason"] is not None

    # --- test_13: rationale_honesty ---
    def test_13_rationale_honesty(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        rationale = plan.get("honest_limits", "")
        assert "not true commentary" in rationale.lower()
        assert "not factual match reporting" in rationale.lower()
        assert "not player identification" in rationale.lower()

    # --- test_14: artifact_writing ---
    def test_14_artifact_writing(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "caption_generation_summary.json")
            write_caption_generation_summary(Path(out_path), plan)
            assert os.path.exists(out_path)
            with open(out_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            assert "events" in loaded
            assert "summary" in loaded
            assert loaded["summary"]["total_events"] == 1

    # --- test_15: caption_mode_labels_correct ---
    def test_15_caption_mode_labels_correct(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        for ev in plan["events"]:
            assert ev["caption_mode_label"] in CAPTION_MODES, (
                f"Mode '{ev['caption_mode_label']}' not in {CAPTION_MODES}"
            )

    # --- test_16: style_labels_correct ---
    def test_16_style_labels_correct(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        for ev in plan["events"]:
            assert ev["caption_style_label"] in STYLE_LABELS, (
                f"Style '{ev['caption_style_label']}' not in {STYLE_LABELS}"
            )

    # --- test_17: caption_text_length_respected ---
    def test_17_caption_text_length_respected(self):
        cfg = _make_cfg(caption_max_primary_words=5)
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg, cfg=cfg))
        ev = plan["events"][0]
        text = ev["primary_caption_text"]
        if text:
            word_count = len(text.split())
            assert word_count <= cfg.caption_max_primary_words, (
                f"Caption '{text}' has {word_count} words, limit is {cfg.caption_max_primary_words}"
            )

    # --- test_18: commentary_text_is_short ---
    def test_18_commentary_text_is_short(self):
        pkg = [_make_pkg_event(idx=0, et_label="likely_shot_like_action")]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        ev = plan["events"][0]
        commentary = ev.get("commentary_text")
        if commentary:
            word_count = len(commentary.split())
            # Commentary should not be essay-like (limit is 12 words by default)
            assert word_count <= 20, f"Commentary too long: {word_count} words"

    # --- test_19: suppression_returns_reason ---
    def test_19_suppression_returns_reason(self):
        pkg = [
            _make_pkg_event(idx=0, et_label="likely_clearance_or_reset_touch"),
            _make_pkg_event(idx=1, et_label="unresolved_or_ambiguous_action"),
        ]
        plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
        for ev in plan["events"]:
            if ev["caption_mode_label"] == "text_suppressed_for_visual_clarity":
                assert ev["text_suppression_reason"] is not None, (
                    f"Event {ev['event_id']} suppressed but has no reason"
                )

    # --- test_20: truth_safety_score_in_range ---
    def test_20_truth_safety_score_in_range(self):
        labels = [
            "likely_shot_like_action",
            "likely_cutback_or_final_pass",
            "likely_cross_like_delivery",
            "likely_dribble_breakthrough",
            "likely_scramble_box_action",
            "likely_save_like_aftermath",
            "likely_clearance_or_reset_touch",
            "unresolved_or_ambiguous_action",
        ]
        for label in labels:
            pkg = [_make_pkg_event(idx=0, et_label=label)]
            plan = build_caption_generation_plan(**_full_plan_inputs(pkg))
            score = plan["events"][0]["caption_truth_safety_score"]
            assert 0.0 <= score <= 1.0, (
                f"Truth safety {score} for '{label}' out of [0, 1] range"
            )

    # --- test_21: caption_quality_formula_uses_correct_weights ---
    def test_21_caption_quality_formula_uses_correct_weights(self):
        cfg = _make_cfg()
        # Verify that quality is computed as a weighted combination
        quality = _compute_caption_quality(
            truth_safety_score=0.70,
            hook_strength=0.80,
            layout_confidence=0.75,
            timing_fit=0.70,
            style_fit=0.85,
            overclaim_penalty=0.0,
            visual_conflict=0.0,
            timing_mismatch=0.0,
            verbosity=0.0,
            ambiguity=0.0,
            layout_instability=0.0,
            config=cfg,
        )
        # With zero penalties, quality should be a positive weighted sum
        assert quality > 0.0
        assert quality <= 1.0
        # Expected: 0.25*0.70 + 0.20*0.80 + 0.15*0.75 + 0.15*0.70 + 0.10*0.85 + 0.15*(1-0)
        # = 0.175 + 0.16 + 0.1125 + 0.105 + 0.085 + 0.15 = 0.7875
        expected = 0.25 * 0.70 + 0.20 * 0.80 + 0.15 * 0.75 + 0.15 * 0.70 + 0.10 * 0.85 + 0.15 * 1.0
        assert abs(quality - expected) < 0.001, f"Quality {quality} != expected {expected}"

    # --- test_22: empty_input_safe ---
    def test_22_empty_input_safe(self):
        plan = build_caption_generation_plan(packaged_events=[], config=_make_cfg())
        assert plan["events"] == []
        assert plan["summary"]["total_events"] == 0
        assert plan["summary"]["avg_caption_quality_score"] == 0.0
        assert plan["summary"]["caption_ready_count"] == 0
        assert plan["summary"]["caption_suppressed_count"] == 0
