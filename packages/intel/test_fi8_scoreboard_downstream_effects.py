"""
FI-8 Scoreboard Downstream Effects — Test Suite (12 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.scoreboard_state_summary import (
    summarize_scoreboard_state_confirmation,
    summarize_candidate_scoreboard_support,
    _extract_conf, _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_sb_ev(score=0.5, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "scoreboard_state_confirmation_score": score, "scoreboard_state_confirmation_label": label, "status_impact": "unchanged"}
    if ck is not None: e["candidate_key"] = ck
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_sb_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "strong_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "strong_scoreboard_or_broadcast_state_confirmation"),
        "moderate_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "moderate_scoreboard_or_broadcast_state_confirmation"),
        "weak_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "weak_scoreboard_or_broadcast_state_confirmation"),
        "possible_real_moment_without_clear_scoreboard_support_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "possible_real_moment_without_clear_scoreboard_support"),
        "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"),
    }}

def _simulate_export_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("scoreboard_aware_candidate_confidence",
                c.get("broadcast_payoff_aware_candidate_confidence_before_scoreboard", 0)) >= min_t]

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("scoreboard_aware_candidate_confidence",
                c.get("broadcast_payoff_aware_candidate_confidence_before_scoreboard", 0)), reverse=True)


class TestScoreboardDownstreamEffects:

    def test_01_ranking_changes_because_of_fi8(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_sb_ev(score=0.85, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_b")]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_shortlist_changes_because_of_fi8(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True, scoreboard_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_sb_ev(score=0.85, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_a")]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_03_strong_terminal_payoff_state_support_promoted(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True, scoreboard_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_state_confirmed", conf=0.50)]
        evs = [_make_sb_ev(score=0.80, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_state_confirmed")] * 2
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        c = result["candidates"][0]
        assert c["scoreboard_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_04_strong_terminal_payoff_weak_state_support_demoted(self):
        """Strong terminal + payoff but weak/no state → moderated or demoted."""
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True, scoreboard_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_weak_state", conf=0.55)]
        evs = [_make_sb_ev(score=0.15, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck="cand_weak_state")] * 3
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        c = result["candidates"][0]
        assert c["scoreboard_confidence_adjustment"] < 0.0
        assert c["status_impact"] == "ranked_lower"

    def test_05_fake_confirmed_hype_loses_priority(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True, scoreboard_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_fake_hype", conf=0.55)]
        evs = [_make_sb_ev(score=0.10, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck="cand_fake_hype")] * 4
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        c = result["candidates"][0]
        assert c["scoreboard_confidence_adjustment"] < 0.0

    def test_06_disabled_baseline_preserved(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_sb_ev(score=0.85, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_a")]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        for c in result["candidates"]:
            assert c["scoreboard_aware_candidate_confidence"] == c["broadcast_payoff_aware_candidate_confidence_before_scoreboard"]
            assert c["scoreboard_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_07_status_labels_factual(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True,
                         scoreboard_adjustment_max_boost=0.14, scoreboard_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_sb_ev(score=0.80, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_up")]
        rb = summarize_candidate_scoreboard_support(cb, _make_sb_summary(eb), config=cfg)
        assert rb["candidates"][0]["scoreboard_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_sb_ev(score=0.10, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck="cand_down")] * 4
        rp = summarize_candidate_scoreboard_support(cp, _make_sb_summary(ep), config=cfg)
        assert rp["candidates"][0]["scoreboard_confidence_adjustment"] < 0.0

    def test_08_no_fake_wording(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_sb_ev(score=0.70, label="strong_scoreboard_or_broadcast_state_confirmation")]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "OCR" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "scoreline" not in rationale.lower()

    def test_09_end_to_end_artifact(self):
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_sb_ev(score=0.70, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_001")]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        artifact = {"scoreboard": sb_s, "candidate_scoreboard_support": result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "scoreboard" in loaded and "candidate_scoreboard_support" in loaded
            assert loaded["scoreboard"]["summary"]["total_events"] == 1
            assert loaded["candidate_scoreboard_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_10_summary_fields_present(self):
        cfg = _make_cfg()
        evs = [_make_sb_ev(score=0.70, label="strong_scoreboard_or_broadcast_state_confirmation")]
        sb_s = _make_sb_summary(evs)
        summary = summarize_scoreboard_state_confirmation({"events": evs, "summary": sb_s["summary"],
            "config_used": {}, "blockers": []})
        for field in ["strong_scoreboard_or_broadcast_state_confirmation_count", "moderate_scoreboard_or_broadcast_state_confirmation_count",
                       "weak_scoreboard_or_broadcast_state_confirmation_count", "possible_real_moment_without_clear_scoreboard_support_count",
                       "no_meaningful_scoreboard_or_broadcast_state_confirmation_count", "avg_scoreboard_state_confirmation_score"]:
            assert field in summary, f"Missing: {field}"

    def test_11_empty_input_safe(self):
        cfg = _make_cfg()
        result = summarize_candidate_scoreboard_support([], _make_sb_summary([]), config=cfg)
        assert result["summary"]["total_candidates"] == 0

    def test_12_hidden_real_moments_protected_not_crushed(self):
        """HR4: weak scoreboard but strong FI-6/7 → moderated penalty only."""
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True, scoreboard_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_hidden_real", conf=0.55)]
        # Mix hidden with weak/moderate to avoid HR1 (>50% none/hidden)
        evs = [
            _make_sb_ev(score=0.25, label="possible_real_moment_without_clear_scoreboard_support", ck="cand_hidden_real"),
            _make_sb_ev(score=0.30, label="weak_scoreboard_or_broadcast_state_confirmation", ck="cand_hidden_real"),
            _make_sb_ev(score=0.45, label="moderate_scoreboard_or_broadcast_state_confirmation", ck="cand_hidden_real"),
        ]
        sb_s = _make_sb_summary(evs)
        result = summarize_candidate_scoreboard_support(cands, sb_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized — hidden moment protection keeps genuine football evidence alive
        assert c["scoreboard_confidence_adjustment"] >= -0.06
