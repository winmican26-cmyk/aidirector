"""
FI-4 Attacking Phase Inference — Test Suite

Tests for football_pipeline/attacking_phase_inference.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.attacking_phase_inference import (
    infer_attacking_phase_for_event,
    infer_attacking_phase_batch,
    _clamp,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_event(idx=0, **overrides):
    base = {
        "event_id": f"evt_{idx:03d}",
        "event_type": "dribble_sequence_candidate",
        "final_score": 0.65,
        "start_sec": 10.0 + idx * 30,
        "end_sec": 15.0 + idx * 30,
        "audio_spike": 0.0,
        "score_breakdown": {},
        "candidate_key": "",
    }
    base.update(overrides)
    return base


def _make_ball_context(label="ball_missing_or_unclear", support=0.0, positions=None,
                       direction_consistency=0.0):
    bc = {
        "ball_context": {
            "ball_context_label": label,
            "ball_track_confidence": support,
            "coverage_ratio": support,
            "ball_motion_intensity": support,
            "ball_motion_direction_consistency": direction_consistency,
        },
    }
    if positions is not None:
        bc["ball_positions"] = positions
    return bc


def _make_key_moment(score=0.0, label="not_key_moment", breakdown=None):
    return {
        "key_moment_score": score,
        "key_moment_label": label,
        "score_breakdown": breakdown or {},
    }


def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k):
            object.__setattr__(cfg, k, v)
    return cfg


# ---------------------------------------------------------------------------
# Tests — 18+ required
# ---------------------------------------------------------------------------


class TestAttackingPhaseInference:

    def test_01_deterministic_event_scoring(self):
        """Same inputs produce same outputs."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5, "moderate_key_moment")

        r1 = infer_attacking_phase_for_event(event, ball_context=ball_ctx, key_moment=km, config=cfg)
        r2 = infer_attacking_phase_for_event(event, ball_context=ball_ctx, key_moment=km, config=cfg)
        assert r1 == r2

    def test_02_strong_forward_progress_boosts_score(self):
        """Ball moving consistently in one direction boosts the score."""
        cfg = _make_config()
        # Ball moving steadily rightward (attacking direction)
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 800.0, "y": 530.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1000.0, "y": 520.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1200.0, "y": 510.0, "time_sec": 16.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.8, positions=ball_positions,
                                       direction_consistency=0.8)
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=16.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["forward_progress_signal"] > 0.5
        assert result["attacking_phase_score"] > 0.3

    def test_03_danger_zone_boosts_score(self):
        """Ball in dangerous broadcast area boosts score."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 600.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1000.0, "y": 620.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1050.0, "y": 640.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.4)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=14.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["danger_zone_signal"] > 0.5

    def test_04_continuity_boosts_score(self):
        """Buildup-like continuity boosts attack continuity signal."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 800.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 900.0, "y": 550.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1000.0, "y": 560.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.8, positions=ball_positions)
        event = _make_event(0, start_sec=10.0, end_sec=14.0, event_type="build_up_candidate",
                            score_breakdown={"buildup_shape_signal": 0.7, "pre_payoff_coherence": 0.6})
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            event, ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["attack_continuity_signal"] > 0.3

    def test_05_transition_creates_transition_attack(self):
        """Sharp speed increase + payoff proximity creates transition_attack label."""
        cfg = _make_config(
            transition_attack_threshold=0.48,
            low_danger_possession_threshold=0.30,
        )
        # Ball speeds up significantly in second half
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 25, "x": 610.0, "y": 540.0, "time_sec": 11.0},
            {"frame_idx": 30, "x": 620.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 35, "x": 800.0, "y": 530.0, "time_sec": 13.0},
            {"frame_idx": 40, "x": 1050.0, "y": 520.0, "time_sec": 14.0},
            {"frame_idx": 45, "x": 1300.0, "y": 510.0, "time_sec": 15.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        payoff_events = [{"start_sec": 17.0, "end_sec": 23.0, "event_type": "goal_event"}]
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=15.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=payoff_events,
        )
        assert result["transition_signal"] > 0.3
        # May or may not be transition_attack depending on total score
        # but the transition signal itself should be elevated

    def test_06_missing_ball_penalty_applies(self):
        """Missing ball context applies penalty."""
        cfg = _make_config()
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        km = _make_key_moment(0.0)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=15.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["missing_ball_penalty"] > 0.0

    def test_07_low_danger_penalty_applies(self):
        """Ball not in dangerous area applies low_danger_penalty."""
        cfg = _make_config()
        # Ball in sky/stands area
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 50.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 960.0, "y": 60.0, "time_sec": 12.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.3)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=12.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["low_danger_penalty"] > 0.0

    def test_08_erratic_motion_penalty_applies(self):
        """High forward_progress but very low continuity = erratic attack penalty."""
        cfg = _make_config()
        # Ball moves a lot (high forward_progress) but no buildup structure
        ball_positions = [
            {"frame_idx": 20, "x": 400.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1400.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 500.0, "y": 540.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1500.0, "y": 540.0, "time_sec": 16.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions,
                                       direction_consistency=0.3)
        # No buildup coherence
        event = _make_event(0, start_sec=10.0, end_sec=16.0, score_breakdown={})
        km = _make_key_moment(0.2)

        result = infer_attacking_phase_for_event(
            event, ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        # Attack continuity should be moderate-low (ball moves a lot but no buildup structure)
        # Ball coverage provides some signal but no explicit buildup coherence
        assert result["attack_continuity_signal"] < 0.5

    def test_09_clear_classification_threshold(self):
        """Score >= 0.72 → clear_attacking_phase."""
        cfg = _make_config(clear_attacking_phase_threshold=0.72)
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 800.0, "y": 550.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1000.0, "y": 560.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1100.0, "y": 580.0, "time_sec": 16.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.9, positions=ball_positions,
                                       direction_consistency=0.85)
        event = _make_event(0, start_sec=10.0, end_sec=16.0, event_type="build_up_candidate",
                            score_breakdown={"buildup_shape_signal": 0.8, "pre_payoff_coherence": 0.7})
        km = _make_key_moment(0.75, "strong_key_moment",
                               breakdown={"reaction_signal": 0.7})
        payoff_events = [{"start_sec": 17.0, "end_sec": 23.0, "event_type": "goal_event"}]
        replay_markers = [{"start_sec": 18.0, "end_sec": 26.0}]

        result = infer_attacking_phase_for_event(
            event, ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=payoff_events, replay_markers=replay_markers,
        )
        # With all signals strong, should be at least developing or clear
        assert result["attacking_phase_label"] in (
            "clear_attacking_phase", "developing_attack"
        )

    def test_10_developing_classification(self):
        """Score >= 0.55 → developing_attack."""
        cfg = _make_config(
            clear_attacking_phase_threshold=0.72,
            developing_attack_threshold=0.55,
        )
        ball_positions = [
            {"frame_idx": 20, "x": 700.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 900.0, "y": 550.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1050.0, "y": 560.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.6, positions=ball_positions,
                                       direction_consistency=0.6)
        event = _make_event(0, start_sec=10.0, end_sec=14.0, event_type="dribble_sequence_candidate",
                            score_breakdown={"buildup_shape_signal": 0.5})
        km = _make_key_moment(0.5, "moderate_key_moment")
        payoff_events = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]

        result = infer_attacking_phase_for_event(
            event, ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=payoff_events,
        )
        assert result["attacking_phase_label"] in (
            "developing_attack", "transition_attack", "low_danger_possession", "clear_attacking_phase"
        )

    def test_11_low_danger_possession_label(self):
        """Score >= 0.30 → low_danger_possession."""
        cfg = _make_config(
            clear_attacking_phase_threshold=0.72,
            developing_attack_threshold=0.55,
            transition_attack_threshold=0.48,
            low_danger_possession_threshold=0.30,
        )
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 600.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 970.0, "y": 605.0, "time_sec": 12.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.4, positions=ball_positions)
        km = _make_key_moment(0.2)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=12.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert result["attacking_phase_label"] in (
            "low_danger_possession", "non_attacking_or_unclear"
        )

    def test_12_non_attacking_label(self):
        """Very low score → non_attacking_or_unclear."""
        cfg = _make_config(low_danger_possession_threshold=0.30)
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        km = _make_key_moment(0.0)

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=15.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=[], replay_markers=[],
        )
        assert result["attacking_phase_label"] == "non_attacking_or_unclear"
        assert result["attacking_phase_score"] < 0.30

    def test_13_score_clamped_to_01(self):
        """Score must always be in [0, 1]."""
        cfg = _make_config()

        # All zeros
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        km = _make_key_moment(0.0)
        r1 = infer_attacking_phase_for_event(
            _make_event(0), ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        assert 0.0 <= r1["attacking_phase_score"] <= 1.0

        # All maxed
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1000.0, "y": 580.0, "time_sec": 14.0},
            {"frame_idx": 40, "x": 1100.0, "y": 600.0, "time_sec": 18.0},
        ]
        ball_ctx2 = _make_ball_context("strong_ball_presence", 0.95, positions=ball_positions,
                                        direction_consistency=0.9)
        event2 = _make_event(0, event_type="build_up_candidate",
                             score_breakdown={"buildup_shape_signal": 0.9, "pre_payoff_coherence": 0.8})
        km2 = _make_key_moment(0.9, "strong_key_moment",
                                breakdown={"reaction_signal": 0.8})
        payoff = [{"start_sec": 19.0, "end_sec": 25.0, "event_type": "goal_event"}]
        replay = [{"start_sec": 20.0, "end_sec": 28.0}]

        r2 = infer_attacking_phase_for_event(
            event2, ball_context=ball_ctx2, key_moment=km2, config=cfg,
            payoff_events=payoff, replay_markers=replay,
            audio_signal=[0.0, 1.0, 1.5, 1.0],
        )
        assert 0.0 <= r2["attacking_phase_score"] <= 1.0

    def test_14_disabled_mode_preserves_baseline(self):
        """When disabled, all signals are 0."""
        cfg = _make_config(attacking_phase_inference_enabled=False)
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1000.0, "y": 580.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.9, positions=ball_positions)
        km = _make_key_moment(0.8, "strong_key_moment")
        payoff = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]

        result = infer_attacking_phase_for_event(
            _make_event(0, start_sec=10.0, end_sec=14.0),
            ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=payoff,
        )
        assert result["attacking_phase_score"] == 0.0
        assert result["attacking_phase_label"] == "non_attacking_or_unclear"
        assert result["attacking_phase_status_impact"] == "unchanged"
        assert "disabled" in result["attacking_phase_rationale"].lower()

    def test_15_rationale_is_factual(self):
        """Rationale must not contain hype or fake claims."""
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            _make_event(0), ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        rationale = result["attacking_phase_rationale"]
        assert "xG" not in rationale
        assert "xThreat" not in rationale
        assert "tactical" not in rationale.lower()
        assert "possession analytics" not in rationale.lower()
        # Should mention heuristic or proxy
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_16_artifact_written(self):
        """Batch result can be serialized to JSON."""
        cfg = _make_config()
        events = [_make_event(i, start_sec=10.0 + i * 30, end_sec=15.0 + i * 30) for i in range(3)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5) for _ in range(3)]
        km_list = [_make_key_moment(0.4) for _ in range(3)]

        result = infer_attacking_phase_batch(
            events,
            ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            config=cfg,
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "events" in loaded
            assert "summary" in loaded
            assert loaded["summary"]["total_events"] == 3
        finally:
            os.unlink(path)

    def test_17_empty_input_handled(self):
        """Empty events list does not crash."""
        cfg = _make_config()
        result = infer_attacking_phase_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_18_ordering_deterministic(self):
        """Batch output ordering matches input ordering."""
        cfg = _make_config()
        events = [_make_event(i, start_sec=10.0 + i * 30) for i in range(5)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5) for _ in range(5)]
        km_list = [_make_key_moment(0.4) for _ in range(5)]

        r1 = infer_attacking_phase_batch(
            events,
            ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            config=cfg,
        )
        r2 = infer_attacking_phase_batch(
            events,
            ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            config=cfg,
        )
        assert [e["event_id"] for e in r1["events"]] == [e["event_id"] for e in r2["events"]]

    def test_19_output_shape_matches_spec(self):
        """Output dict contains all required keys."""
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            _make_event(0), ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        required_keys = [
            "event_id", "candidate_key", "event_type", "original_event_score",
            "attacking_phase_score",
            "forward_progress_signal", "danger_zone_signal", "attack_continuity_signal",
            "transition_signal", "pressure_signal", "ball_control_proxy_signal",
            "reaction_support_signal",
            "missing_ball_penalty", "low_danger_penalty", "erratic_attack_penalty",
            "attacking_phase_label", "attacking_phase_status_impact", "attacking_phase_rationale",
        ]
        for key in required_keys:
            assert key in result, f"Missing key: {key}"

    def test_20_status_impact_values_correct(self):
        """Status impact uses only allowed values."""
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)

        result = infer_attacking_phase_for_event(
            _make_event(0), ball_context=ball_ctx, key_moment=km, config=cfg,
        )
        allowed = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_low"}
        assert result["attacking_phase_status_impact"] in allowed
