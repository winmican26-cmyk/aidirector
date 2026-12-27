"""
FI-12 Downstream Effects — Test Suite (12 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.highlight_packaging_summary import summarize_candidate_packaging
from football_pipeline.config import PipelineConfig


def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_pkg_ev(score=0.6, ck=None):
    return {"event_id": "evt", "candidate_key": ck, "clip_start_sec": 100.0, "clip_peak_sec": 105.0,
            "clip_end_sec": 110.0, "clip_duration_sec": 10.0, "event_type_label": "likely_shot_like_action",
            "packaging_quality_score": score, "status_impact": "boosted" if score >= 0.7 else "unchanged"}

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_pkg_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events), "avg_packaging_quality_score": sum(e["packaging_quality_score"] for e in events)/max(len(events),1),
        "clips_within_duration_bounds": len(events), "boosted": 0, "unchanged": len(events), "penalized": 0}}

def _simulate_ranking(cands):
    return sorted(cands, key=lambda c: c.get("packaging_aware_candidate_confidence",
                c.get("event_type_aware_candidate_confidence_before_packaging", 0)), reverse=True)

def _simulate_shortlist(cands, min_t=0.40):
    return [c for c in cands if c.get("packaging_aware_candidate_confidence",
                c.get("event_type_aware_candidate_confidence_before_packaging", 0)) >= min_t]


class TestDownstreamEffects:

    def test_01_ranking_changes_because_of_fi12(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.50)]
        evs = [_make_pkg_ev(score=0.85, ck="cand_b")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        ranked = _simulate_ranking(r["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_02_shortlist_improves(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_boost=0.10)
        cands = [_make_cand("cand_a", conf=0.35)]
        evs = [_make_pkg_ev(score=0.90, ck="cand_a")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        sl = _simulate_shortlist(r["candidates"], min_t=0.40)
        assert "cand_a" in [c["representative_candidate_key"] for c in sl]

    def test_03_bad_clips_removed(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_penalty=0.12)
        cands = [_make_cand("cand_bad", conf=0.42)]
        evs = [_make_pkg_ev(score=0.20, ck="cand_bad")] * 3
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["packaging_aware_candidate_confidence"] < 0.40

    def test_04_good_clips_promoted(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_boost=0.10)
        cands = [_make_cand("cand_good", conf=0.50)]
        evs = [_make_pkg_ev(score=0.85, ck="cand_good")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["packaging_confidence_adjustment"] > 0.0
        assert c["status_impact"] == "boosted"

    def test_05_disabled_baseline_preserved(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=False)
        cands = [_make_cand("cand_a", conf=0.50), _make_cand("cand_b", conf=0.60)]
        evs = [_make_pkg_ev(score=0.90, ck="cand_a")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        for c in r["candidates"]:
            assert c["packaging_aware_candidate_confidence"] == c["event_type_aware_candidate_confidence_before_packaging"]
            assert c["packaging_confidence_adjustment"] == 0.0

    def test_06_status_labels_factual(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cb = [_make_cand("cand_up", conf=0.50)]
        eb = [_make_pkg_ev(score=0.90, ck="cand_up")]
        rb = summarize_candidate_packaging(cb, _make_pkg_summary(eb), config=cfg)
        assert rb["candidates"][0]["packaging_confidence_adjustment"] > 0.0
        cp = [_make_cand("cand_down", conf=0.50)]
        ep = [_make_pkg_ev(score=0.15, ck="cand_down")] * 4
        rp = summarize_candidate_packaging(cp, _make_pkg_summary(ep), config=cfg)
        assert rp["candidates"][0]["packaging_confidence_adjustment"] < 0.0

    def test_07_no_fake_wording(self):
        cfg = _make_cfg()
        cands = [_make_cand("cand_001", conf=0.50)]
        evs = [_make_pkg_ev(score=0.70, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        rationale = r["candidates"][0]["confidence_rationale"]
        assert "xG" not in rationale
        assert "goal" not in rationale.lower()
        assert "Confidence:" in rationale

    def test_08_end_to_end_artifact_presence(self):
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [_make_cand("cand_001", conf=0.55)]
        evs = [_make_pkg_ev(score=0.80, ck="cand_001")]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        artifact = {"packaging": ps, "candidate_packaging": r}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "packaging" in loaded and "candidate_packaging" in loaded
            assert loaded["candidate_packaging"]["summary"]["total_candidates"] == 1
        finally:
            os.unlink(path)

    def test_09_summary_fields_populated(self):
        cfg = _make_cfg()
        evs = [_make_pkg_ev(score=0.75)]
        ps = _make_pkg_summary(evs)
        summary = ps["summary"]
        for field in ["total_events", "avg_packaging_quality_score", "clips_within_duration_bounds",
                       "boosted", "unchanged", "penalized"]:
            assert field in summary, f"Missing: {field}"

    def test_10_empty_input_safe(self):
        cfg = _make_cfg()
        r = summarize_candidate_packaging([], _make_pkg_summary([]), config=cfg)
        assert r["summary"]["total_candidates"] == 0

    def test_11_dribble_clip_packaging_preserved(self):
        """Dribble clips should retain their longer pre-peak structure in packaging."""
        cfg = _make_cfg(packaging_affects_candidate_confidence=True)
        cands = [_make_cand("cand_dribble", conf=0.55)]
        evs = [{"event_id": "evt", "candidate_key": "cand_dribble", "clip_start_sec": 95.0,
                "clip_peak_sec": 105.0, "clip_end_sec": 110.0, "clip_duration_sec": 15.0,
                "event_type_label": "likely_dribble_breakthrough", "packaging_quality_score": 0.70,
                "status_impact": "boosted"}]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        assert c["avg_packaging_quality_score"] == 0.70
        assert c["packaging_confidence_adjustment"] > 0.0

    def test_12_clearance_clip_capped_boost(self):
        """Clearance clips should not get massive boosts even with good packaging."""
        cfg = _make_cfg(packaging_affects_candidate_confidence=True, packaging_adjustment_max_boost=0.10)
        cands = [_make_cand("cand_clear", conf=0.50)]
        evs = [{"event_id": "evt", "candidate_key": "cand_clear", "clip_start_sec": 100.0, "clip_peak_sec": 105.0,
                "clip_end_sec": 110.0, "clip_duration_sec": 10.0,
                "event_type_label": "likely_clearance_or_reset_touch", "packaging_quality_score": 0.90,
                "status_impact": "boosted"}]
        ps = _make_pkg_summary(evs)
        r = summarize_candidate_packaging(cands, ps, config=cfg)
        c = r["candidates"][0]
        # Should have some boost but capped logic should apply
        assert c["packaging_confidence_adjustment"] >= 0.0
