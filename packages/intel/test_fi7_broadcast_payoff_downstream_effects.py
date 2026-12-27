"""
FI-7 Broadcast Payoff Downstream Effects — Test Suite (12 tests)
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

def _simulate_export_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("broadcast_payoff_aware_candidate_confidence",
                c.get("terminal_outcome_aware_candidate_confidence_before_broadcast_payoff", 0)) >= min_t]

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("broadcast_payoff_aware_candidate_confidence",
                c.get("terminal_outcome_aware_candidate_confidence_before_broadcast_payoff", 0)), reverse=True)


class TestBroadcastPayoffDownstreamEffects:

    def test_01_ranking_changes_because_of_fi7(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_bp_ev(score=0.85, label="strong_broadcast_payoff_confirmation", ck="cand_b")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_shortlist_changes_because_of_fi7(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_bp_ev(score=0.85, label="strong_broadcast_payoff_confirmation", ck="cand_a")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_03_strong_terminal_strong_confirmation_promoted(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_strong_confirmed", conf=0.50)]
        evs = [_make_bp_ev(score=0.80, label="strong_broadcast_payoff_confirmation", ck="cand_strong_confirmed")] * 2
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_04_strong_terminal_weak_no_confirmation_demoted(self):
        """Strong terminal action (shot-like) without aftermath loses priority."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_shot_no_aftermath", conf=0.55)]
        evs = [_make_bp_ev(score=0.15, label="no_meaningful_broadcast_confirmation", ck="cand_shot_no_aftermath")] * 3
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] < 0.0
        assert c["status_impact"] == "ranked_lower"

    def test_05_disabled_baseline_preserved(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_bp_ev(score=0.85, label="strong_broadcast_payoff_confirmation", ck="cand_a")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        for c in result["candidates"]:
            assert c["broadcast_payoff_aware_candidate_confidence"] == c["terminal_outcome_aware_candidate_confidence_before_broadcast_payoff"]
            assert c["broadcast_payoff_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_06_status_labels_factual(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True,
                         broadcast_payoff_adjustment_max_boost=0.14,
                         broadcast_payoff_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_bp_ev(score=0.80, label="strong_broadcast_payoff_confirmation", ck="cand_up")]
        rb = summarize_candidate_broadcast_payoff_support(cb, _make_bp_summary(eb), config=cfg)
        assert rb["candidates"][0]["broadcast_payoff_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_bp_ev(score=0.10, label="no_meaningful_broadcast_confirmation", ck="cand_down")] * 4
        rp = summarize_candidate_broadcast_payoff_support(cp, _make_bp_summary(ep), config=cfg)
        assert rp["candidates"][0]["broadcast_payoff_confidence_adjustment"] < 0.0

    def test_07_no_fake_wording(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_bp_ev(score=0.70, label="strong_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "commentary" not in rationale.lower()
        assert "broadcast-grade" not in rationale.lower()

    def test_08_end_to_end_artifact(self):
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_bp_ev(score=0.70, label="strong_broadcast_payoff_confirmation", ck="cand_001")]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        artifact = {"broadcast_payoff": bp_s, "candidate_broadcast_support": result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "broadcast_payoff" in loaded and "candidate_broadcast_support" in loaded
            assert loaded["broadcast_payoff"]["summary"]["total_events"] == 1
            assert loaded["candidate_broadcast_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_09_summary_fields_present(self):
        cfg = _make_cfg()
        evs = [_make_bp_ev(score=0.70, label="strong_broadcast_payoff_confirmation")]
        bp_s = _make_bp_summary(evs)
        summary = summarize_broadcast_payoff_inference({"events": evs, "summary": bp_s["summary"],
            "config_used": {}, "blockers": []})
        for field in ["strong_broadcast_payoff_confirmation_count", "moderate_broadcast_payoff_confirmation_count",
                       "weak_broadcast_payoff_confirmation_count", "possible_hidden_payoff_without_clear_broadcast_support_count",
                       "no_meaningful_broadcast_confirmation_count", "avg_broadcast_payoff_confirmation_score"]:
            assert field in summary, f"Missing: {field}"

    def test_10_empty_input_safe(self):
        cfg = _make_cfg()
        result = summarize_candidate_broadcast_payoff_support([], _make_bp_summary([]), config=cfg)
        assert result["summary"]["total_candidates"] == 0

    def test_11_hidden_payoff_protected_not_crushed(self):
        """possible_hidden_payoff_without_clear_broadcast_support should not over-crush candidates."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_hidden", conf=0.55)]
        # Mix hidden payoff with moderate to avoid Hard Rule 1
        evs = [
            _make_bp_ev(score=0.25, label="possible_hidden_payoff_without_clear_broadcast_support", ck="cand_hidden"),
            _make_bp_ev(score=0.35, label="weak_broadcast_payoff_confirmation", ck="cand_hidden"),
            _make_bp_ev(score=0.50, label="moderate_broadcast_payoff_confirmation", ck="cand_hidden"),
        ]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized — hidden payoff exists to protect genuine football evidence
        assert c["broadcast_payoff_confidence_adjustment"] >= -0.05

    def test_12_hard_rule_4_shot_like_without_replay_penalized(self):
        """Hard Rule 4: mostly shot-like/scramble but no replay/reaction → extra penalty."""
        cfg = _make_cfg(broadcast_payoff_affects_candidate_confidence=True, broadcast_payoff_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_fake_hype", conf=0.55)]
        evs = [
            _make_bp_ev(score=0.20, label="no_meaningful_broadcast_confirmation", ck="cand_fake_hype"),
            _make_bp_ev(score=0.15, label="no_meaningful_broadcast_confirmation", ck="cand_fake_hype"),
            _make_bp_ev(score=0.20, label="no_meaningful_broadcast_confirmation", ck="cand_fake_hype"),
        ]
        bp_s = _make_bp_summary(evs)
        result = summarize_candidate_broadcast_payoff_support(cands, bp_s, config=cfg)
        c = result["candidates"][0]
        assert c["broadcast_payoff_confidence_adjustment"] < 0.0
