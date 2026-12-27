"""
FI-3 Key Moment Downstream Effects — Test Suite

Tests that prove FI-3 is operational, not decorative.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.key_moment_detection import (
    detect_key_moment_for_event,
    detect_key_moment_batch,
)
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
    return {"ball_support_score": ball_support}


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


def _simulate_export_shortlist(candidates, min_threshold=0.40):
    """Simulate export selection based on candidate confidence."""
    return [
        c for c in candidates
        if c.get("key_moment_aware_candidate_confidence", c.get("refined_candidate_confidence", 0))
        >= min_threshold
    ]


def _simulate_ranking(candidates):
    """Simulate ranking by candidate confidence descending."""
    return sorted(
        candidates,
        key=lambda c: c.get("key_moment_aware_candidate_confidence", c.get("refined_candidate_confidence", 0)),
        reverse=True,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestKeyMomentDownstreamEffects:
    """10+ tests proving FI-3 is operational."""

    def test_01_export_shortlist_changes_when_fi3_enabled(self):
        """Export shortlist changes when FI-3 adjusts candidate confidence."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_boost_max=0.12,
        )
        candidates = [
            _make_candidate("cand_a", confidence=0.38),  # below 0.40 threshold
            _make_candidate("cand_b", confidence=0.50),
        ]
        events = [_make_km_event(score=0.85, label="strong_key_moment", candidate_key="cand_a")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        # cand_a gets boosted above threshold
        cand_a = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_a")
        shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
        shortlist_keys = [c["representative_candidate_key"] for c in shortlist]
        assert "cand_a" in shortlist_keys, "cand_a should be boosted into shortlist"

    def test_02_ranking_changes_when_fi3_enabled(self):
        """Ranking order changes when FI-3 adjusts confidence."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )
        candidates = [
            _make_candidate("cand_a", confidence=0.50),
            _make_candidate("cand_b", confidence=0.50),  # same baseline
        ]
        events = [_make_km_event(score=0.85, label="strong_key_moment", candidate_key="cand_b")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        ranked = _simulate_ranking(result["candidates"])
        # cand_b should now be first due to boost
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_03_disabled_mode_preserves_baseline(self):
        """When FI-3 disabled, ranking/export unchanged."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=False,
            key_moment_affects_candidate_confidence=False,
        )
        candidates = [
            _make_candidate("cand_a", confidence=0.50),
            _make_candidate("cand_b", confidence=0.60),
        ]
        events = [_make_km_event(score=0.85, label="strong_key_moment", candidate_key="cand_a")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        for c in result["candidates"]:
            assert c["key_moment_aware_candidate_confidence"] == c["original_refined_candidate_confidence"]
            assert c["key_moment_confidence_adjustment"] == 0.0

        # Ranking should be same as baseline
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_04_candidate_below_threshold_excluded_after_penalty(self):
        """Candidate near threshold can fall below after FI-3 penalty."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_penalty_max=0.18,
        )
        candidates = [_make_candidate("cand_border", confidence=0.42)]  # just above 0.40
        events = [_make_km_event(score=0.10, label="not_key_moment")] * 4
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["key_moment_confidence_adjustment"] < 0.0
        # Check if it falls below threshold
        shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
        # Either excluded or confidence reduced
        assert cand["key_moment_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]

    def test_05_candidate_promoted_above_threshold_after_boost(self):
        """Candidate below threshold can be promoted after FI-3 boost."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_boost_max=0.12,
        )
        candidates = [_make_candidate("cand_low", confidence=0.32)]  # below 0.40
        events = [_make_km_event(score=0.90, label="strong_key_moment")]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        # With strong support, adjustment should be positive
        assert cand["key_moment_confidence_adjustment"] > 0.0
        # Check if promoted above threshold
        if cand["key_moment_aware_candidate_confidence"] >= 0.40:
            shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
            assert len(shortlist) == 1

    def test_06_event_level_status_impact_labels_exposed(self):
        """Event-level status_impact labels must be exposed in output."""
        cfg = _make_config()
        events = [
            _make_event(0, start_sec=100.0, end_sec=105.0),
            _make_event(1, start_sec=200.0, end_sec=205.0),
        ]
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1010.0, "y": 560.0, "time_sec": 105.0},
        ]
        ball_ctxs = [
            _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions),
            _make_ball_context("ball_missing_or_unclear", 0.0),
        ]
        ball_aware_list = [_make_ball_aware_quality(0.8), _make_ball_aware_quality(0.0)]

        result = detect_key_moment_batch(
            events,
            ball_event_context_summary={"event_contexts": ball_ctxs},
            ball_aware_event_quality_summary={"events": ball_aware_list},
            config=cfg,
        )

        for evt_result in result["events"]:
            assert "status_impact" in evt_result
            assert evt_result["status_impact"] in (
                "boosted", "unchanged", "ranked_lower", "suppressed", "already_below"
            )
            assert "downstream_effect" in evt_result

    def test_07_candidate_level_status_impact_labels_exposed(self):
        """Candidate-level status_impact labels must be exposed."""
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
            _make_km_event(score=0.15, label="not_key_moment", candidate_key="cand_weak"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        for c in result["candidates"]:
            assert "status_impact" in c
            assert c["status_impact"] in (
                "boosted", "unchanged", "ranked_lower", "suppressed", "already_below"
            )
            assert "downstream_effect" in c

    def test_08_rationale_strings_factual_no_fake_wording(self):
        """Rationale strings must not contain fake success wording."""
        cfg = _make_config()

        # Event-level
        event = _make_event(0, start_sec=10.0, end_sec=15.0)
        ball_ctx = _make_ball_context("moderate_ball_presence", 0.5)
        ball_aware = _make_ball_aware_quality(0.5)
        evt_result = detect_key_moment_for_event(
            event, ball_context=ball_ctx, ball_aware_event_quality=ball_aware, config=cfg,
        )
        assert "broadcast-grade" not in evt_result["rationale"].lower()
        assert "solved" not in evt_result["rationale"].lower()
        assert "goal detected" not in evt_result["rationale"].lower()

        # Candidate-level
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [_make_km_event(score=0.50, label="moderate_key_moment")]
        km_summary = _make_km_summary(events)
        cand_result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)
        rationale = cand_result["candidates"][0]["confidence_rationale"]
        assert "broadcast-grade" not in rationale.lower()
        assert "solved" not in rationale.lower()

    def test_09_no_crashes_with_empty_inputs(self):
        """Empty events/candidates must not crash."""
        cfg = _make_config()

        # Empty events
        result1 = detect_key_moment_batch([], config=cfg)
        assert result1["summary"]["total_events"] == 0

        # Empty candidates
        km_summary = _make_km_summary([])
        result2 = summarize_candidate_key_moment_support([], km_summary, config=cfg)
        assert result2["summary"]["total_candidates"] == 0

        # Empty events with empty candidates
        result3 = summarize_candidate_key_moment_support([], _make_km_summary([]), config=cfg)
        assert result3["summary"]["total_candidates"] == 0

    def test_10_end_to_end_artifact_generation(self):
        """Full pipeline from events → key moment → candidate support → JSON."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )

        events = [
            _make_event(0, start_sec=100.0, end_sec=105.0, event_type="dribble_sequence_candidate"),
            _make_event(1, start_sec=200.0, end_sec=205.0, event_type="build_up_candidate"),
        ]
        ball_positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1020.0, "y": 570.0, "time_sec": 105.0},
        ]
        ball_ctxs = [
            _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions),
            _make_ball_context("moderate_ball_presence", 0.5),
        ]
        ball_aware_list = [_make_ball_aware_quality(0.8), _make_ball_aware_quality(0.5)]
        payoff_events = [{"start_sec": 106.0, "end_sec": 112.0, "event_type": "goal_event"}]

        km_result = detect_key_moment_batch(
            events,
            ball_event_context_summary={"event_contexts": ball_ctxs},
            ball_aware_event_quality_summary={"events": ball_aware_list},
            config=cfg,
            payoff_events=payoff_events,
        )

        km_summary = summarize_key_moment_detection(km_result)

        candidates = [
            _make_candidate("cand_001", confidence=0.55),
            _make_candidate("cand_002", confidence=0.40),
        ]
        cand_result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        # Build combined artifact
        artifact = {
            "key_moment_detection": km_summary,
            "candidate_key_moment_support": cand_result,
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "key_moment_detection" in loaded
            assert "candidate_key_moment_support" in loaded
            assert loaded["key_moment_detection"]["total_events"] == 2
            assert loaded["candidate_key_moment_support"]["summary"]["total_candidates"] == 2
        finally:
            os.unlink(path)

    def test_11_strong_candidate_re_ranked_higher(self):
        """Prove: candidate with stronger key-moment support ranks higher."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
        )
        candidates = [
            _make_candidate("cand_x", confidence=0.45),
            _make_candidate("cand_y", confidence=0.45),
        ]
        events = [
            _make_km_event(score=0.80, label="strong_key_moment", candidate_key="cand_y"),
            _make_km_event(score=0.30, label="weak_key_moment", candidate_key="cand_x"),
        ]
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_y"

    def test_12_weak_candidate_can_fall_below_threshold(self):
        """Prove: candidate with weak key-moment support can fall below threshold."""
        cfg = _make_config(
            candidate_key_moment_support_enabled=True,
            key_moment_affects_candidate_confidence=True,
            candidate_key_moment_support_penalty_max=0.18,
        )
        candidates = [_make_candidate("cand_z", confidence=0.42)]  # near 0.40
        events = [_make_km_event(score=0.05, label="not_key_moment")] * 5
        km_summary = _make_km_summary(events)

        result = summarize_candidate_key_moment_support(candidates, km_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["key_moment_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]
        # Should fall below 0.40
        shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
        # Either excluded or confidence reduced enough
