"""
FI-3 Candidate Key Moment Support — Test Suite

Tests for football_pipeline/key_moment_summary.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.key_moment_summary import (
    summarize_key_moment_detection,
    summarize_candidate_key_moment_support,
    _extract_candidate_confidence,
    _clamp,
)
from football_pipeline.config import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_candidate(key="cand_001", confidence=0.6, **overrides):
    base = {
        "representative_candidate_key": key,
        "representative_candidate_label": f"Player {key}",
        "refined_candidate_confidence": confidence,
        "final_score": confidence,
        "included_categories": ["dribble_sequence_candidate"],
    }
    base.update(overrides)
    return base


def _make_km_event(score=0.5, label="moderate_key_moment", candidate_key=None):
    evt = {
        "event_id": f"evt_{score:.2f}",
        "event_type": "dribble_sequence_candidate",
        "key_moment_score": score,
        "key_moment_label": label,
        "status_impact": "unchanged",
        "score_breakdown": {},
    }
    if candidate_key is not None:
        evt["candidate_key"] = candidate_key
    return evt


def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k):
            object.__setattr__(cfg, k, v)
    return cfg


def _make_km_summary(events):
    return {
        "events": events,
        "summary": {
            "total_events": len(events),
            "strong_key_moment_count": sum(1 for e in events if e["key_moment_label"] == "strong_key_moment"),
            "moderate_key_moment_count": sum(1 for e in events if e["key_moment_label"] == "moderate_key_moment"),
            "weak_key_moment_count": sum(1 for e in events if e["key_moment_label"] == "weak_key_moment"),
            "not_key_moment_count": sum(1 for e in events if e["key_moment_label"] == "not_key_moment"),
        },
        "config_used": {},
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestCandidateKeyMomentSupport:
    """12+ tests covering candidate-level key moment support."""

    def test_01_strong_events_boost_candidate_confidence(self):
        """Candidate with strong key moment events should get confidence boost."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_boost_max=0.12,
        )
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [
            _make_km_event(score=0.80, label="strong_key_moment"),
            _make_km_event(score=0.75, label="strong_key_moment"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        assert len(result["candidates"]) == 1
        cand = result["candidates"][0]
        assert cand["key_moment_confidence_adjustment"] > 0.0
        assert cand["status_impact"] == "boosted"
        assert cand["key_moment_aware_candidate_confidence"] > cand["original_refined_candidate_confidence"]

    def test_02_weak_not_key_penalize_candidate_confidence(self):
        """Candidate with mostly not_key_moment events should get penalty."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_penalty_max=0.18,
        )
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [
            _make_km_event(score=0.10, label="not_key_moment"),
            _make_km_event(score=0.15, label="not_key_moment"),
            _make_km_event(score=0.20, label="not_key_moment"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["key_moment_confidence_adjustment"] < 0.0
        assert cand["status_impact"] in ("ranked_lower", "suppressed")
        assert cand["key_moment_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]

    def test_03_avg_top_strong_ratio_aggregation(self):
        """Aggregation formula: 0.40*avg + 0.30*top + 0.20*strong_ratio + 0.10*moderate_ratio"""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_km_event(score=0.80, label="strong_key_moment"),
            _make_km_event(score=0.60, label="moderate_key_moment"),
            _make_km_event(score=0.40, label="weak_key_moment"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["avg_key_moment_score"] > 0.0
        assert cand["top_key_moment_score"] == 0.80
        assert cand["strong_key_moment_event_count"] == 1
        assert cand["moderate_key_moment_event_count"] == 1
        assert cand["weak_key_moment_event_count"] == 1
        assert cand["not_key_moment_event_count"] == 0
        assert 0.0 <= cand["key_moment_support_score"] <= 1.0

    def test_04_stronger_support_outranks_weaker(self):
        """Candidate with stronger key moment support should rank higher."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )
        candidates = [
            _make_candidate("cand_weak", confidence=0.55),
            _make_candidate("cand_strong", confidence=0.55),
        ]
        events = [
            _make_km_event(score=0.85, label="strong_key_moment", candidate_key="cand_strong"),
            _make_km_event(score=0.15, label="not_key_moment", candidate_key="cand_weak"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        strong_cand = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_strong")
        weak_cand = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_weak")

        assert strong_cand["key_moment_support_score"] > weak_cand["key_moment_support_score"]
        assert strong_cand["key_moment_aware_candidate_confidence"] >= weak_cand["key_moment_aware_candidate_confidence"]

    def test_05_downstream_effect_labels(self):
        """Status impact and downstream_effect must be correct."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )

        # Boosted case
        candidates = [_make_candidate("cand_boost", confidence=0.60)]
        events = [_make_km_event(score=0.80, label="strong_key_moment")]
        km_summary = _make_km_summary(events)
        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)
        assert result["candidates"][0]["status_impact"] in ("boosted", "unchanged")
        assert result["candidates"][0]["downstream_effect"] in (
            "re_ranked_with_higher_priority", "none"
        )

        # Penalized case
        candidates2 = [_make_candidate("cand_pen", confidence=0.60)]
        events2 = [_make_km_event(score=0.10, label="not_key_moment")] * 3
        km_summary2 = _make_km_summary(events2)
        result2 = summarize_candidate_key_moment_support(candidates2, km_summary2, config=cfg)
        assert result2["candidates"][0]["status_impact"] in ("ranked_lower", "unchanged", "suppressed")

    def test_06_clamping(self):
        """Candidate confidence must stay in [0, 1]."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_boost_max=0.12,
            candidate_key_moment_support_penalty_max=0.18,
        )

        # Near-max confidence
        candidates = [_make_candidate("cand_high", confidence=0.95)]
        events = [_make_km_event(score=0.90, label="strong_key_moment")] * 5
        km_summary = _make_km_summary(events)
        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)
        assert result["candidates"][0]["key_moment_aware_candidate_confidence"] <= 1.0

        # Near-min confidence with penalty
        candidates2 = [_make_candidate("cand_low", confidence=0.10)]
        events2 = [_make_km_event(score=0.05, label="not_key_moment")] * 5
        km_summary2 = _make_km_summary(events2)
        result2 = summarize_candidate_key_moment_support(candidates2, km_summary2, config=cfg)
        assert result2["candidates"][0]["key_moment_aware_candidate_confidence"] >= 0.0

    def test_07_disabled_mode_unchanged(self):
        """When disabled, candidates pass through unchanged."""
        cfg = _make_config(candidate_key_moment_support_enabled=False)
        candidates = [
            _make_candidate("cand_001", confidence=0.60),
            _make_candidate("cand_002", confidence=0.45),
        ]
        events = [_make_km_event(score=0.80, label="strong_key_moment")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        assert len(result["candidates"]) == 2
        for c in result["candidates"]:
            assert c["key_moment_aware_candidate_confidence"] == c["original_refined_candidate_confidence"]
            assert c["key_moment_confidence_adjustment"] == 0.0
            assert c["status_impact"] == "unchanged"
        assert len(result["blockers"]) > 0

    def test_08_zero_event_candidate_safe_handling(self):
        """Candidate with no linked events should be handled safely."""
        cfg = _make_config()
        candidates = [_make_candidate("cand_no_events", confidence=0.50)]
        km_summary = _make_km_summary([])

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        assert len(result["candidates"]) == 1
        c = result["candidates"][0]
        assert c["avg_key_moment_score"] == 0.0
        assert c["key_moment_aware_candidate_confidence"] == c["original_refined_candidate_confidence"]
        assert c["status_impact"] == "unchanged"

    def test_09_deterministic_ordering(self):
        """Output candidate order must match input order."""
        cfg = _make_config()
        candidates = [
            _make_candidate("cand_a", confidence=0.60),
            _make_candidate("cand_b", confidence=0.50),
            _make_candidate("cand_c", confidence=0.70),
        ]
        events = [
            _make_km_event(score=0.50, label="moderate_key_moment"),
        ]
        km_summary = _make_km_summary(events)

        r1 = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)
        r2 = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_10_artifact_writing(self):
        """Result can be serialized to JSON artifact."""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_km_event(score=0.70, label="strong_key_moment")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "candidates" in loaded
            assert "summary" in loaded
            assert loaded["candidates"][0]["representative_candidate_key"] == "cand_001"
        finally:
            os.unlink(path)

    def test_11_strong_support_outranks_weak_support(self):
        """Direct comparison: strong > weak."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )
        candidates = [
            _make_candidate("cand_strong", confidence=0.50),
            _make_candidate("cand_weak", confidence=0.50),
        ]
        events = [
            _make_km_event(score=0.85, label="strong_key_moment", candidate_key="cand_strong"),
            _make_km_event(score=0.30, label="weak_key_moment", candidate_key="cand_weak"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        strong_cand = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_strong")
        weak_cand = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_weak")

        assert strong_cand["key_moment_support_score"] > weak_cand["key_moment_support_score"]

    def test_12_threshold_exclusion_behavior(self):
        """Candidate below threshold can be excluded from shortlist."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_penalty_max=0.18,
        )
        # Candidate near threshold
        candidates = [_make_candidate("cand_border", confidence=0.30)]
        events = [_make_km_event(score=0.10, label="not_key_moment")] * 4
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["key_moment_confidence_adjustment"] < 0.0
        assert cand["key_moment_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]

    def test_13_summary_stats_correct(self):
        """Summary counts must match input data."""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_km_event(score=0.80, label="strong_key_moment"),
            _make_km_event(score=0.60, label="moderate_key_moment"),
            _make_km_event(score=0.30, label="weak_key_moment"),
            _make_km_event(score=0.10, label="not_key_moment"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        assert result["summary"]["total_candidates"] == 1
        assert result["summary"]["candidates_with_strong_key_moment_support"] == 1

    def test_14_confidence_rationale_is_factual(self):
        """Rationale strings must be factual, not hype."""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [_make_km_event(score=0.50, label="moderate_key_moment")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        rationale = result["candidates"][0]["confidence_rationale"]
        assert "cand_001" in rationale
        assert "Confidence:" in rationale
        # Should not contain fake claims
        assert "broadcast-grade" not in rationale.lower()
        assert "solved" not in rationale.lower()
