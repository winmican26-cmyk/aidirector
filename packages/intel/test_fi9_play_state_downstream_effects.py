"""
FI-9 Play-State Downstream Effects — Test Suite (12 tests)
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

def _simulate_export_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("play_state_aware_candidate_confidence",
                c.get("scoreboard_aware_candidate_confidence_before_play_state", 0)) >= min_t]

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("play_state_aware_candidate_confidence",
                c.get("scoreboard_aware_candidate_confidence_before_play_state", 0)), reverse=True)


class TestPlayStateDownstreamEffects:

    def test_01_ranking_changes_because_of_fi9(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_b")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_shortlist_changes_because_of_fi9(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_a")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_03_clear_open_play_strong_football_stack_promoted(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_open_play", conf=0.50)]
        evs = [_make_ps_ev(score=0.75, label="clear_open_play_attacking_sequence", ck="cand_open_play")] * 2
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_04_restart_like_fake_hype_demoted(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_fake_hype", conf=0.55)]
        evs = [
            _make_ps_ev(score=0.20, label="set_piece_or_restart_like_sequence", ck="cand_fake_hype"),
            _make_ps_ev(score=0.15, label="stalled_or_reset_phase", ck="cand_fake_hype"),
            _make_ps_ev(score=0.18, label="set_piece_or_restart_like_sequence", ck="cand_fake_hype"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        assert c["play_state_confidence_adjustment"] < 0.0
        assert c["status_impact"] == "ranked_lower"

    def test_05_transition_from_restart_into_real_attack_protected(self):
        """Transition-origin moments with strong evidence should not be crushed."""
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_transition", conf=0.55)]
        evs = [
            _make_ps_ev(score=0.50, label="transition_from_restart_into_open_play", ck="cand_transition"),
            _make_ps_ev(score=0.55, label="transition_from_restart_into_open_play", ck="cand_transition"),
            _make_ps_ev(score=0.45, label="clear_open_play_attacking_sequence", ck="cand_transition"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized
        assert c["play_state_confidence_adjustment"] >= -0.05

    def test_06_disabled_baseline_preserved(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_a")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        for c in result["candidates"]:
            assert c["play_state_aware_candidate_confidence"] == c["scoreboard_aware_candidate_confidence_before_play_state"]
            assert c["play_state_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_07_status_labels_factual(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True,
                         play_state_adjustment_max_boost=0.14, play_state_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_ps_ev(score=0.80, label="clear_open_play_attacking_sequence", ck="cand_up")]
        rb = summarize_candidate_play_state_support(cb, _make_ps_summary(eb), config=cfg)
        assert rb["candidates"][0]["play_state_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_ps_ev(score=0.15, label="set_piece_or_restart_like_sequence", ck="cand_down")] * 4
        rp = summarize_candidate_play_state_support(cp, _make_ps_summary(ep), config=cfg)
        assert rp["candidates"][0]["play_state_confidence_adjustment"] < 0.0

    def test_08_no_fake_wording(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_ps_ev(score=0.70, label="clear_open_play_attacking_sequence")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "referee" not in rationale.lower()
        assert "foul" not in rationale.lower()
        assert "set piece" not in rationale.lower() or "heuristic" in rationale.lower()

    def test_09_end_to_end_artifact(self):
        cfg = _make_cfg(play_state_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_ps_ev(score=0.70, label="clear_open_play_attacking_sequence", ck="cand_001")]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        artifact = {"play_state": ps_s, "candidate_play_state_support": result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "play_state" in loaded and "candidate_play_state_support" in loaded
            assert loaded["play_state"]["summary"]["total_events"] == 1
            assert loaded["candidate_play_state_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_10_summary_fields_present(self):
        cfg = _make_cfg()
        evs = [_make_ps_ev(score=0.70, label="clear_open_play_attacking_sequence")]
        ps_s = _make_ps_summary(evs)
        summary = summarize_play_state_inference({"events": evs, "summary": ps_s["summary"],
            "config_used": {}, "blockers": []})
        for field in ["clear_open_play_attacking_sequence_count", "transition_from_restart_into_open_play_count",
                       "set_piece_or_restart_like_sequence_count", "stalled_or_reset_phase_count",
                       "unclear_play_state_count", "avg_play_state_score"]:
            assert field in summary, f"Missing: {field}"

    def test_11_empty_input_safe(self):
        cfg = _make_cfg()
        result = summarize_candidate_play_state_support([], _make_ps_summary([]), config=cfg)
        assert result["summary"]["total_candidates"] == 0

    def test_12_mixed_but_open_play_rising_moderated_penalty(self):
        """HR5: mixed but open-play evidence rising → moderated penalty only."""
        cfg = _make_cfg(play_state_affects_candidate_confidence=True, play_state_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_mixed", conf=0.55)]
        evs = [
            _make_ps_ev(score=0.40, label="clear_open_play_attacking_sequence", ck="cand_mixed"),
            _make_ps_ev(score=0.30, label="unclear_play_state", ck="cand_mixed"),
            _make_ps_ev(score=0.25, label="set_piece_or_restart_like_sequence", ck="cand_mixed"),
        ]
        ps_s = _make_ps_summary(evs)
        result = summarize_candidate_play_state_support(cands, ps_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized due to open-play evidence rising
        assert c["play_state_confidence_adjustment"] >= -0.06
