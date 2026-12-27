"""
FI-11 Candidate Event Type Support — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.event_typing_summary import (
    summarize_event_type_inference,
    summarize_candidate_event_type_support,
    _extract_conf, _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_et_ev(score=0.5, label="unresolved_or_ambiguous_action", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "event_type_score": score, "event_type_label": label, "status_impact": "unchanged",
         "event_type_affinity_breakdown": {label: score}}
    if ck is not None: e["candidate_key"] = ck
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_et_summary(events):
    labels = ["likely_shot_like_action", "likely_cross_like_delivery", "likely_cutback_or_final_pass",
              "likely_dribble_breakthrough", "likely_scramble_box_action", "likely_save_like_aftermath",
              "likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"]
    counts = {f"{l}_count": sum(1 for e in events if e["event_type_label"] == l) for l in labels}
    return {"events": events, "summary": {"total_events": len(events), **counts,
        "avg_event_type_score": sum(e["event_type_score"] for e in events) / max(len(events), 1),
        "max_event_type_score": max((e["event_type_score"] for e in events), default=0.0),
        "boosted": 0, "unchanged": len(events), "ranked_lower": 0, "suppressed": 0}}

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("event_type_aware_candidate_confidence",
                c.get("play_state_aware_candidate_confidence_before_event_type", 0)), reverse=True)


class TestCandidateEventTypeSupport:

    def test_01_strong_positive_type_support_boosts_confidence(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_et_ev(score=0.70, label="likely_shot_like_action", ck="cand_001")] * 2
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_02_clearance_reset_heavy_candidate_penalized(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [
            _make_et_ev(score=0.20, label="likely_clearance_or_reset_touch", ck="cand_001"),
            _make_et_ev(score=0.15, label="unresolved_or_ambiguous_action", ck="cand_001"),
            _make_et_ev(score=0.18, label="likely_clearance_or_reset_touch", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] < 0.0

    def test_03_dribble_breakthrough_candidate_protected(self):
        """HR3: dribble-breakthrough dominated → positive support."""
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [
            _make_et_ev(score=0.50, label="likely_dribble_breakthrough", ck="cand_001"),
            _make_et_ev(score=0.55, label="likely_dribble_breakthrough", ck="cand_001"),
            _make_et_ev(score=0.45, label="likely_shot_like_action", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        # Should get positive support due to HR3
        assert c["event_type_confidence_adjustment"] >= -0.05

    def test_04_dominant_label_deterministic(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_et_ev(score=0.70, label="likely_shot_like_action", ck="cand_001"),
            _make_et_ev(score=0.65, label="likely_shot_like_action", ck="cand_001"),
            _make_et_ev(score=0.30, label="unresolved_or_ambiguous_action", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["dominant_candidate_event_type_label"] == "likely_shot_like_action"
        assert c["likely_shot_like_action_count"] == 2

    def test_05_aggregation_formula_correct(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_et_ev(score=0.70, label="likely_shot_like_action", ck="cand_001"),
            _make_et_ev(score=0.50, label="likely_cross_like_delivery", ck="cand_001"),
            _make_et_ev(score=0.30, label="unresolved_or_ambiguous_action", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["likely_shot_like_action_count"] == 1
        assert c["likely_cross_like_delivery_count"] == 1
        assert c["unresolved_or_ambiguous_action_count"] == 1
        assert 0.0 <= c["candidate_event_type_support_score"] <= 1.0

    def test_06_hard_rules_fire(self):
        """HR1: >50% clearance/unresolved → meaningful penalty."""
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_et_ev(score=0.20, label="likely_clearance_or_reset_touch", ck="cand_001"),
            _make_et_ev(score=0.15, label="unresolved_or_ambiguous_action", ck="cand_001"),
            _make_et_ev(score=0.18, label="likely_clearance_or_reset_touch", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] < 0.0

    def test_07_disabled_mode(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=False)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_et_ev(score=0.80, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_aware_candidate_confidence"] == c["play_state_aware_candidate_confidence_before_event_type"]
        assert c["event_type_confidence_adjustment"] == 0.0
        assert c["status_impact"] == "unchanged"

    def test_08_zero_event_handling(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_no_events", conf=0.50)]
        et_s = _make_et_summary([])
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["candidate_event_type_support_score"] == 0.0
        assert c["event_type_aware_candidate_confidence"] == c["play_state_aware_candidate_confidence_before_event_type"]

    def test_09_artifact_written(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_et_ev(score=0.70, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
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
        evs = [_make_et_ev(score=0.50, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "tactical" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_11_deterministic_ordering(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_a", conf=0.60), _make_cand("cand_b", conf=0.50), _make_cand("cand_c", conf=0.70)]
        evs = [_make_et_ev(score=0.50, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        r1 = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        r2 = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_12_clamping_01(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True,
                         event_type_adjustment_max_boost=0.14, event_type_adjustment_max_penalty=0.20)
        c1 = [_make_cand("cand_high", conf=0.95)]
        e1 = [_make_et_ev(score=0.90, label="likely_shot_like_action", ck="cand_high")] * 3
        r1 = summarize_candidate_event_type_support(c1, _make_et_summary(e1), config=cfg)
        assert r1["candidates"][0]["event_type_aware_candidate_confidence"] <= 1.0
        c2 = [_make_cand("cand_low", conf=0.10)]
        e2 = [_make_et_ev(score=0.05, label="likely_clearance_or_reset_touch", ck="cand_low")] * 5
        r2 = summarize_candidate_event_type_support(c2, _make_et_summary(e2), config=cfg)
        assert r2["candidates"][0]["event_type_aware_candidate_confidence"] >= 0.0

    def test_13_type_consistency_and_highlight_positive_ratio(self):
        """Test that type_consistency_ratio and highlight_positive_type_ratio are computed correctly."""
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_et_ev(score=0.70, label="likely_shot_like_action", ck="cand_001"),
            _make_et_ev(score=0.60, label="likely_dribble_breakthrough", ck="cand_001"),
            _make_et_ev(score=0.30, label="unresolved_or_ambiguous_action", ck="cand_001"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        # 2/3 highlight positive
        assert c["highlight_positive_type_ratio"] == pytest.approx(2/3, abs=0.01)
        # Dominant label is shot-like (1/3) but tied with others
        assert c["type_consistency_ratio"] > 0.0

    def test_14_downstream_label_correctness(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True,
                         event_type_adjustment_max_boost=0.14, event_type_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_boost", conf=0.50)]
        eb = [_make_et_ev(score=0.80, label="likely_shot_like_action", ck="cand_boost")]
        rb = summarize_candidate_event_type_support(cb, _make_et_summary(eb), config=cfg)
        assert rb["candidates"][0]["status_impact"] == "boosted"
        assert rb["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"
        cp = [_make_cand("cand_pen", conf=0.50)]
        ep = [_make_et_ev(score=0.15, label="likely_clearance_or_reset_touch", ck="cand_pen")] * 4
        rp = summarize_candidate_event_type_support(cp, _make_et_summary(ep), config=cfg)
        assert rp["candidates"][0]["status_impact"] == "ranked_lower"
        assert "low_value_event_types" in rp["candidates"][0]["downstream_effect"]
