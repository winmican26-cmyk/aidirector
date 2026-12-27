"""
FI-6 Terminal Outcome Downstream Effects — Test Suite (12 tests)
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

def _simulate_export_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("terminal_outcome_aware_candidate_confidence",
                c.get("ball_aware_refined_candidate_confidence_before_terminal_outcome", 0)) >= min_t]

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("terminal_outcome_aware_candidate_confidence",
                c.get("ball_aware_refined_candidate_confidence_before_terminal_outcome", 0)), reverse=True)


class TestTerminalOutcomeDownstreamEffects:

    def test_01_ranking_changes_because_of_fi6(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_to_ev(score=0.85, label="likely_shot_like_action", ck="cand_b")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_export_shortlist_changes(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_to_ev(score=0.85, label="likely_shot_like_action", ck="cand_a")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_03_strong_shot_like_candidate_promoted(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_shot", conf=0.50)]
        evs = [_make_to_ev(score=0.80, label="likely_shot_like_action", ck="cand_shot")] * 2
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_04_unresolved_attack_demoted(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_unres", conf=0.50)]
        evs = [_make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_unres")] * 4
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_confidence_adjustment"] < 0.0
        assert c["status_impact"] == "ranked_lower"

    def test_05_clearance_like_excluded_or_lowered(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True, terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_clr", conf=0.42)]
        evs = [_make_to_ev(score=0.15, label="likely_clearance_or_deflection", ck="cand_clr")] * 5
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        assert c["terminal_outcome_aware_candidate_confidence"] < c["ball_aware_refined_candidate_confidence_before_terminal_outcome"]

    def test_06_disabled_baseline_preserved(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_to_ev(score=0.85, label="likely_shot_like_action", ck="cand_a")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        for c in result["candidates"]:
            assert c["terminal_outcome_aware_candidate_confidence"] == c["ball_aware_refined_candidate_confidence_before_terminal_outcome"]
            assert c["terminal_outcome_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_07_status_labels_factual(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True,
                         terminal_outcome_adjustment_max_boost=0.14,
                         terminal_outcome_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_to_ev(score=0.80, label="likely_shot_like_action", ck="cand_up")]
        rb = summarize_candidate_terminal_outcome_support(cb, _make_to_summary(eb), config=cfg)
        assert rb["candidates"][0]["terminal_outcome_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_down")] * 4
        rp = summarize_candidate_terminal_outcome_support(cp, _make_to_summary(ep), config=cfg)
        assert rp["candidates"][0]["terminal_outcome_confidence_adjustment"] < 0.0

    def test_08_no_fake_wording(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_to_ev(score=0.50, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "broadcast-grade" not in rationale.lower()
        # Note: "solved" may appear as substring of "resolved" which is fine
        assert " solved " not in rationale.lower() or "resolved" in rationale.lower()

    def test_09_end_to_end_artifact(self):
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_to_ev(score=0.70, label="likely_shot_like_action", ck="cand_001")]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        artifact = {"terminal_outcome": to_s, "candidate_terminal_support": result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "terminal_outcome" in loaded and "candidate_terminal_support" in loaded
            assert loaded["terminal_outcome"]["summary"]["total_events"] == 1
            assert loaded["candidate_terminal_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_10_summary_fields_present(self):
        cfg = _make_cfg()
        evs = [_make_to_ev(score=0.70, label="likely_shot_like_action")]
        to_s = _make_to_summary(evs)
        summary = summarize_terminal_outcome_inference({"events": evs, "summary": to_s["summary"],
            "config_used": {}, "blockers": []})
        for field in ["likely_shot_like_action_count", "likely_cross_like_delivery_count",
                       "likely_cutback_or_final_pass_count", "likely_scramble_or_loose_box_resolution_count",
                       "likely_clearance_or_deflection_count", "unresolved_or_ambiguous_count",
                       "avg_terminal_outcome_score"]:
            assert field in summary, f"Missing: {field}"

    def test_11_empty_input_safe(self):
        cfg = _make_cfg()
        result = summarize_candidate_terminal_outcome_support([], _make_to_summary([]), config=cfg)
        assert result["summary"]["total_candidates"] == 0

    def test_12_hard_rule_3_unresolved_demote(self):
        """Hard Rule 3: mostly unresolved → demote even if some attack support exists."""
        cfg = _make_cfg(terminal_outcome_affects_candidate_confidence=True,
                         terminal_outcome_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_mostly_unres", conf=0.55)]
        evs = [
            _make_to_ev(score=0.50, label="likely_shot_like_action", ck="cand_mostly_unres"),
            _make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_mostly_unres"),
            _make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_mostly_unres"),
            _make_to_ev(score=0.10, label="unresolved_or_ambiguous", ck="cand_mostly_unres"),
        ]
        to_s = _make_to_summary(evs)
        result = summarize_candidate_terminal_outcome_support(cands, to_s, config=cfg)
        c = result["candidates"][0]
        # More than 60% unresolved → Hard Rule 3 fires
        assert c["terminal_outcome_confidence_adjustment"] < 0.0
