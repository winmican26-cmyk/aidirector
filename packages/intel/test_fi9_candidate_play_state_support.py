"""
FI-9 Candidate Play-State Support — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.play_state_summary import (
    summarize_play_state_inference,
    summarize_candidate_play_state_support,
    _extract_conf, _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_ps_ev(score=0.5, label="unclear_play_state", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "play_state_score": score, "play_state_label": label, "status_impact": "unchanged"}
    if ck is not None: e["candidate_key"] = ck
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_ps_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "clear_open_play_attacking_sequence_count": sum(1 for e in events if e["play_state_label"] == "clear_open_play_attacking_sequence"),
        "transition_from_restart_into_open_play_count": sum(1 for e in events if e["play_state_label"] == "transition_from_restart_into_open_play"),
        "set_piece_or_restart_like_sequence_count": sum(1 for e in events if e["play_state_label"] == "set_piece_or_restart_like_sequence"),
        "stalled_or_reset_phase_count": sum(1 for e in events if e["play_state_label"] == "stalled_or_reset_phase"),
        "unclear_play_state_count": sum(1 for e in events if e["play_state_label"] == "unclear_play_state"),
    }}

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("play_state_aware_candidate_confidence",
                c.get("scoreboard_aware_candidate_confidence_before_play_state", 0)), reverse=True)


class TestCandidatePlayStateSupport:

    def test_01_strong_open_play_support_boosts_confidence(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_ps_ev(score=0.75, label="clear_open_play_attacking_sequence", ck="cand_001")] * 2
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_02_restart_stalled_heavy_candidate_penalized(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [
            _make_ps_ev(score=0.20, label="set_piece_or_restart_like_sequence", ck="cand_001"),
            _make_ps_ev(score=0.15, label="stalled_or_reset_phase", ck="cand_001"),
            _make_ps_ev(score=0.18, label="set_piece_or_restart_like_sequence", ck="cand_001"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_confidence_adjustment"] < 0.0

    def test_03_transition_origin_but_real_attack_protected(self):
        """HR3: transition_from_restart + strong downstream → moderate positive."""
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [
            _make_ps_ev(score=0.50, label="transition_from_restart_into_open_play", ck="cand_001"),
            _make_ps_ev(score=0.55, label="transition_from_restart_into_open_play", ck="cand_001"),
            _make_ps_ev(score=0.45, label="clear_open_play_attacking_sequence", ck="cand_001"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized; transition events are protected
        assert c["play_state_confidence_adjustment"] >= -0.05

    def test_04_dominant_label_deterministic(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_ps_ev(score=0.75, label="clear_open_play_attacking_sequence", ck="cand_001"),
            _make_ps_ev(score=0.70, label="clear_open_play_attacking_sequence", ck="cand_001"),
            _make_ps_ev(score=0.30, label="unclear_play_state", ck="cand_001"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["dominant_play_state_label"] == "clear_open_play_attacking_sequence"
        assert c["clear_open_play_attacking_sequence_count"] == 2

    def test_05_aggregation_formula_correct(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_001"),
            _make_ps_ev(score=0.50, label="transition_from_restart_into_open_play", ck="cand_001"),
            _make_ps_ev(score=0.30, label="unclear_play_state", ck="cand_001"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["clear_open_play_attacking_sequence_count"] == 1
        assert c["transition_from_restart_into_open_play_count"] == 1
        assert c["unclear_play_state_count"] == 1
        assert 0.0 <= c["candidate_play_state_support_score"] <= 1.0

    def test_06_hard_rules_fire(self):
        """HR1: >50% restart/stalled → meaningful penalty."""
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_ps_ev(score=0.20, label="set_piece_or_restart_like_sequence", ck="cand_001"),
            _make_ps_ev(score=0.15, label="stalled_or_reset_phase", ck="cand_001"),
            _make_ps_ev(score=0.18, label="set_piece_or_restart_like_sequence", ck="cand_001"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_confidence_adjustment"] < 0.0

    def test_07_disabled_mode(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=False)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_aware_candidate_confidence"] == c["scoreboard_aware_candidate_confidence_before_play_state"]
        assert c["play_state_confidence_adjustment"] == 0.0
        assert c["status_impact"] == "unchanged"

    def test_08_zero_event_handling(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_no_events", conf=0.50)]
        ps_s = _make_ps_summary([])
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["candidate_play_state_support_score"] == 0.0
        assert c["play_state_aware_candidate_confidence"] == c["scoreboard_aware_candidate_confidence_before_play_state"]

    def test_09_artifact_written(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_ps_ev(score=0.70, label="clear_open_play_attacking_sequence")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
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
        evs = [_make_ps_ev(score=0.50, label="unclear_play_state")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "referee" not in rationale.lower()
        assert "foul" not in rationale.lower()
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_11_deterministic_ordering(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_a", conf=0.60), _make_cand("cand_b", conf=0.50), _make_cand("cand_c", conf=0.70)]
        evs = [_make_ps_ev(score=0.50, label="unclear_play_state")]
        ps_s = _make_ps_summary(evs)
        r1 = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        r2 = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        assert [c["representative_candidate_key"] for c in r1["candidates"]] == \
               [c["representative_candidate_key"] for c in r2["candidates"]]

    def test_12_clamping_01(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True,
                         play_state_adjustment_max_boost=0.14, play_state_adjustment_max_penalty=0.20)
        c1 = [_make_cand("cand_high", conf=0.95)]
        e1 = [_make_ps_ev(score=0.90, label="clear_open_play_attacking_sequence", ck="cand_high")] * 3
        r1 = summarize_candidate_play_state_support(c1, _make_ps_summary(e1), config=cfg)
        assert r1["candidates"][0]["play_state_aware_candidate_confidence"] <= 1.0
        c2 = [_make_cand("cand_low", conf=0.10)]
        e2 = [_make_ps_ev(score=0.05, label="stalled_or_reset_phase", ck="cand_low")] * 5
        r2 = summarize_candidate_play_state_support(c2, _make_ps_summary(e2), config=cfg)
        assert r2["candidates"][0]["play_state_aware_candidate_confidence"] >= 0.0

    def test_13_hr3_transition_protected(self):
        """HR3: mostly transition + strong downstream → moderate positive."""
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_transition", conf=0.55)]
        evs = [
            _make_ps_ev(score=0.50, label="transition_from_restart_into_open_play", ck="cand_transition"),
            _make_ps_ev(score=0.55, label="transition_from_restart_into_open_play", ck="cand_transition"),
            _make_ps_ev(score=0.45, label="clear_open_play_attacking_sequence", ck="cand_transition"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        # Transition events should not be heavily penalized
        assert c["play_state_confidence_adjustment"] >= -0.05

    def test_14_downstream_label_correctness(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True,
                         play_state_adjustment_max_boost=0.14, play_state_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_boost", conf=0.50)]
        eb = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_boost")]
        rb = summarize_candidate_play_state_support(cb, _make_ps_summary(eb), config=cfg)
        assert rb["candidates"][0]["status_impact"] == "boosted"
        assert rb["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"
        cp = [_make_cand("cand_pen", conf=0.50)]
        ep = [_make_ps_ev(score=0.15, label="set_piece_or_restart_like_sequence", ck="cand_pen")] * 4
        rp = summarize_candidate_play_state_support(cp, _make_ps_summary(ep), config=cfg)
        assert rp["candidates"][0]["status_impact"] == "ranked_lower"
        assert "restart_like_play_state" in rp["candidates"][0]["downstream_effect"]
