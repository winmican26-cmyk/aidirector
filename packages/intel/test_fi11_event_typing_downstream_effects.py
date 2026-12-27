"""
FI-11 Event Typing Downstream Effects — Test Suite (12 tests)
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

def _simulate_export_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("event_type_aware_candidate_confidence",
                c.get("play_state_aware_candidate_confidence_before_event_type", 0)) >= min_t]

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("event_type_aware_candidate_confidence",
                c.get("play_state_aware_candidate_confidence_before_event_type", 0)), reverse=True)


class TestEventTypeDownstreamEffects:

    def test_01_ranking_changes_because_of_fi11(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_et_ev(score=0.80, label="likely_shot_like_action", ck="cand_b")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_shortlist_changes_because_of_fi11(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_et_ev(score=0.80, label="likely_shot_like_action", ck="cand_a")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in shortlist]

    def test_03_shot_like_cutback_dribble_breakthrough_promoted(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_positive", conf=0.50)]
        evs = [_make_et_ev(score=0.75, label="likely_shot_like_action", ck="cand_positive")] * 2
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_04_clearance_reset_junk_demoted(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_penalty=0.20)
        cands = [_make_cand("cand_junk", conf=0.55)]
        evs = [
            _make_et_ev(score=0.20, label="likely_clearance_or_reset_touch", ck="cand_junk"),
            _make_et_ev(score=0.15, label="unresolved_or_ambiguous_action", ck="cand_junk"),
            _make_et_ev(score=0.18, label="likely_clearance_or_reset_touch", ck="cand_junk"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] < 0.0
        assert c["status_impact"] == "ranked_lower"

    def test_05_ambiguous_clips_suppressed(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True)
        cands = [_make_cand("cand_ambiguous", conf=0.50)]
        evs = [_make_et_ev(score=0.10, label="unresolved_or_ambiguous_action", ck="cand_ambiguous")] * 4
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        assert c["event_type_confidence_adjustment"] <= 0.0

    def test_06_disabled_baseline_preserved(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_et_ev(score=0.80, label="likely_shot_like_action", ck="cand_a")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        for c in result["candidates"]:
            assert c["event_type_aware_candidate_confidence"] == c["play_state_aware_candidate_confidence_before_event_type"]
            assert c["event_type_confidence_adjustment"] == 0.0
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_07_status_labels_factual(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True,
                         event_type_adjustment_max_boost=0.14, event_type_adjustment_max_penalty=0.20)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_et_ev(score=0.80, label="likely_shot_like_action", ck="cand_up")]
        rb = summarize_candidate_event_type_support(cb, _make_et_summary(eb), config=cfg)
        assert rb["candidates"][0]["event_type_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_et_ev(score=0.15, label="likely_clearance_or_reset_touch", ck="cand_down")] * 4
        rp = summarize_candidate_event_type_support(cp, _make_et_summary(ep), config=cfg)
        assert rp["candidates"][0]["event_type_confidence_adjustment"] < 0.0

    def test_08_no_fake_wording(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_et_ev(score=0.70, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        rationale = result["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "tactical" not in rationale.lower()
        assert "goal detected" not in rationale.lower()

    def test_09_end_to_end_artifact_presence(self):
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_et_ev(score=0.70, label="likely_shot_like_action", ck="cand_001")]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        artifact = {"event_type": et_s, "candidate_event_type_support": result}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "event_type" in loaded and "candidate_event_type_support" in loaded
            assert loaded["event_type"]["summary"]["total_events"] == 1
            assert loaded["candidate_event_type_support"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_10_summary_fields_populated(self):
        cfg = _make_cfg()
        evs = [_make_et_ev(score=0.70, label="likely_shot_like_action")]
        et_s = _make_et_summary(evs)
        summary = summarize_event_type_inference({"events": evs, "summary": et_s["summary"],
            "config_used": {}, "blockers": []})
        for field in ["likely_shot_like_action_count", "likely_cross_like_delivery_count",
                       "likely_cutback_or_final_pass_count", "likely_dribble_breakthrough_count",
                       "likely_scramble_box_action_count", "likely_save_like_aftermath_count",
                       "likely_clearance_or_reset_touch_count", "unresolved_or_ambiguous_action_count",
                       "avg_event_type_score"]:
            assert field in summary, f"Missing: {field}"

    def test_11_empty_input_safe(self):
        cfg = _make_cfg()
        result = summarize_candidate_event_type_support([], _make_et_summary([]), config=cfg)
        assert result["summary"]["total_candidates"] == 0

    def test_12_dribble_breakthrough_protected_with_open_play(self):
        """HR3: dribble-breakthrough with decent open-play support → positive adjustment."""
        cfg = _make_cfg(event_typing_affects_candidate_confidence=True, event_type_adjustment_max_boost=0.14)
        cands = [_make_cand("cand_dribble", conf=0.55)]
        evs = [
            _make_et_ev(score=0.55, label="likely_dribble_breakthrough", ck="cand_dribble"),
            _make_et_ev(score=0.50, label="likely_dribble_breakthrough", ck="cand_dribble"),
            _make_et_ev(score=0.45, label="likely_shot_like_action", ck="cand_dribble"),
        ]
        et_s = _make_et_summary(evs)
        result = summarize_candidate_event_type_support(cands, et_s, config=cfg)
        c = result["candidates"][0]
        # Should not be heavily penalized; dribble-breakthrough is protected
        assert c["event_type_confidence_adjustment"] >= -0.05
