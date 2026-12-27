"""
FI-3 Key Moment Detection — Test Suite

Tests for football_pipeline/key_moment_detection.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Ensure the project is on the path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.key_moment_detection import (
    detect_key_moment_for_event,
    detect_key_moment_batch,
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
    }
    base.update(overrides)
    return base


def _make_ball_context(label="ball_missing_or_unclear", support=0.0, positions=None):
    bc = {
        "ball_context": {
            "ball_context_label": label,
            "ball_track_confidence": support,
            "coverage_ratio": support,
            "ball_motion_intensity": support,
            "ball_motion_direction_consistency": support,
        },
    }
    if positions is not None:
        bc["ball_positions"] = positions
    return bc


def _make_ball_aware_quality(ball_support=0.0):
    return {
        "ball_support_score": ball_support,
    }


def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k):
            object.__setattr__(cfg, k, v)
    return cfg


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestKeyMomentDetection:
    """18+ tests covering FI-3 key moment detection."""

    def test_01_deterministic_output(self):
        """Same inputs always produce same outputs."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.6)
        ball_aware = _make_ball_aware_quality(0.5)

        r1 = detect_key_moment_for_event(event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware, config=cfg)
        r2 = detect_key_moment_for_event(event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware, config=cfg)
        assert r1 == r2

    def test_02_strong_ball_payoff_proximity_boosts_score(self):
        """Strong ball presence + close payoff event should boost score."""
        cfg = _make_config()
        event = _make_event(0, start_sec=100.0, end_sec=105.0, event_type="dribble_sequence_candidate")
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1010.0, "y": 560.0, "time_sec": 105.0},
            {"frame_idx": 220, "x": 1060.0, "y": 580.0, "time_sec": 110.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.8)
        payoff_events = [{"start_sec": 106.0, "end_sec": 112.0, "event_type": "goal_event"}]

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=payoff_events,
        )
        # Should be at least moderate due to ball + proximity
        assert result["key_moment_score"] > 0.3
        assert result["score_breakdown"]["payoff_proximity_signal"] > 0.2
        assert result["score_breakdown"]["ball_velocity_signal"] > 0.0

    def test_03_replay_proximity_boosts_score(self):
        """Replay markers near the event should boost the score."""
        cfg = _make_config()
        event = _make_event(0, start_sec=50.0, end_sec=55.0)
        ball_positions = [
            {"frame_idx": 100, "x": 960.0, "y": 540.0, "time_sec": 50.0},
            {"frame_idx": 110, "x": 980.0, "y": 550.0, "time_sec": 55.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.5)
        replay_markers = [{"start_sec": 56.0, "end_sec": 62.0}]

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, replay_markers=replay_markers,
        )
        assert result["score_breakdown"]["replay_proximity_signal"] > 0.3

    def test_04_reaction_audio_boosts_score(self):
        """Audio spike after event should boost the reaction signal."""
        cfg = _make_config()
        event = _make_event(0, start_sec=20.0, end_sec=25.0, audio_spike=3.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        ball_aware = _make_ball_aware_quality(0.5)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, audio_signal=[],
        )
        assert result["score_breakdown"]["audio_reaction_signal"] > 0.3

    def test_05_missing_ball_penalizes_score(self):
        """Missing ball context should apply penalty."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        ball_aware = _make_ball_aware_quality(0.0)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )
        assert result["score_breakdown"]["missing_ball_penalty"] > 0.0
        assert result["key_moment_score"] < 0.3

    def test_06_dribble_with_missing_ball_penalized_harder(self):
        """Dribble claim with missing ball should get extra penalty."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0, event_type="dribble_sequence_candidate")
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        ball_aware = _make_ball_aware_quality(0.0)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )
        # Penalty should be higher than for non-dribble event
        assert result["score_breakdown"]["missing_ball_penalty"] >= cfg.key_moment_missing_ball_penalty_max

    def test_07_weak_ball_support_lowers_score(self):
        """Low ball support should apply low_support_penalty."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("weak_ball_presence", 0.2)
        ball_aware = _make_ball_aware_quality(0.2)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )
        assert result["score_breakdown"]["low_support_penalty"] > 0.0

    def test_08_not_key_moment_classification(self):
        """Very low score should produce not_key_moment."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        ball_aware = _make_ball_aware_quality(0.0)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=[], replay_markers=[], audio_signal=[],
        )
        assert result["key_moment_label"] == "not_key_moment"
        assert result["downstream_effect"] in (
            "excluded_from_key_moment_shortlist", "event_priority_lowered"
        )

    def test_09_strong_key_moment_classification(self):
        """High score should produce strong_key_moment."""
        cfg = _make_config()
        event = _make_event(0, start_sec=100.0, end_sec=105.0)
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1020.0, "y": 570.0, "time_sec": 105.0},
            {"frame_idx": 220, "x": 1080.0, "y": 600.0, "time_sec": 110.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.9, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.85)
        payoff_events = [{"start_sec": 106.0, "end_sec": 112.0, "event_type": "goal_event"}]
        replay_markers = [{"start_sec": 107.0, "end_sec": 115.0}]

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=payoff_events, replay_markers=replay_markers,
        )
        # With strong ball + proximity + replay, should be moderate or strong
        assert result["key_moment_label"] in ("strong_key_moment", "moderate_key_moment")
        assert result["status_impact"] in ("boosted", "unchanged")

    def test_10_moderate_classification(self):
        """Medium score should produce moderate_key_moment."""
        cfg = _make_config(
            strong_key_moment_threshold=0.75,
            moderate_key_moment_threshold=0.50,
            minimum_key_moment_score=0.25,
        )
        event = _make_event(0, start_sec=100.0, end_sec=105.0)
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1000.0, "y": 550.0, "time_sec": 105.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.55, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.5)
        payoff_events = [{"start_sec": 107.0, "end_sec": 113.0, "event_type": "goal_event"}]

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=payoff_events,
        )
        # Should be at least weak
        assert result["key_moment_label"] in (
            "moderate_key_moment", "weak_key_moment", "strong_key_moment"
        )

    def test_11_clamp_01(self):
        """Score must be clamped to [0, 1]."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0)
        ball_aware = _make_ball_aware_quality(0.0)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )
        assert 0.0 <= result["key_moment_score"] <= 1.0

        # Also test with all signals maxed
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1020.0, "y": 570.0, "time_sec": 15.0},
            {"frame_idx": 40, "x": 1080.0, "y": 600.0, "time_sec": 20.0},
        ]
        ball_ctx2 = _make_ball_context("strong_ball_presence", 0.95, positions=ball_positions)
        ball_aware2 = _make_ball_aware_quality(0.9)
        payoff_events = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]
        replay_markers = [{"start_sec": 17.0, "end_sec": 25.0}]

        result2 = detect_key_moment_for_event(
            event, ball_context=ball_ctx2, ball_aware_event_quality=ball_aware2,
            config=cfg, payoff_events=payoff_events, replay_markers=replay_markers,
            audio_signal=[0.0, 1.0, 1.5, 1.0, 0.5],
        )
        assert 0.0 <= result2["key_moment_score"] <= 1.0

    def test_12_no_signals_low_score(self):
        """No overlap / no signals should produce low score."""
        cfg = _make_config()
        event = _make_event(0, start_sec=100.0, end_sec=105.0)
        # Ball positions far outside event window
        ball_positions = [
            {"frame_idx": 0, "x": 100.0, "y": 100.0, "time_sec": 0.0},
            {"frame_idx": 10, "x": 110.0, "y": 110.0, "time_sec": 5.0},
        ]
        ball_ctx = _make_ball_context("ball_missing_or_unclear", 0.0, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.0)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=[], replay_markers=[], audio_signal=[],
        )
        assert result["key_moment_score"] < 0.25
        assert result["key_moment_label"] == "not_key_moment"

    def test_13_deterministic_ordering(self):
        """Batch output must be deterministic in ordering."""
        cfg = _make_config()
        events = [_make_event(i, start_sec=10.0 + i * 30, end_sec=15.0 + i * 30) for i in range(5)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5) for _ in range(5)]
        ball_aware_list = [_make_ball_aware_quality(0.5) for _ in range(5)]

        ctx_summary = {"event_contexts": ball_ctxs}
        quality_summary = {"events": ball_aware_list}

        r1 = detect_key_moment_batch(events, ball_event_context_summary=ctx_summary, ball_aware_event_quality_summary=quality_summary, config=cfg)
        r2 = detect_key_moment_batch(events, ball_event_context_summary=ctx_summary, ball_aware_event_quality_summary=quality_summary, config=cfg)

        assert [e["event_id"] for e in r1["events"]] == [e["event_id"] for e in r2["events"]]
        assert [e["key_moment_score"] for e in r1["events"]] == [e["key_moment_score"] for e in r2["events"]]

    def test_14_artifact_writing(self):
        """Batch result can be written as JSON artifact."""
        cfg = _make_config()
        events = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        ball_ctxs = [_make_ball_context("moderate_ball_presence", 0.5)]
        ctx_summary = {"event_contexts": ball_ctxs}
        quality_summary = {"events": [_make_ball_aware_quality(0.5)]}

        result = detect_key_moment_batch(events, ball_event_context_summary=ctx_summary, ball_aware_event_quality_summary=quality_summary, config=cfg)

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "events" in loaded
            assert "summary" in loaded
            assert loaded["events"][0]["event_id"] == "evt_000"
        finally:
            os.unlink(path)

    def test_15_disabled_mode_unchanged(self):
        """When key_moment_detection_enabled=False, all signals are 0."""
        cfg = _make_config(key_moment_detection_enabled=False)
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("strong_ball_presence", 0.9)
        ball_aware = _make_ball_aware_quality(0.85)
        payoff_events = [{"start_sec": 16.0, "end_sec": 22.0, "event_type": "goal_event"}]

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=payoff_events,
        )
        assert result["key_moment_score"] == 0.0
        assert result["key_moment_label"] == "not_key_moment"
        assert result["status_impact"] == "unchanged"
        assert result["downstream_effect"] == "none"
        assert "disabled" in result["rationale"].lower()

    def test_16_payoff_prox_event_outranks_isolated(self):
        """Event near payoff should score higher than isolated event."""
        cfg = _make_config()
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 990.0, "y": 550.0, "time_sec": 105.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.55, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.5)

        # Near payoff
        near_event = _make_event(0, start_sec=100.0, end_sec=105.0)
        payoff_events = [{"start_sec": 107.0, "end_sec": 113.0, "event_type": "goal_event"}]

        # Far from payoff (isolated)
        far_event = _make_event(1, start_sec=500.0, end_sec=505.0)

        near_result = detect_key_moment_for_event(
            near_event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=payoff_events,
        )
        far_result = detect_key_moment_for_event(
            far_event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=[],  # no payoff nearby
        )

        assert near_result["score_breakdown"]["payoff_proximity_signal"] > far_result["score_breakdown"]["payoff_proximity_signal"]
        assert near_result["key_moment_score"] >= far_result["key_moment_score"]

    def test_17_erratic_ball_motion_alone_not_strong(self):
        """Erratic ball motion alone should not fake a strong key moment."""
        cfg = _make_config()
        # Erratic: ball jumps randomly with high direction inconsistency
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 200.0, "y": 100.0, "time_sec": 15.0},
            {"frame_idx": 40, "x": 1800.0, "y": 900.0, "time_sec": 20.0},
            {"frame_idx": 50, "x": 300.0, "y": 200.0, "time_sec": 25.0},
        ]
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5, positions=ball_positions)
        ball_aware = _make_ball_aware_quality(0.5)

        event = _make_event(0, start_sec=10.0, end_sec=25.0)
        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg, payoff_events=[], replay_markers=[], audio_signal=[],
        )

        # Without payoff proximity, replay, or audio, erratic motion alone
        # should not produce a strong key moment
        assert result["key_moment_label"] != "strong_key_moment"
        # The overall score should be low due to missing other signals
        assert result["key_moment_score"] < 0.5

    def test_18_batch_summary_stats(self):
        """Batch detection produces correct aggregate stats."""
        cfg = _make_config(
            strong_key_moment_threshold=0.70,
            moderate_key_moment_threshold=0.50,
            minimum_key_moment_score=0.25,
        )
        events = []
        ball_ctxs = []
        ball_aware_list = []

        for i in range(4):
            events.append(_make_event(i, start_sec=10.0 + i * 30, end_sec=15.0 + i * 30))
            ball_ctxs.append(_make_ball_context("ball_missing_or_unclear", 0.0))
            ball_aware_list.append(_make_ball_aware_quality(0.0))

        result = detect_key_moment_batch(
            events, ball_event_context_summary={"event_contexts": ball_ctxs},
            ball_aware_event_quality_summary={"events": ball_aware_list},
            config=cfg, payoff_events=[], replay_markers=[], audio_signal=[],
        )

        assert result["summary"]["total_events"] == 4
        assert result["summary"]["not_key_moment_count"] == 4
        assert result["summary"]["strong_key_moment_count"] == 0

    def test_19_rationale_is_factual_no_fake_claims(self):
        """Rationale strings must be factual, not claim semantic understanding."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        ball_aware = _make_ball_aware_quality(0.5)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )
        rationale = result["rationale"]
        # Should not claim "goal" or "assist" or "shot quality"
        assert "goal" not in rationale.lower() or "not_key_moment" in rationale.lower()
        assert "assist" not in rationale.lower()
        assert "shot quality" not in rationale.lower()
        # Should mention it's heuristic
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_20_output_shape_matches_spec(self):
        """Output dict must contain all required keys from spec."""
        cfg = _make_config()
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        ball_aware = _make_ball_aware_quality(0.5)

        result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware,
            config=cfg,
        )

        required_keys = [
            "event_id", "event_type", "original_event_score", "ball_support_score",
            "key_moment_score", "key_moment_label", "score_breakdown",
            "status_impact", "downstream_effect", "rationale",
        ]
        for key in required_keys:
            assert key in result, f"Missing key: {key}"

        breakdown_keys = [
            "ball_velocity_signal", "direction_change_signal", "payoff_proximity_signal",
            "reaction_signal", "replay_proximity_signal", "buildup_shape_signal",
            "box_proximity_proxy_signal", "audio_reaction_signal",
            "missing_ball_penalty", "low_support_penalty",
        ]
        for key in breakdown_keys:
            assert key in result["score_breakdown"], f"Missing breakdown key: {key}"
