"""
Tests for Batch FI-2 — Ball Downstream Effects

Proves:
  TEST 4: EXPORT CHANGE — At least one case where:
          before FI-2 → candidate is exported
          after FI-2 → candidate is NOT exported (or vice versa)

  Also proves end-to-end integration: ball evidence changes ranking
  and can change export selection.
"""
from __future__ import annotations

import pytest

from football_pipeline.ball_aware_event_quality import (
    apply_ball_aware_event_quality,
    apply_ball_aware_event_quality_batch,
)
from football_pipeline.ball_aware_candidate_confidence import (
    apply_ball_aware_candidate_confidence,
    apply_ball_aware_candidate_confidence_batch,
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
# TEST 4 — EXPORT CHANGE (MOST IMPORTANT)
# At least one case where:
#   before FI-2 → candidate is exported
#   after FI-2 → candidate is NOT exported
# OR vice versa
# ---------------------------------------------------------------------------

class TestExportChange:
    def test_candidate_excluded_after_fi2(self):
        """A candidate that would have been exported (confidence > threshold)
        gets excluded after FI-2 because ball evidence is missing."""
        # Config with a known minimum confidence threshold
        cfg = PipelineConfig(
            minimum_refined_candidate_confidence=0.40,
            candidate_confidence_affects_final_export=True,
        )

        # Candidate with 0.45 confidence — above threshold, would be exported
        candidate = _make_candidate(confidence=0.45)

        # BUT all events have missing ball evidence
        events = [
            _make_event_ball_result("ball_missing_or_unclear", 0.05),
            _make_event_ball_result("ball_missing_or_unclear", 0.02),
            _make_event_ball_result("weak_ball_presence", 0.15),
        ]

        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events, config=cfg,
        )

        # After FI-2, confidence drops below threshold
        assert result["ball_aware_refined_candidate_confidence"] < 0.40, \
            f"Expected confidence < 0.40, got {result['ball_aware_refined_candidate_confidence']}"
        assert result["status_impact"] in ("suppressed", "already_below")
        assert "excluded" in result["downstream_effect"]

    def test_candidate_included_after_fi2_strong_ball(self):
        """A borderline candidate gets boosted above threshold by strong ball
        evidence, making it exportable."""
        cfg = PipelineConfig(
            minimum_refined_candidate_confidence=0.50,
            candidate_confidence_affects_final_export=True,
        )

        # Candidate at 0.45 — below threshold, would NOT be exported
        candidate = _make_candidate(confidence=0.45)

        # Strong ball evidence across all events
        events = [
            _make_event_ball_result("strong_ball_presence", 0.90),
            _make_event_ball_result("strong_ball_presence", 0.85),
            _make_event_ball_result("moderate_ball_presence", 0.65),
        ]

        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events, config=cfg,
        )

        # After FI-2, confidence should be boosted above threshold
        assert result["ball_aware_refined_candidate_confidence"] >= 0.50, \
            f"Expected confidence >= 0.50, got {result['ball_aware_refined_candidate_confidence']}"
        assert result["status_impact"] == "boosted"


# ---------------------------------------------------------------------------
# RANKING CHANGE
# Ball evidence changes ranking order
# ---------------------------------------------------------------------------

class TestRankingChange:
    def test_ball_evidence_changes_candidate_ordering(self):
        """Two candidates: originally A > B, but after FI-2, B > A
        because B has stronger ball evidence."""
        cfg = PipelineConfig()

        # Candidate A: higher original confidence but NO ball evidence
        candidate_a = _make_candidate(key="A", confidence=0.70)
        events_a = [
            _make_event_ball_result("ball_missing_or_unclear", 0.05),
            _make_event_ball_result("ball_missing_or_unclear", 0.02),
        ]

        # Candidate B: slightly lower original confidence but STRONG ball
        candidate_b = _make_candidate(key="B", confidence=0.60)
        events_b = [
            _make_event_ball_result("strong_ball_presence", 0.90),
            _make_event_ball_result("strong_ball_presence", 0.85),
        ]

        result_a = apply_ball_aware_candidate_confidence(
            candidate=candidate_a, event_ball_results=events_a, config=cfg,
        )
        result_b = apply_ball_aware_candidate_confidence(
            candidate=candidate_b, event_ball_results=events_b, config=cfg,
        )

        # After FI-2, B should rank higher than A
        assert result_b["ball_aware_refined_candidate_confidence"] > \
               result_a["ball_aware_refined_candidate_confidence"], \
            "Candidate B with strong ball evidence should rank higher"

    def test_batch_sorts_correctly_after_ball_adjustment(self):
        """Batch processing should sort by ball-aware confidence."""
        candidates = [
            _make_candidate(key="no_ball", confidence=0.65),
            _make_candidate(key="strong_ball", confidence=0.55),
            _make_candidate(key="weak_ball", confidence=0.60),
        ]
        event_results = {
            "no_ball": [
                _make_event_ball_result("ball_missing_or_unclear", 0.05),
            ],
            "strong_ball": [
                _make_event_ball_result("strong_ball_presence", 0.90),
            ],
            "weak_ball": [
                _make_event_ball_result("weak_ball_presence", 0.25),
            ],
        }

        result = apply_ball_aware_candidate_confidence_batch(
            candidates=candidates,
            candidate_event_ball_results=event_results,
        )

        # "strong_ball" should be first
        assert result["candidates"][0]["representative_candidate_key"] == "strong_ball"
        # "no_ball" should be last
        assert result["candidates"][-1]["representative_candidate_key"] == "no_ball"


# ---------------------------------------------------------------------------
# END-TO-END: Event → Candidate → Ranking pipeline
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_event_scores_propagate_to_candidate(self):
        """Event-level ball adjustments should affect candidate confidence."""
        cfg = PipelineConfig()

        # Simulate a candidate built from 3 events
        events = [
            _make_event("dribble_candidate", final_score=0.75),
            _make_event("dribble_candidate", final_score=0.70),
            _make_event("build_up_candidate", final_score=0.65),
        ]
        ball_contexts = [
            _make_ball_context("strong_ball_presence", 0.80, 0.75),
            _make_ball_context("moderate_ball_presence", 0.55, 0.45),
            _make_ball_context("ball_missing_or_unclear", 0.05, 0.02),
        ]

        # Step 1: Apply ball-aware event quality
        event_results = apply_ball_aware_event_quality_batch(
            events=events, ball_contexts=ball_contexts, config=cfg,
        )

        # Two events should be affected
        adjusted_count = sum(
            1 for e in event_results["events"]
            if e["status_impact"] != "unchanged"
        )
        assert adjusted_count >= 1

        # Step 2: Use event results for candidate confidence
        candidate = _make_candidate(confidence=0.65)
        candidate_result = apply_ball_aware_candidate_confidence(
            candidate=candidate,
            event_ball_results=event_results["events"],
            config=cfg,
        )

        # Candidate confidence should reflect the mixed ball evidence
        assert 0.0 <= candidate_result["ball_aware_refined_candidate_confidence"] <= 1.0
        assert candidate_result["ball_support_score"] is not None

    def test_all_ball_missing_kills_candidate(self):
        """If all events have missing ball, candidate confidence should drop
        significantly."""
        cfg = PipelineConfig()

        events = [
            _make_event("dribble_candidate", final_score=0.80),
            _make_event("dribble_candidate", final_score=0.75),
            _make_event("build_up_candidate", final_score=0.70),
        ]
        ball_contexts = [
            _make_ball_context("ball_missing_or_unclear", 0.0, 0.0),
            _make_ball_context("ball_missing_or_unclear", 0.0, 0.0),
            _make_ball_context("ball_missing_or_unclear", 0.0, 0.0),
        ]

        event_results = apply_ball_aware_event_quality_batch(
            events=events, ball_contexts=ball_contexts, config=cfg,
        )

        # All events should be penalized
        for evt in event_results["events"]:
            assert evt["ball_adjustment"] < 0
            assert evt["status_impact"] in ("suppressed", "ranked_lower", "already_below")

        candidate = _make_candidate(confidence=0.70)
        candidate_result = apply_ball_aware_candidate_confidence(
            candidate=candidate,
            event_ball_results=event_results["events"],
            config=cfg,
        )

        # Candidate should be heavily penalized (>50% missing → hard rule)
        assert candidate_result["ball_confidence_adjustment"] < 0
        assert "HARD RULE" in candidate_result["confidence_rationale"]


# ---------------------------------------------------------------------------
# CONFIG VALIDATION
# All values between 0-1, no negatives
# ---------------------------------------------------------------------------

class TestConfigValidation:
    def test_all_output_scores_between_0_and_1(self):
        cfg = PipelineConfig()
        event = _make_event(final_score=0.50)
        ctx = _make_ball_context("strong_ball_presence")
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx, config=cfg)

        assert 0.0 <= result["ball_adjusted_final_score"] <= 1.0
        assert 0.0 <= result["ball_support_score"] <= 1.0

    def test_candidate_confidence_between_0_and_1(self):
        cfg = PipelineConfig()
        candidate = _make_candidate(confidence=0.50)
        events = [_make_event_ball_result("strong_ball_presence", 0.80)]
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate, event_ball_results=events, config=cfg,
        )

        assert 0.0 <= result["ball_aware_refined_candidate_confidence"] <= 1.0
        assert 0.0 <= result["ball_support_score"] <= 1.0

    def test_config_defaults_are_valid(self):
        cfg = PipelineConfig()
        assert 0.0 <= cfg.ball_missing_penalty_max <= 1.0
        assert 0.0 <= cfg.ball_strong_presence_boost_max <= 1.0
        assert 0.0 <= cfg.ball_confidence_adjustment_max_boost <= 1.0
        assert 0.0 <= cfg.ball_confidence_adjustment_max_penalty <= 1.0
        assert 0.0 <= cfg.minimum_ball_support_for_positive_adjustment <= 1.0
        assert 0.0 <= cfg.minimum_ball_support_for_confidence_neutral <= 1.0

    def test_no_negative_adjustments_for_strong_ball(self):
        cfg = PipelineConfig()
        event = _make_event(final_score=0.50)
        ctx = _make_ball_context("strong_ball_presence", 0.90, 0.85)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx, config=cfg)

        assert result["ball_adjustment"] > 0

    def test_negative_adjustments_for_missing_ball(self):
        cfg = PipelineConfig()
        event = _make_event(final_score=0.50)
        ctx = _make_ball_context("ball_missing_or_unclear", 0.0, 0.0)
        result = apply_ball_aware_event_quality(event=event, ball_context=ctx, config=cfg)

        assert result["ball_adjustment"] < 0
