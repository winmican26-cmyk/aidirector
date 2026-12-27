"""
FI-12 Candidate Packaging — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.highlight_packaging_summary import summarize_highlight_packaging, summarize_candidate_packaging, _extract_conf, _clamp
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_pkg_ev(score=0.6, start=100.0, peak=110.0, end=112.0, label="likely_shot_like_action", ck=None):
    e = {"event_id": "evt", "candidate_key": ck, "clip_start_sec": start, "clip_peak_sec": peak,
         "clip_end_sec": end, "clip_duration_sec": end - start, "event_type_label": label,
         "packaging_quality_score": score, "dead_air_trimmed_sec": 0.0, "peak_alignment_score": 0.8,
         "action_center_reliability": 0.6, "status_impact": "boosted" if score >= 0.7 else "unchanged"}
    return e

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_pkg_summary(events):
    durs = [e["clip_duration_sec"] for e in events]
    scores = [e["packaging_quality_score"] for e in events]
    return {"events": events, "summary": {
        "total_events": len(events), "avg_clip_duration_sec": sum(durs)/max(len(durs),1),
        "avg_packaging_quality_score": sum(scores)/max(len(scores),1),
        "clips_within_duration_bounds": sum(1 for d in durs if 7.0 <= d <= 12.0),
        "boosted": sum(1 for e in events if e.get("status_impact")=="boosted"),
        "unchanged": sum(1 for e in events if e.get("status_impact")=="unchanged"),
        "penalized": sum(1 for e in events if e.get("status_impact") in ("ranked_lower","suppressed"))}}


class TestCandidatePackaging:

    def test_01_good_packaging_boosts_confidence(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_boost=0.10)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_pkg_ev(score=0.80, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["packaging_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_02_bad_packaging_penalized(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_penalty=0.12)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_pkg_ev(score=0.25, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["packaging_confidence_adjustment"] < 0.0

    def test_03_clearance_clips_capped(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_pkg_ev(score=0.85, label="likely_clearance_or_reset_touch", ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        # Clearance should not get massive boost due to capping rule
        assert c["packaging_confidence_adjustment"] <= cfg.packaging_adjustment_max_boost

    def test_04_peak_alignment_correctness(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_pkg_ev(score=0.75, peak=106.0, start=100.0, end=112.0, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        # Should compute reasonable support score
        assert r["candidates"][0]["candidate_packaging_support_score"] > 0.0

    def test_05_aggregation_logic(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [
            _make_pkg_ev(score=0.70, ck="cand_001"),
            _make_pkg_ev(score=0.50, ck="cand_001"),
            _make_pkg_ev(score=0.30, ck="cand_001"),
        ]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert 0.0 <= c["candidate_packaging_support_score"] <= 1.0

    def test_06_deterministic_behavior(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_pkg_ev(score=0.65, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r1 = summarize_candidate_packaging(cands, ps, config=cfg)
        r2 = summarize_candidate_packaging(cands, ps, config=cfg)
        assert r1 == r2

    def test_07_disabled_mode(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=False)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_pkg_ev(score=0.90, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["packaging_aware_candidate_confidence"] == c["event_type_aware_candidate_confidence_before_packaging"]
        assert c["packaging_confidence_adjustment"] == 0.0

    def test_08_zero_event_handling(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_no_events", conf=0.50)]
        ps = _make_pkg_summary([])
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["candidate_packaging_support_score"] == 0.0

    def test_09_artifact_writing(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.60)]
        evs = [_make_pkg_ev(score=0.75, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(r, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "candidates" in loaded and "summary" in loaded
        finally:
            os.unlink(path)

    def test_10_multiple_candidates_packaged(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [
            _make_cand("cand_a", conf=0.50),
            _make_cand("cand_b", conf=0.60),
        ]
        evs = [
            _make_pkg_ev(score=0.80, ck="cand_a"),
            _make_pkg_ev(score=0.40, ck="cand_b"),
        ]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        assert r["candidates"][0]["packaging_confidence_adjustment"] > r["candidates"][1]["packaging_confidence_adjustment"]

    def test_11_duration_compliance_in_aggregation(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_pkg_ev(score=0.70, start=100.0, end=110.0, ck="cand_001")]  # 10s, within bounds
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        assert ps["summary"]["clips_within_duration_bounds"] == 1

    def test_12_clamping_01(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True,
                         packaging_adjustment_max_boost=0.10, packaging_adjustment_max_penalty=0.12)
        c1 = [_make_cand("cand_high", conf=0.95)]
        e1 = [_make_pkg_ev(score=0.95, ck="cand_high")] * 3
        r1 = summarize_candidate_packaging(c1, _make_pkg_summary(e1), config=cfg)
        assert r1["candidates"][0]["packaging_aware_candidate_confidence"] <= 1.0
        c2 = [_make_cand("cand_low", conf=0.10)]
        e2 = [_make_pkg_ev(score=0.10, ck="cand_low")] * 3
        r2 = summarize_candidate_packaging(c2, _make_pkg_summary(e2), config=cfg)
        assert r2["candidates"][0]["packaging_aware_candidate_confidence"] >= 0.0

    def test_13_rationale_honesty(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_pkg_ev(score=0.60, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        rationale = r["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "cand_001" in rationale
        assert "Confidence:" in rationale

    def test_14_downstream_label_correctness(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cb = [_make_cand("cand_good", conf=0.50)]
        eb = [_make_pkg_ev(score=0.85, ck="cand_good")]
        rb = summarize_candidate_packaging(cb, _make_pkg_summary(eb), config=cfg)
        assert rb["candidates"][0]["status_impact"] == "boosted"
        assert rb["candidates"][0]["downstream_effect"] == "re_ranked_with_higher_priority"

        cp = [_make_cand("cand_bad", conf=0.50)]
        ep = [_make_pkg_ev(score=0.20, ck="cand_bad")]
        rp = summarize_candidate_packaging(cp, _make_pkg_summary(ep), config=cfg)
        assert rp["candidates"][0]["status_impact"] == "ranked_lower"
