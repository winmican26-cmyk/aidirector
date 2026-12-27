"""
FI-7 Candidate Broadcast Payoff Support — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.broadcast_payoff_summary import (
    summarize_broadcast_payoff_inference,
    summarize_candidate_broadcast_payoff_support,
    _extract_conf, _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_bp_ev(score=0.5, label="no_meaningful_broadcast_confirmation", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "broadcast_payoff_confirmation_score": score, "broadcast_payoff_confirmation_label": label, "status_impact": "unchanged"}
    if ck is not None: e["candidate_key"] = ck
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_bp_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "strong_broadcast_payoff_confirmation_count": sum(1 for e in events if e["broadcast_payoff_confirmation_label"] == "strong_broadcast_payoff_confirmation"),
        "moderate_broadcast_payoff_confirmation_count": sum(1 for e in events if e["broadcast_payoff_confirmation_label"] == "moderate_broadcast_payoff_confirmation"),
        "weak_broadcast_payoff_confirmation_count": sum(1 for e in events if e["broadcast_payoff_confirmation_label"] == "weak_broadcast_payoff_confirmation"),
        "possible_hidden_payoff_without_clear_broadcast_support_count": sum(1 for e in events if e["broadcast_payoff_confirmation_label"] == "possible_hidden_payoff_without_clear_broadcast_support"),
        "no_meaningful_broadcast_confirmation_count": sum(1 for e in events if e["broadcast_payoff_confirmation_label"] == "no_meaningful_broadcast_confirmation"),
    }}

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("broadcast_payoff_aware_candidate_confidence",
                c.get("terminal_outcome_aware_candidate_confidence_before_broadcast_payoff", 0)), reverse=True)


class TestCandidateBroadcastPayoffSupport:

    def test_01_strong_confirmation_boosts_confidence(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_bp_ev(score=0.80, label="strong_broadcast_payoff_confirmation", ck="cand_001")] * 2
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_02_weak_no_confirmation_penalizes(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_bp_ev(score=0.10, label="no_meaningful_broadcast_confirmation", ck="cand_001")] * 4
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] < 0.0

    def test_03_dominant_label_selected(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_bp_ev(score=0.70, label="strong_broadcast_payoff_confirmation", ck="cand_001")] * 2 + \
              [_make_bp_ev(score=0.30, label="weak_broadcast_payoff_confirmation", ck="cand_001")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["dominant_broadcast_payoff_label"] == "strong_broadcast_payoff_confirmation"
        assert c["strong_broadcast_payoff_confirmation_count"] == 2

    def test_04_aggregation_formula_correct(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_bp_ev(score=0.80, label="strong_broadcast_payoff_confirmation", ck="cand_001"),
            _make_bp_ev(score=0.50, label="moderate_broadcast_payoff_confirmation", ck="cand_001"),
            _make_bp_ev(score=0.30, label="weak_broadcast_payoff_confirmation", ck="cand_001"),
        ]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["strong_broadcast_payoff_confirmation_count"] == 1
        assert c["moderate_broadcast_payoff_confirmation_count"] == 1
        assert c["weak_broadcast_payoff_confirmation_count"] == 1
        assert 0.0 <= c["candidate_broadcast_payoff_support_score"] <= 1.0

    def test_05_hard_rules_fire(self):
        """Hard Rule 1: >50% none/hidden → penalty."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_bp_ev(score=0.10, label="no_meaningful_broadcast_confirmation", ck="cand_001"),
            _make_bp_ev(score=0.10, label="no_meaningful_broadcast_confirmation", ck="cand_001"),
            _make_bp_ev(score=0.10, label="possible_hidden_payoff_without_clear_broadcast_support", ck="cand_001"),
        ]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] < 0.0

    def test_06_hidden_payoff_not_over_crushed(self):
        """possible_hidden_payoff_without_clear_broadcast_support should not be heavily penalized alone."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.50)]
        # Mix hidden with weak and moderate to avoid Hard Rule 1
        evs = [
            _make_bp_ev(score=0.25, label="possible_hidden_payoff_without_clear_broadcast_support", ck="cand_001"),
            _make_bp_ev(score=0.35, label="weak_broadcast_payoff_confirmation", ck="cand_001"),
            _make_bp_ev(score=0.50, label="moderate_broadcast_payoff_confirmation", ck="cand_001"),
        ]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized — hidden payoff is an honest compromise
        # With mixed signals, adjustment should be neutral or slightly positive
        assert c["broadcast_payoff_confidence_adjustment"] >= -0.05

    def test_07_disabled_mode(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=False)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_bp_ev(score=0.85, label="strong_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_aware_candidate_confidence"] == c["terminal_outcome_aware_candidate_confidence_before_broadcast_payoff"]
        assert c["broadcast_payoff_confidence_adjustment"] == 0.0
        assert c["status_impact"] == "unchanged"

    def test_08_zero_event_handling(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_no_events", conf=0.50)]
        bp_s = _make_bp_summary([])
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["candidate_broadcast_payoff_support_score"] == 0.0
        assert c["broadcast_payoff_aware_candidate_confidence"] == c["terminal_outcome_aware_candidate_confidence_before_broadcast_payoff"]

    def test_09_artifact_written(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_bp_ev(score=0.70, label="strong_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "candidates" in loaded and "summary" in loaded
        finally:
            os.unlink(path)

    def test_10_rationale_honesty(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_bp_ev(score=0.50, label="weak_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "commentary" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_11_deterministic_ordering(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_a", conf=0.60), _make_cand("cand_b", conf=0.50), _make_cand("cand_c", conf=0.70)]
        evs = [_make_bp_ev(score=0.50, label="weak_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        r1 = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        r2 = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_12_clamping_01(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True,
                         broadcast_payoff_adjustment_max_boost=0.14,
                         broadcast_payoff_adjustment_max_penalty=0.20)
        c1 = [_make_cand("cand_high", conf=0.95)]
        e1 = [_make_bp_ev(score=0.90, label="strong_broadcast_payoff_confirmation", ck="cand_high")] * 3
        r1 = summarize_candidate_broadcast_payoff_support(c1, _make_bp_summary(e1), config=cfg)
        assert r1["candidates"][0]["broadcast_payoff_aware_candidate_confidence"] <= 1.0
        c2 = [_make_cand("cand_low", conf=0.10)]
        e2 = [_make_bp_ev(score=0.05, label="no_meaningful_broadcast_confirmation", ck="cand_low")] * 5
        r2 = summarize_candidate_broadcast_payoff_support(c2, _make_bp_summary(e2), config=cfg)
        assert r2["candidates"][0]["broadcast_payoff_aware_candidate_confidence"] >= 0.0

    def test_13_hard_rule_3_strong_fi456_weak_fi7_demote(self):
        """Hard Rule 3: strong FI-4/5/6 but weak FI-7 → demote."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_strong_but_no_confirmation", conf=0.55)]
        evs = [_make_bp_ev(score=0.20, label="weak_broadcast_payoff_confirmation", ck="cand_strong_but_no_confirmation")] * 3
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] < 0.0

    def test_14_downstream_label_correctness(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True,
                         broadcast_payoff_adjustment_max_boost=0.14,
                         broadcast_payoff_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_boost", conf=0.50)]
        eb = [_make_bp_ev(score=0.80, label="strong_broadcast_payoff_confirmation", ck="cand_boost")]
        rb = summarize_candidate_broadcast_payoff_support(cb, _make_bp_summary(eb), config=cfg)
        assert rb["candidates"][0]["status_impact"] == "boosted"
        assert rb["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"
        cp = [_make_cand("cand_pen", conf=0.50)]
        ep = [_make_bp_ev(score=0.10, label="no_meaningful_broadcast_confirmation", ck="cand_pen")] * 4
        rp = summarize_candidate_broadcast_payoff_support(cp, _make_bp_summary(ep), config=cfg)
        assert rp["candidates"][0]["status_impact"] == "ranked_lower"
        assert "weak_broadcast_confirmation" in rp["candidates"][0]["downstream_effect"]
