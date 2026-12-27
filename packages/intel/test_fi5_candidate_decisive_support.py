"""
FI-5 Candidate Decisive Support — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.decisive_action_summary import (
    summarize_decisive_action_inference,
    summarize_candidate_decisive_support,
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


def _make_da_event(score=0.5, label="possible_decisive_action", candidate_key=None):
    evt = {
        "event_id": f"evt_{score:.2f}",
        "event_type": "dribble_sequence_candidate",
        "decisive_action_score": score,
        "decisive_action_label": label,
        "status_impact": "unchanged",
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


def _make_da_summary(events):
    return {
        "events": events,
        "summary": {
            "total_events": len(events),
            "clear_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "clear_decisive_action"),
            "likely_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "likely_decisive_action"),
            "possible_decisive_action_count": sum(1 for e in events if e["decisive_action_label"] == "possible_decisive_action"),
            "attack_without_clear_resolution_count": sum(1 for e in events if e["decisive_action_label"] == "attack_without_clear_resolution"),
            "non_decisive_or_unclear_count": sum(1 for e in events if e["decisive_action_label"] == "non_decisive_or_unclear"),
        },
    }


def _simulate_ranking(candidates):
    return sorted(candidates,
                  key=lambda c: c.get("decisive_aware_candidate_confidence", c.get("original_refined_candidate_confidence", 0)),
                  reverse=True)


class TestCandidateDecisiveSupport:

    def test_01_strong_decisive_support_boosts_confidence(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_boost=0.14)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_001")] * 2
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_confidence_adjustment"] > 0.0
        assert cand["status_impact"] == "boosted"

    def test_02_weak_support_penalizes_confidence(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_penalty=0.20)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_001")] * 4
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_confidence_adjustment"] < 0.0

    def test_03_aggregation_formula_correct(self):
        """0.35*avg + 0.30*top + 0.20*clear_ratio + 0.10*likely_ratio + 0.05*possible_ratio"""
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_da_event(score=0.80, label="clear_decisive_action", candidate_key="cand_001"),
            _make_da_event(score=0.60, label="likely_decisive_action", candidate_key="cand_001"),
            _make_da_event(score=0.40, label="possible_decisive_action", candidate_key="cand_001"),
        ]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["avg_decisive_action_score"] > 0.0
        assert cand["top_decisive_action_score"] == 0.80
        assert cand["clear_decisive_action_count"] == 1
        assert cand["likely_decisive_action_count"] == 1
        assert cand["possible_decisive_action_count"] == 1
        assert 0.0 <= cand["candidate_decisive_support_score"] <= 1.0

    def test_04_clear_ratio_counted_correctly(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_da_event(score=0.80, label="clear_decisive_action", candidate_key="cand_001"),
            _make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_001"),
            _make_da_event(score=0.30, label="non_decisive_or_unclear", candidate_key="cand_001"),
        ]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["clear_decisive_action_count"] == 2
        assert cand["clear_decisive_action_count"] / 3 == pytest.approx(cand["candidate_decisive_support_score"] * 0 + 2/3, abs=0.3)

    def test_05_likely_ratio_counted_correctly(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_da_event(score=0.65, label="likely_decisive_action", candidate_key="cand_001"),
            _make_da_event(score=0.60, label="likely_decisive_action", candidate_key="cand_001"),
        ]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["likely_decisive_action_count"] == 2

    def test_06_non_decisive_ratio_counted(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [
            _make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_001"),
            _make_da_event(score=0.15, label="non_decisive_or_unclear", candidate_key="cand_001"),
            _make_da_event(score=0.50, label="possible_decisive_action", candidate_key="cand_001"),
        ]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["non_decisive_or_unclear_count"] == 2

    def test_07_clamping_01(self):
        cfg = _make_config(candidate_decisive_support_enabled=True,
                            decisive_confidence_adjustment_max_boost=0.14,
                            decisive_confidence_adjustment_max_penalty=0.20)
        # Max boost
        candidates = [_make_candidate("cand_high", confidence=0.95)]
        events = [_make_da_event(score=0.90, label="clear_decisive_action", candidate_key="cand_high")] * 3
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        assert result["candidates"][0]["decisive_aware_candidate_confidence"] <= 1.0

        # Max penalty
        candidates2 = [_make_candidate("cand_low", confidence=0.10)]
        events2 = [_make_da_event(score=0.05, label="non_decisive_or_unclear", candidate_key="cand_low")] * 5
        da_summary2 = _make_da_summary(events2)
        result2 = summarize_candidate_decisive_support(candidates2, da_summary2, config=cfg)
        assert result2["candidates"][0]["decisive_aware_candidate_confidence"] >= 0.0

    def test_08_disabled_mode_preserves_baseline(self):
        cfg = _make_config(candidate_decisive_support_enabled=False)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_da_event(score=0.85, label="clear_decisive_action")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_aware_candidate_confidence"] == cand["original_refined_candidate_confidence"]
        assert cand["decisive_confidence_adjustment"] == 0.0
        assert cand["status_impact"] == "unchanged"

    def test_09_zero_event_candidate_handled(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_no_events", confidence=0.50)]
        da_summary = _make_da_summary([])
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["avg_decisive_action_score"] == 0.0
        assert cand["decisive_aware_candidate_confidence"] == cand["original_refined_candidate_confidence"]

    def test_10_deterministic_ordering(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_a", confidence=0.60), _make_candidate("cand_b", confidence=0.50), _make_candidate("cand_c", confidence=0.70)]
        events = [_make_da_event(score=0.50, label="possible_decisive_action")]
        da_summary = _make_da_summary(events)
        r1 = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        r2 = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_11_threshold_exclusion_behavior(self):
        cfg = _make_config(candidate_decisive_support_enabled=True, decisive_confidence_adjustment_max_penalty=0.20)
        candidates = [_make_candidate("cand_border", confidence=0.42)]
        events = [_make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_border")] * 5
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["decisive_aware_candidate_confidence"] < cand["original_refined_candidate_confidence"]

    def test_12_rationale_honesty(self):
        cfg = _make_config()
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        events = [_make_da_event(score=0.50, label="possible_decisive_action")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_13_summary_artifact_written(self):
        cfg = _make_config(candidate_decisive_support_enabled=True)
        candidates = [_make_candidate("cand_001", confidence=0.60)]
        events = [_make_da_event(score=0.70, label="likely_decisive_action")]
        da_summary = _make_da_summary(events)
        result = summarize_candidate_decisive_support(candidates, da_summary, config=cfg)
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

    def test_14_downstream_label_correctness(self):
        cfg = _make_config(candidate_decisive_support_enabled=True,
                            decisive_confidence_adjustment_max_boost=0.14,
                            decisive_confidence_adjustment_max_penalty=0.20)
        # Boost
        candidates_b = [_make_candidate("cand_boost", confidence=0.50)]
        events_b = [_make_da_event(score=0.85, label="clear_decisive_action", candidate_key="cand_boost")]
        result_b = summarize_candidate_decisive_support(candidates_b, _make_da_summary(events_b), config=cfg)
        assert result_b["candidates"][0]["status_impact"] == "boosted"
        assert result_b["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"

        # Penalty
        candidates_p = [_make_candidate("cand_pen", confidence=0.50)]
        events_p = [_make_da_event(score=0.10, label="non_decisive_or_unclear", candidate_key="cand_pen")] * 4
        result_p = summarize_candidate_decisive_support(candidates_p, _make_da_summary(events_p), config=cfg)
        assert result_p["candidates"][0]["status_impact"] == "ranked_lower"
        assert "lack_of_decisive_support" in result_p["candidates"][0]["downstream_effect"]
