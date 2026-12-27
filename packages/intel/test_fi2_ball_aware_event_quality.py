"""
Tests for Batch FI-2 — Ball-Aware Event Quality

Proves:
  TEST 1: Same event with strong ball → score UP, with missing ball → score DOWN
  TEST 2: False positive kill — motion-heavy event BUT ball missing → score drops noticeably
  TEST 5: Disabled mode → system behaves exactly like before
"""
from __future__ import annotations

import pytest

from football_pipeline.ball_aware_event_quality import (
    apply_ball_aware_event_quality,
    apply_ball_aware_event_quality_batch,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_event(event_type: str = "dribble_candidate", final_score: float = 0.70):
    return {
        "event_type": event_type,
        "event_index": 0,
        "final_score": final_score,
    }


def _make_ball_context(label: str, track_confidence: float = 0.70,
                       coverage_ratio: float = 0.50,
                       motion_intensity: float = 0.50,
                       direction_consistency: float = 0.50):
    return {
        "ball_context": {
            "ball_context_label": label,
            "ball_track_confidence": track_confidence,
            "coverage_ratio": coverage_ratio,
            "ball_motion_intensity": motion_intensity,
            "ball_motion_direction_consistency": direction_consistency,
        }
    }


# ---------------------------------------------------------------------------
# TEST 1 — EVENT CHANGE
# Same event: with strong ball → score UP, with missing ball → score DOWN
# ---------------------------------------------------------------------------

class TestEventChange:
    def test_strong_ball_boosts_score(self):
        event = _make_event(final_score=0.70)
        ctx = _make_ball_context("strong_ball_presence", track_confidence=0.80,
                                  coverage_ratio=0.80)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjusted_final_score"] > result["original_final_score"]
        assert result["status_impact"] == "boosted"
        assert result["ball_adjustment"] > 0

    def test_missing_ball_lowes_score(self):
        event = _make_event(final_score=0.70)
        ctx = _make_ball_context("ball_missing_or_unclear", track_confidence=0.05,
                                  coverage_ratio=0.02)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjusted_final_score"] < result["original_final_score"]
        assert result["status_impact"] in ("ranked_lower", "suppressed", "already_below")
        assert result["ball_adjustment"] < 0

    def test_moderate_ball_neutral_to_slight_boost(self):
        event = _make_event(final_score=0.60)
        ctx = _make_ball_context("moderate_ball_presence", track_confidence=0.55,
                                  coverage_ratio=0.45)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjustment"] >= 0
        assert result["ball_adjusted_final_score"] >= result["original_final_score"]

    def test_weak_ball_slight_penalty(self):
        event = _make_event(final_score=0.60)
        ctx = _make_ball_context("weak_ball_presence", track_confidence=0.25,
                                  coverage_ratio=0.20)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjustment"] <= 0
        assert result["ball_adjusted_final_score"] <= result["original_final_score"]


# ---------------------------------------------------------------------------
# TEST 2 — FALSE POSITIVE KILL
# Motion-heavy event BUT ball missing → score must DROP noticeably
# ---------------------------------------------------------------------------

class TestFalsePositiveKill:
    def test_motion_heavy_event_with_missing_ball_drops_significantly(self):
        """A high-scoring event (simulating motion-heavy false positive) with
        no ball evidence must be penalized heavily."""
        event = _make_event(final_score=0.85)
        ctx = _make_ball_context("ball_missing_or_unclear", track_confidence=0.0,
                                  coverage_ratio=0.0, motion_intensity=0.0,
                                  direction_consistency=0.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        # Must drop by at least 0.15
        drop = result["original_final_score"] - result["ball_adjusted_final_score"]
        assert drop >= 0.15, f"Expected drop >= 0.15, got {drop:.4f}"
        assert result["ball_adjustment"] < -0.15

    def test_dribble_with_missing_ball_gets_extra_penalty(self):
        """HARD RULE: dribble + missing ball → extra penalty."""
        event = _make_event(event_type="dribble_candidate", final_score=0.70)
        ctx = _make_ball_context("ball_missing_or_unclear")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        # Should have extra penalty in reason
        assert "HARD-RULE PENALTY" in result["ball_adjustment_reason"]
        assert result["ball_adjustment"] < -0.20

    def test_buildup_with_missing_ball_gets_extra_penalty(self):
        """HARD RULE: build_up + missing ball → extra penalty."""
        event = _make_event(event_type="build_up_candidate", final_score=0.70)
        ctx = _make_ball_context("ball_missing_or_unclear")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert "HARD-RULE PENALTY" in result["ball_adjustment_reason"]

    def test_non_dribble_missing_ball_no_extra_penalty(self):
        """Non-dribble/build_up events with missing ball should NOT get extra penalty."""
        event = _make_event(event_type="some_other_event", final_score=0.70)
        ctx = _make_ball_context("ball_missing_or_unclear")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert "HARD-RULE PENALTY" not in result["ball_adjustment_reason"]


# ---------------------------------------------------------------------------
# TEST 5 — DISABLED MODE
# Disable FI-2 → system behaves EXACTLY like before
# ---------------------------------------------------------------------------

class TestDisabledMode:
    def test_disabled_returns_unchanged(self):
        cfg = PipelineConfig(ball_aware_event_quality_enabled=False)
        event = _make_event(final_score=0.70)
        ctx = _make_ball_context("ball_missing_or_unclear")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx, config=cfg)

        assert result["status_impact"] == "unchanged"
        assert result["ball_adjustment"] == 0.0
        assert result["ball_adjusted_final_score"] == result["original_final_score"]
        assert result["ball_support_score"] is None

    def test_disabled_preserves_original_score(self):
        cfg = PipelineConfig(ball_aware_event_quality_enabled=False)
        event = _make_event(final_score=0.42)
        ctx = _make_ball_context("strong_ball_presence")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx, config=cfg)

        assert result["ball_adjusted_final_score"] == 0.42


# ---------------------------------------------------------------------------
# Additional validation tests
# ---------------------------------------------------------------------------

class TestBallSupportScore:
    def test_strong_presence_yields_high_support(self):
        event = _make_event()
        ctx = _make_ball_context("strong_ball_presence", track_confidence=0.90,
                                  coverage_ratio=0.90, motion_intensity=0.80,
                                  direction_consistency=0.80)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        # 0.35*1.0 + 0.25*0.9 + 0.20*0.9 + 0.10*0.8 + 0.10*0.8 = 0.35 + 0.225 + 0.18 + 0.08 + 0.08 = 0.915
        assert result["ball_support_score"] > 0.85

    def test_missing_yields_low_support(self):
        event = _make_event()
        ctx = _make_ball_context("ball_missing_or_unclear", track_confidence=0.0,
                                  coverage_ratio=0.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_support_score"] < 0.15

    def test_all_scores_between_0_and_1(self):
        event = _make_event(final_score=0.50)
        ctx = _make_ball_context("moderate_ball_presence")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert 0.0 <= result["ball_adjusted_final_score"] <= 1.0
        assert 0.0 <= result["ball_support_score"] <= 1.0


class TestBatchProcessing:
    def test_batch_returns_summary(self):
        events = [
            _make_event(final_score=0.70),
            _make_event(final_score=0.60),
        ]
        contexts = [
            _make_ball_context("strong_ball_presence"),
            _make_ball_context("ball_missing_or_unclear"),
        ]
        result = apply_ball_aware_event_quality_batch(
            events=events, ball_contexts=contexts,
        )

        assert result["summary"]["total_events"] == 2
        assert result["summary"]["boosted"] >= 1
        assert result["summary"]["suppressed"] + result["summary"]["ranked_lower"] >= 1


class TestClamping:
    def test_score_clamped_to_0_when_heavily_penalized(self):
        event = _make_event(final_score=0.05)
        ctx = _make_ball_context("ball_missing_or_unclear", track_confidence=0.0,
                                  coverage_ratio=0.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjusted_final_score"] >= 0.0

    def test_score_clamped_to_1_when_highly_boosted(self):
        event = _make_event(final_score=0.95)
        ctx = _make_ball_context("strong_ball_presence", track_confidence=1.0,
                                  coverage_ratio=1.0, motion_intensity=1.0,
                                  direction_consistency=1.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["ball_adjusted_final_score"] <= 1.0


class TestStatusImpact:
    def test_already_below(self):
        event = _make_event(final_score=0.15)
        ctx = _make_ball_context("ball_missing_or_unclear")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["status_impact"] == "already_below"

    def test_suppressed(self):
        event = _make_event(final_score=0.40)
        ctx = _make_ball_context("ball_missing_or_unclear", track_confidence=0.0,
                                  coverage_ratio=0.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx)

        assert result["status_impact"] in ("suppressed", "ranked_lower")
