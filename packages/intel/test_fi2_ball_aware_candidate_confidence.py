"""
Tests for Batch FI-2 — Ball-Aware Candidate Confidence

Proves:
  TEST 3: Two candidates with same structure but different ball support
          → ball-supported one ranks higher
  TEST 5: Disabled mode → system behaves exactly like before
"""
from __future__ import annotations

import pytest

from football_pipeline.ball_aware_candidate_confidence import (
    apply_ball_aware_candidate_confidence,
    apply_ball_aware_candidate_confidence_batch,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_candidate(key: str = "candidate_A", confidence: float = 0.65):
    return {
        "representative_candidate_key": key,
        "representative_candidate_label": key,
        "refined_candidate_confidence": confidence,
    }


def _make_event_ball_result(label: str, support_score: float = 0.70):
    return {
        "ball_support_score": support_score,
        "ball_context_label": label,
        "ball_adjustment": 0.0,
        "original_final_score": 0.60,
        "ball_adjusted_final_score": 0.60,
        "status_impact": "unchanged",
        "ball_adjustment_reason": "test",
    }


# ---------------------------------------------------------------------------
# TEST 3 — CANDIDATE SHIFT
# Two candidates: same structure, different ball support
# → ball-supported one ranks higher
# ---------------------------------------------------------------------------

class TestCandidateShift:
    def test_strong_ball_support_boosts_confidence(self):
        candidate = _make_candidate(confidence=0.60)
        events = [
            _make_event_ball_result("strong_ball_presence", 0.85),
            _make_event_ball_result("strong_ball_presence", 0.80),
            _make_event_ball_result("moderate_ball_presence", 0.65),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["ball_aware_refined_candidate_confidence"] > result["original_refined_candidate_confidence"]
        assert result["status_impact"] == "boosted"
        assert result["ball_confidence_adjustment"] > 0

    def test_missing_ball_penalizes_confidence(self):
        candidate = _make_candidate(confidence=0.60)
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.05),
            _make_event_ball_result("ball_missing_or_unclear", 0.02),
            _make_event_ball_result("weak_ball_presence", 0.20),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["ball_aware_refined_candidate_confidence"] < result["original_refined_candidate_confidence"]
        assert result["ball_confidence_adjustment"] < 0

    def test_ball_supported_ranks_higher_than_missing(self):
        """Two identical candidates, one with strong ball, one with missing."""
        candidate_a = _make_candidate(key="candidate_A", confidence=0.60)
        candidate_b = _make_candidate(key="candidate_B", confidence=0.60)

        events_a = [
            _make_event_ball_result("strong_ball_presence", 0.85),
            _make_event_ball_result("strong_ball_presence", 0.80),
        ]
        events_b = [
            _make_event_ball_result("ball_missing_or_unclear", 0.05),
            _make_event_ball_result("ball_missing_or_unclear", 0.02),
        ]

        result_a = apply_ball_aware_candidate_confidence(
            candidate=candidate_a, event_ball_results=events_a,
        )
        result_b = apply_ball_aware_candidate_confidence(
            candidate=candidate_b, event_ball_results=events_b,
        )

        assert result_a["ball_aware_refined_candidate_confidence"] > result_b["ball_aware_refined_candidate_confidence"], \
            "Ball-supported candidate should rank higher"


# ---------------------------------------------------------------------------
# HARD RULE: >50% missing → force negative adjustment
# ---------------------------------------------------------------------------

class TestHardRule:
    def test_majority_missing_forces_penalty(self):
        """If >50% of events have missing ball, force negative adjustment."""
        candidate = _make_candidate(confidence=0.70)
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
            _make_event_ball_result("strong_ball_presence", 0.90),  # Only 1/3 strong
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["ball_confidence_adjustment"] < 0
        assert "HARD RULE" in result["confidence_rationale"]

    def test_exactly_50_percent_does_not_trigger(self):
        """Exactly 50% missing should NOT trigger the hard rule."""
        candidate = _make_candidate(confidence=0.60)
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.10),
            _make_event_ball_result("strong_ball_presence", 0.80),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        # Should follow normal rules, not hard rule
        assert "HARD RULE" not in result["confidence_rationale"]


# ---------------------------------------------------------------------------
# TEST 5 — DISABLED MODE
# ---------------------------------------------------------------------------

class TestDisabledMode:
    def test_disabled_returns_unchanged(self):
        cfg = PipelineConfig(ball_aware_candidate_confidence_enabled=False)
        candidate = _make_candidate(confidence=0.65)
        events = [_make_event_ball_result("ball_missing_or_unclear", 0.0)]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events, config=cfg,
        )

        assert result["status_impact"] == "unchanged"
        assert result["ball_confidence_adjustment"] == 0.0
        assert result["ball_aware_refined_candidate_confidence"] == result["original_refined_candidate_confidence"]
        assert result["ball_support_score"] is None

    def test_no_events_returns_unchanged(self):
        candidate = _make_candidate(confidence=0.55)
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=[],
        )

        assert result["status_impact"] == "unchanged"
        assert result["ball_support_score"] is None
        assert "No event ball evidence" in result["confidence_rationale"]


# ---------------------------------------------------------------------------
# Additional validation tests
# ---------------------------------------------------------------------------

class TestAggregation:
    def test_counts_are_correct(self):
        candidate = _make_candidate(confidence=0.60)
        events = [
            _make_event_ball_result("strong_ball_presence", 0.85),
            _make_event_ball_result("moderate_ball_presence", 0.60),
            _make_event_ball_result("ball_missing_or_unclear", 0.05),
            _make_event_ball_result("ball_missing_or_unclear", 0.02),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["strong_ball_event_count"] == 1
        assert result["moderate_ball_event_count"] == 1
        assert result["missing_ball_event_count"] == 2

    def test_avg_ball_support_is_correct(self):
        candidate = _make_candidate(confidence=0.60)
        events = [
            _make_event_ball_result("strong_ball_presence", 0.90),
            _make_event_ball_result("ball_missing_or_unclear", 0.10),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        # Average of 0.90 and 0.10 = 0.50
        assert abs(result["ball_support_score"] - 0.50) < 0.01


class TestClamping:
    def test_confidence_clamped_to_0(self):
        candidate = _make_candidate(confidence=0.10)
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["ball_aware_refined_candidate_confidence"] >= 0.0

    def test_confidence_clamped_to_1(self):
        candidate = _make_candidate(confidence=0.95)
        events = [
            _make_event_ball_result("strong_ball_presence", 1.0),
            _make_event_ball_result("strong_ball_presence", 1.0),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["ball_aware_refined_candidate_confidence"] <= 1.0


class TestDownstreamEffect:
    def test_suppressed_excluded_from_shortlist(self):
        candidate = _make_candidate(confidence=0.20)
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
            _make_event_ball_result("ball_missing_or_unclear", 0.0),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["status_impact"] in ("suppressed", "already_below")

    def test_boosted_re_ranked_higher(self):
        candidate = _make_candidate(confidence=0.50)
        events = [
            _make_event_ball_result("strong_ball_presence", 0.90),
            _make_event_ball_result("strong_ball_presence", 0.85),
        ]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events,
        )

        assert result["status_impact"] == "boosted"
        assert result["downstream_effect"] == "re_ranked_with_higher_priority"


class TestBatchProcessing:
    def test_batch_sorts_by_confidence(self):
        candidates = [
            _make_candidate(key="weak", confidence=0.50),
            _make_candidate(key="strong", confidence=0.50),
        ]
        event_results = {
            "weak": [
                _make_event_ball_result("ball_missing_or_unclear", 0.10),
            ],
            "strong": [
                _make_event_ball_result("strong_ball_presence", 0.85),
            ],
        }
        result = apply_ball_aware_candidate_confidence_batch(
            candidates=candidates,
            candidate_event_ball_results=event_results,
        )

        # "strong" should come first
        assert result["candidates"][0]["representative_candidate_key"] == "strong"
        assert result["summary"]["total_candidates"] == 2
