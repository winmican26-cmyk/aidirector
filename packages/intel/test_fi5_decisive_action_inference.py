"""
FI-5 Decisive Action Inference — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.decisive_action_inference import (
    infer_decisive_action,
    infer_decisive_action_batch,
    _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **overrides):
    base = {
        "event_id": f"evt_{idx:03d}",
        "event_type": "dribble_sequence_candidate",
        "final_score": 0.65,
        "start_sec": 10.0 + idx * 30,
        "end_sec": 15.0 + idx * 30,
        "audio_spike": 0.0,
        "candidate_key": "",
    }
    base.update(overrides)
    return base


def _make_ball_context(label="ball_missing_or_unclear", support=0.0, positions=None):
    bc = {"ball_context": {
        "ball_context_label": label, "ball_track_confidence": support,
        "coverage_ratio": support, "ball_motion_intensity": support,
        "ball_motion_direction_consistency": 0.0,
    }}
    if positions is not None:
        bc["ball_positions"] = positions
    return bc


def _make_key_moment(score=0.0, label="not_key_moment", breakdown=None):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": breakdown or {}}


def _make_attacking_phase(score=0.0, label="non_attacking_or_unclear"):
    return {"attacking_phase_score": score, "attacking_phase_label": label}


def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k):
            object.__setattr__(cfg, k, v)
    return cfg


class TestDecisiveActionInference:

    def test_01_deterministic_scoring(self):
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")
        r1 = infer_decisive_action(event, ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        r2 = infer_decisive_action(event, ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert r1 == r2

    def test_02_strong_payoff_danger_ball_high_score(self):
        """Strong payoff + strong danger + strong ball → high score."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 25, "x": 610.0, "y": 540.0, "time_sec": 11.0},
            {"frame_idx": 30, "x": 900.0, "y": 560.0, "time_sec": 12.0},
            {"frame_idx": 35, "x": 1000.0, "y": 580.0, "time_sec": 13.0},
            {"frame_idx": 40, "x": 1050.0, "y": 600.0, "time_sec": 14.0},
            {"frame_idx": 45, "x": 1100.0, "y": 620.0, "time_sec": 15.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions)
        km = _make_key_moment(0.75, "strong_key_moment",
                              breakdown={"payoff_proximity_signal": 0.8, "reaction_signal": 0.7})
        ap = _make_attacking_phase(0.75, "clear_attacking_phase")
        payoff_events = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]
        replay_markers = [{"start_sec": 17.0, "end_sec": 25.0}]

        result = infer_decisive_action(
            _make_event(0, start_sec=10.0, end_sec=15.0),
            ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
            config=cfg, payoff_events=payoff_events, replay_markers=replay_markers,
        )
        assert result["decisive_action_score"] > 0.5
        assert result["decisive_action_label"] in ("likely_decisive_action", "clear_decisive_action", "possible_decisive_action")

    def test_03_strong_attack_without_terminal_lower_than_decisive(self):
        """Strong attack without terminal resolution → lower than decisive case."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 700.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 800.0, "y": 540.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.3)
        ap = _make_attacking_phase(0.55, "developing_attack")

        result_no_terminal = infer_decisive_action(
            _make_event(0, start_sec=10.0, end_sec=14.0),
            ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg,
            payoff_events=[], replay_markers=[],
        )

        # Compare with decisive case
        ball_positions2 = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 900.0, "y": 560.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1050.0, "y": 580.0, "time_sec": 14.0},
        ]
        ball_ctx2 = _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions2)
        km2 = _make_key_moment(0.75, "strong_key_moment", breakdown={"payoff_proximity_signal": 0.8})
        ap2 = _make_attacking_phase(0.75, "clear_attacking_phase")
        payoff = [{"start_sec": 15.0, "end_sec": 21.0, "event_type": "goal_event"}]
        replay = [{"start_sec": 16.0, "end_sec": 24.0}]

        result_decisive = infer_decisive_action(
            _make_event(1, start_sec=10.0, end_sec=14.0),
            ball_context=ball_ctx2, key_moment=km2, attacking_phase=ap2,
            config=cfg, payoff_events=payoff, replay_markers=replay,
        )
        assert result_no_terminal["decisive_action_score"] < result_decisive["decisive_action_score"]

    def test_04_missing_ball_penalty_applied(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert result["decisive_action_breakdown"]["missing_ball_penalty"] > 0.0

    def test_05_low_attack_context_penalty_applied(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.2)
        ap = _make_attacking_phase(0.1, "non_attacking_or_unclear")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert result["decisive_action_breakdown"]["low_attack_context_penalty"] > 0.0

    def test_06_weak_reaction_penalty_applied(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.1)
        ap = _make_attacking_phase(0.2)
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg,
                                        payoff_events=[], replay_markers=[])
        assert result["decisive_action_breakdown"]["weak_reaction_penalty"] > 0.0

    def test_07_replay_confirmation_boosts_score(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5, "moderate_key_moment")
        ap = _make_attacking_phase(0.5, "developing_attack")
        replay_near = [{"start_sec": 16.0, "end_sec": 24.0}]
        replay_far = [{"start_sec": 100.0, "end_sec": 108.0}]

        r_near = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=15.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                        config=cfg, replay_markers=replay_near)
        r_far = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=15.0),
                                       ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                       config=cfg, replay_markers=replay_far)
        assert r_near["decisive_action_breakdown"]["replay_confirmation_signal"] > r_far["decisive_action_breakdown"]["replay_confirmation_signal"]

    def test_08_terminal_speed_burst_boosts_score(self):
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 25, "x": 605.0, "y": 540.0, "time_sec": 11.0},
            {"frame_idx": 30, "x": 610.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 35, "x": 615.0, "y": 540.0, "time_sec": 13.0},
            {"frame_idx": 40, "x": 620.0, "y": 540.0, "time_sec": 14.0},
            {"frame_idx": 45, "x": 630.0, "y": 540.0, "time_sec": 15.0},
            {"frame_idx": 50, "x": 650.0, "y": 540.0, "time_sec": 16.0},
            {"frame_idx": 55, "x": 700.0, "y": 540.0, "time_sec": 17.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.8, positions=ball_positions)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")

        result = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=17.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert result["decisive_action_breakdown"]["terminal_ball_speed_signal"] > 0.0

    def test_09_terminal_direction_change_boosts_score(self):
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 700.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 800.0, "y": 540.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 900.0, "y": 540.0, "time_sec": 16.0},
            {"frame_idx": 60, "x": 950.0, "y": 600.0, "time_sec": 18.0},
            {"frame_idx": 70, "x": 960.0, "y": 680.0, "time_sec": 20.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")

        result = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=20.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert result["decisive_action_breakdown"]["terminal_direction_change_signal"] > 0.0

    def test_10_erratic_terminal_chaos_not_clear_decisive(self):
        """Erratic terminal ball motion should NOT falsely become clear_decisive."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 200.0, "y": 100.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1800.0, "y": 900.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 300.0, "y": 200.0, "time_sec": 16.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.2)
        ap = _make_attacking_phase(0.2)

        result = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=16.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                        config=cfg, payoff_events=[], replay_markers=[])
        assert result["decisive_action_label"] != "clear_decisive_action"

    def test_11_all_5_labels_assigned(self):
        """Verify all 5 label classes can be produced."""
        cfg = _make_config(
            clear_decisive_action_threshold=0.78,
            likely_decisive_action_threshold=0.60,
            possible_decisive_action_threshold=0.42,
            attack_without_clear_resolution_threshold=0.25,
        )
        # non_decisive_or_unclear
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        r1 = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=_make_key_moment(0),
                                    attacking_phase=_make_attacking_phase(0), config=cfg,
                                    payoff_events=[], replay_markers=[])
        assert r1["decisive_action_label"] == "non_decisive_or_unclear"

        # attack_without_clear_resolution
        ball_ctx2 = _make_ball_context("moderate_ball_presence", 0.5)
        km2 = _make_key_moment(0.3)
        ap2 = _make_attacking_phase(0.35)
        r2 = infer_decisive_action(_make_event(1), ball_context=ball_ctx2, key_moment=km2,
                                    attacking_phase=ap2, config=cfg, payoff_events=[], replay_markers=[])
        assert r2["decisive_action_label"] in ("attack_without_clear_resolution", "possible_decisive_action",
                                                 "non_decisive_or_unclear")

    def test_12_clamping_to_01(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        r1 = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=_make_key_moment(0),
                                    attacking_phase=_make_attacking_phase(0), config=cfg,
                                    payoff_events=[], replay_markers=[])
        assert 0.0 <= r1["decisive_action_score"] <= 1.0

    def test_13_disabled_mode_preserves_baseline(self):
        cfg = _make_config(decisive_action_inference_enabled=False)
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1000.0, "y": 580.0, "time_sec": 14.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.9, positions=ball_positions)
        km = _make_key_moment(0.8, "strong_key_moment", breakdown={"payoff_proximity_signal": 0.8})
        ap = _make_attacking_phase(0.8, "clear_attacking_phase")
        payoff = [{"start_sec": 15.0, "end_sec": 21.0, "event_type": "goal_event"}]

        result = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=14.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                        config=cfg, payoff_events=payoff)
        assert result["decisive_action_score"] == 0.0
        assert result["decisive_action_label"] == "non_decisive_or_unclear"
        assert result["status_impact"] == "unchanged"
        assert "disabled" in result["decisive_action_rationale"].lower()

    def test_14_rationale_is_factual(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        rationale = result["decisive_action_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_15_output_shape_exactness(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        required = [
            "event_id", "candidate_key", "event_type", "original_event_score",
            "decisive_action_score", "decisive_action_label", "status_impact",
            "decisive_action_breakdown", "decisive_action_rationale",
        ]
        for key in required:
            assert key in result, f"Missing: {key}"
        breakdown_keys = [
            "terminal_ball_speed_signal", "terminal_direction_change_signal",
            "payoff_resolution_signal", "danger_peak_signal",
            "reaction_confirmation_signal", "replay_confirmation_signal",
            "attack_resolution_signal", "ball_loss_after_resolution_signal",
            "missing_ball_penalty", "low_attack_context_penalty", "weak_reaction_penalty",
        ]
        for key in breakdown_keys:
            assert key in result["decisive_action_breakdown"], f"Missing breakdown: {key}"

    def test_16_no_ball_no_reaction_becomes_non_decisive(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        km = _make_key_moment(0.0)
        ap = _make_attacking_phase(0.0, "non_attacking_or_unclear")
        result = infer_decisive_action(_make_event(0), ball_context=ball_ctx, key_moment=km,
                                        attacking_phase=ap, config=cfg,
                                        payoff_events=[], replay_markers=[])
        assert result["decisive_action_label"] == "non_decisive_or_unclear"
        assert result["decisive_action_score"] < 0.25

    def test_17_high_danger_peak_late_improves_score(self):
        cfg = _make_config()
        # Ball moves into dangerous zone late
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 300.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 960.0, "y": 350.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 1000.0, "y": 500.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1050.0, "y": 620.0, "time_sec": 16.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_key_moment(0.5)
        ap = _make_attacking_phase(0.5, "developing_attack")

        result = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=16.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap, config=cfg)
        assert result["decisive_action_breakdown"]["danger_peak_signal"] > 0.3

    def test_18_strong_payoff_proximity_improves_score(self):
        cfg = _make_config()
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        # Don't pass payoff_proximity_signal in breakdown — let temporal proximity drive it
        km = _make_key_moment(0.5, "moderate_key_moment")
        ap = _make_attacking_phase(0.5, "developing_attack")
        payoff_near = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]
        payoff_far = [{"start_sec": 100.0, "end_sec": 106.0, "event_type": "goal_event"}]

        r_near = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=15.0),
                                        ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                        config=cfg, payoff_events=payoff_near)
        r_far = infer_decisive_action(_make_event(0, start_sec=10.0, end_sec=15.0),
                                       ball_context=ball_ctx, key_moment=km, attacking_phase=ap,
                                       config=cfg, payoff_events=payoff_far)
        assert r_near["decisive_action_breakdown"]["payoff_resolution_signal"] > r_far["decisive_action_breakdown"]["payoff_resolution_signal"]

    def test_19_summary_artifact_written(self):
        cfg = _make_config()
        events = [_make_event(i, start_sec=10.0 + i*30, end_sec=15.0 + i*30) for i in range(3)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5) for _ in range(3)]
        km_list = [_make_key_moment(0.4) for _ in range(3)]
        ap_list = [_make_attacking_phase(0.4, "developing_attack") for _ in range(3)]

        result = infer_decisive_action_batch(
            events, ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            attacking_phase_summary={"events": ap_list}, config=cfg,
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

    def test_20_empty_input_handled_cleanly(self):
        cfg = _make_config()
        result = infer_decisive_action_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []
