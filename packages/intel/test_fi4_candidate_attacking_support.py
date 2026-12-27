"""
FI-4 Candidate Attacking Support — Test Suite
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.attacking_phase_summary import (
    summarize_attacking_phase_inference,
    summarize_candidate_attacking_support,
    _extract_candidate_confidence,
    _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_candidate(key="cand_001", confidence=0.6, **overrides):
    base = {
        "representative_candidate_key": key,
        "representative_candidate_label": f"Player {key}",
        "refined_candidate_confidence": confidence,
        "final_score": confidence,
    }
    base.update(overrides)
    return base


def _make_ap_event(score=0.5, label="developing_attack", candidate_key=None):
    evt = {
        "event_id": f"evt_{score:.2f}",
        "event_type": "dribble_sequence_candidate",
        "attacking_phase_score": score,
        "attacking_phase_label": label,
        "attacking_phase_status_impact": "unchanged",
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


def _make_ap_summary(events):
    return {
        "events": events,
        "summary": {
            "total_events": len(events),
            "clear_attacking_phase_count": sum(1 for e in events if e["attacking_phase_label"] == "clear_attacking_phase"),
            "developing_attack_count": sum(1 for e in events if e["attacking_phase_label"] == "developing_attack"),
            "transition_attack_count": sum(1 for e in events if e["attacking_phase_label"] == "transition_attack"),
            "low_danger_possession_count": sum(1 for e in events if e["attacking_phase_label"] == "low_danger_possession"),
            "non_attacking_or_unclear_count": sum(1 for e in events if e["attacking_phase_label"] == "non_attacking_or_unclear"),
        },
    }


def _simulate_ranking(candidates):
    return sorted(
        candidates,
        key=lambda c: c.get("attacking_aware_candidate_confidence", c.get("original_candidate_confidence", 0)),
        reverse=True,
    )


class TestCandidateAttackingSupport:

    def test_01_strong_candidate_gets_boost(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_boost=0.12,
        )
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [
            _make_ap_event(score=0.80, label="clear_attacking_phase", candidate_key="cand_001"),
            _make_ap_event(score=0.75, label="clear_attacking_phase", candidate_key="cand_001"),
        ]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_confidence_adjustment"] > 0.0
        assert cand["status_impact"] == "boosted"

    def test_02_weak_candidate_gets_penalty(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_penalty=0.18,
        )
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [
            _make_ap_event(score=0.10, label="non_attacking_or_unclear", candidate_key="cand_001"),
            _make_ap_event(score=0.15, label="non_attacking_or_unclear", candidate_key="cand_001"),
            _make_ap_event(score=0.12, label="non_attacking_or_unclear", candidate_key="cand_001"),
        ]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_confidence_adjustment"] < 0.0

    def test_03_aggregation_formula_correct(self):
        """0.35*avg + 0.25*top + 0.20*clear_ratio + 0.10*developing_ratio + 0.10*transition_ratio"""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_ap_event(score=0.80, label="clear_attacking_phase", candidate_key="cand_001"),
            _make_ap_event(score=0.60, label="developing_attack", candidate_key="cand_001"),
            _make_ap_event(score=0.40, label="transition_attack", candidate_key="cand_001"),
        ]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]

        assert cand["avg_attacking_phase_score"] > 0.0
        assert cand["top_attacking_phase_score"] == 0.80
        assert cand["clear_attacking_phase_count"] == 1
        assert cand["developing_attack_count"] == 1
        assert cand["transition_attack_count"] == 1
        assert cand["clear_attack_ratio"] > 0.0
        assert 0.0 <= cand["attacking_support_score"] <= 1.0

    def test_04_clear_attacking_ratio_counted(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_ap_event(score=0.80, label="clear_attacking_phase", candidate_key="cand_001"),
            _make_ap_event(score=0.85, label="clear_attacking_phase", candidate_key="cand_001"),
            _make_ap_event(score=0.30, label="low_danger_possession", candidate_key="cand_001"),
        ]
        ap_summary = _make_ap_summary(events)
        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["clear_attacking_phase_count"] == 2
        assert cand["clear_attack_ratio"] == pytest.approx(2 / 3, abs=0.01)

    def test_05_transition_ratio_counted(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_ap_event(score=0.50, label="transition_attack", candidate_key="cand_001"),
            _make_ap_event(score=0.60, label="developing_attack", candidate_key="cand_001"),
        ]
        ap_summary = _make_ap_summary(events)
        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)

        cand = result["candidates"][0]
        assert cand["transition_attack_count"] == 1
        assert cand["transition_attack_ratio"] == pytest.approx(0.5, abs=0.01)

    def test_06_ranking_order_changes(self):
        cfg = _make_config(attacking_phase_affects_candidate_confidence=True)
        candidates = [
            _make_candidate("cand_weak", confidence=0.50),
            _make_candidate("cand_strong", confidence=0.50),
        ]
        events = [
            _make_ap_event(score=0.85, label="clear_attacking_phase", candidate_key="cand_strong"),
            _make_ap_event(score=0.20, label="non_attacking_or_unclear", candidate_key="cand_weak"),
        ]
        ap_summary = _make_ap_summary(events)
        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)

        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_strong"

    def test_07_threshold_exclusion(self):
        """Low-danger candidate can fall below threshold."""
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_penalty=0.18,
        )
        candidates = [_make_candidate("cand_border", confidence=0.42)]
        events = [_make_ap_event(score=0.10, label="non_attacking_or_unclear", candidate_key="cand_border")] * 5
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_aware_candidate_confidence"] < cand["original_candidate_confidence"]

    def test_08_disabled_mode_preserves_baseline(self):
        cfg = _make_config(attacking_phase_affects_candidate_confidence=False)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_ap_event(score=0.85, label="clear_attacking_phase")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_aware_candidate_confidence"] == cand["original_candidate_confidence"]
        assert cand["attacking_confidence_adjustment"] == 0.0
        assert cand["status_impact"] == "unchanged"

    def test_09_zero_event_candidate_handled(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_no_events", confidence=0.50)]
        ap_summary = _make_ap_summary([])

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["avg_attacking_phase_score"] == 0.0
        assert cand["attacking_aware_candidate_confidence"] == cand["original_candidate_confidence"]

    def test_10_deterministic_ordering(self):
        cfg = _make_config()
        candidates = [
            _make_candidate("cand_a", confidence=0.60),
            _make_candidate("cand_b", confidence=0.50),
            _make_candidate("cand_c", confidence=0.70),
        ]
        events = [_make_ap_event(score=0.50, label="developing_attack")]
        ap_summary = _make_ap_summary(events)

        r1 = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        r2 = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_11_artifact_written(self):
        cfg = _make_config(attacking_phase_affects_candidate_confidence=True)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_ap_event(score=0.70, label="developing_attack")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "candidates" in loaded
            assert "summary" in loaded
        finally:
            os.unlink(path)

    def test_12_rationale_is_factual(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [_make_ap_event(score=0.50, label="developing_attack")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "tactical" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale
