"""
FI-6 Candidate Terminal Outcome Support — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.terminal_outcome_summary import (
    summarize_terminal_outcome_inference,
    summarize_candidate_terminal_outcome_support,
    _extract_conf, _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_to_ev(score=0.5, label="unresolved_or_ambiguous", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "terminal_outcome_score": score, "terminal_outcome_label": label, "status_impact": "unchanged"}
    if ck is not None: e["candidate_key"] = ck
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_to_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "likely_shot_like_action_count": sum(1 for e in events if e["terminal_outcome_label"] == "likely_shot_like_action"),
        "likely_cross_like_delivery_count": sum(1 for e in events if e["terminal_outcome_label"] == "likely_cross_like_delivery"),
        "likely_cutback_or_final_pass_count": sum(1 for e in events if e["terminal_outcome_label"] == "likely_cutback_or_final_pass"),
        "likely_scramble_or_loose_box_resolution_count": sum(1 for e in events if e["terminal_outcome_label"] == "likely_scramble_or_loose_box_resolution"),
        "likely_clearance_or_deflection_count": sum(1 for e in events if e["terminal_outcome_label"] == "likely_clearance_or_deflection"),
        "unresolved_or_ambiguous_count": sum(1 for e in events if e["terminal_outcome_label"] == "unresolved_or_ambiguous"),
    }}

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("terminal_outcome_aware_candidate_confidence",
                c.get("ball_aware_refined_candidate_confidence_before_terminal_outcome", 0)), reverse=True)


class TestCandidateTerminalOutcomeSupport:

    def test_01_strong_positive_boosts_confidence(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_to_ev(score=0.80, label="likely_shot_like_action", ck="cand_001")] * 2
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_02_clearance_dominated_penalized(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_to_ev(score=0.20, label="likely_clearance_or_deflection", ck="cand_001")] * 4
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] < 0.0

    def test_03_unresolved_dominated_penalized(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_001")] * 5
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] < 0.0

    def test_04_dominant_label_selected(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_to_ev(score=0.70, label="likely_shot_like_action", ck="cand_001")] * 2 + \
              [_make_to_ev(score=0.30, label="unresolved_or_ambiguous", ck="cand_001")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["dominant_terminal_outcome_label"] == "likely_shot_like_action"
        assert c["likely_shot_like_count"] == 2

    def test_05_aggregation_formula_correct(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_to_ev(score=0.80, label="likely_shot_like_action", ck="cand_001"),
            _make_to_ev(score=0.60, label="likely_cutback_or_final_pass", ck="cand_001"),
            _make_to_ev(score=0.40, label="likely_scramble_or_loose_box_resolution", ck="cand_001"),
        ]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["likely_shot_like_count"] == 1
        assert c["likely_cutback_or_final_pass_count"] == 1
        assert c["likely_scramble_or_loose_box_resolution_count"] == 1
        assert 0.0 <= c["candidate_terminal_outcome_support_score"] <= 1.0

    def test_06_ratio_counts_correct(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_to_ev(score=0.80, label="likely_shot_like_action", ck="cand_001"),
            _make_to_ev(score=0.60, label="likely_cross_like_delivery", ck="cand_001"),
            _make_to_ev(score=0.30, label="unresolved_or_ambiguous", ck="cand_001"),
        ]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["likely_shot_like_count"] == 1
        assert c["likely_cross_like_count"] == 1
        assert c["unresolved_or_ambiguous_count"] == 1
        assert c["likely_clearance_or_deflection_count"] == 0

    def test_07_hard_rules_fire(self):
        """Hard Rule 1: >50% clearance/unresolved → extra penalty."""
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True,
                         terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_to_ev(score=0.10, label="likely_clearance_or_deflection", ck="cand_001"),
            _make_to_ev(score=0.10, label="likely_clearance_or_deflection", ck="cand_001"),
            _make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_001"),
        ]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] < 0.0

    def test_08_disabled_mode(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=False)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_to_ev(score=0.85, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_aware_candidate_confidence"] == c["ball_aware_refined_candidate_confidence_before_terminal_outcome"]
        assert c["terminal_outcome_confidence_adjustment"] == 0.0
        assert c["status_impact"] == "unchanged"

    def test_09_zero_event_handling(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_no_events", conf=0.50)]
        to_s = _make_to_summary([])
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["candidate_terminal_outcome_support_score"] == 0.0
        assert c["terminal_outcome_aware_candidate_confidence"] == c["ball_aware_refined_candidate_confidence_before_terminal_outcome"]

    def test_10_artifact_written(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_to_ev(score=0.70, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "candidates" in loaded and "summary" in loaded
        finally:
            os.unlink(path)

    def test_11_rationale_honesty(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_to_ev(score=0.50, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_12_deterministic_ordering(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_a", conf=0.60), _make_cand("cand_b", conf=0.50), _make_cand("cand_c", conf=0.70)]
        evs = [_make_to_ev(score=0.50, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        r1 = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        r2 = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_13_clamping_01(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True,
                         terminal_outcome_adjustment_max_boost=0.14,
                         terminal_outcome_adjustment_max_penalty=0.20)
        # Max boost
        c1 = [_make_cand("cand_high", conf=0.95)]
        e1 = [_make_to_ev(score=0.90, label="likely_shot_like_action", ck="cand_high")] * 3
        r1 = summarize_candidate_terminal_outcome_support(c1, _make_to_summary(e1), config=cfg)
        assert r1["candidates"][0]["terminal_outcome_aware_candidate_confidence"] <= 1.0
        # Max penalty
        c2 = [_make_cand("cand_low", conf=0.10)]
        e2 = [_make_to_ev(score=0.05, label="unresolved_or_ambiguous", ck="cand_low")] * 5
        r2 = summarize_candidate_terminal_outcome_support(c2, _make_to_summary(e2), config=cfg)
        assert r2["candidates"][0]["terminal_outcome_aware_candidate_confidence"] >= 0.0

    def test_14_downstream_label_correctness(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True,
                         terminal_outcome_adjustment_max_boost=0.14,
                         terminal_outcome_adjustment_max_penalty=0.20)
        # Boost
        cb = [_make_cand("cand_boost", conf=0.50)]
        eb = [_make_to_ev(score=0.85, label="likely_shot_like_action", ck="cand_boost")]
        rb = summarize_candidate_terminal_outcome_support(cb, _make_to_summary(eb), config=cfg)
        assert rb["candidates"][0]["status_impact"] == "boosted"
        assert rb["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"
        # Penalty
        cp = [_make_cand("cand_pen", conf=0.50)]
        ep = [_make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_pen")] * 4
        rp = summarize_candidate_terminal_outcome_support(cp, _make_to_summary(ep), config=cfg)
        assert rp["candidates"][0]["status_impact"] == "ranked_lower"
        assert "lack_of_terminal_resolution" in rp["candidates"][0]["downstream_effect"]
