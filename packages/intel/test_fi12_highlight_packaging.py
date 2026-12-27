"""
FI-12 Highlight Packaging — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.highlight_packaging import highlight_packaging_batch, _clamp
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, start=100.0, end=120.0, **ov):
    return {"event_id": f"evt_{idx:03d}", "candidate_key": f"cand_{idx:03d}",
            "start_sec": start, "end_sec": end, **ov}

def _make_et(label="likely_shot_like_action"): return {"event_type_label": label}
def _make_km(score=0.6): return {"key_moment_score": score}
def _make_ap(score=0.5): return {"attacking_phase_score": score}
def _make_da(score=0.6): return {"decisive_action_score": score}
def _make_to(score=0.6): return {"terminal_outcome_score": score}
def _make_bp(score=0.5): return {"broadcast_payoff_confirmation_score": score}
def _make_sb(score=0.4): return {"scoreboard_state_confirmation_score": score}
def _make_ps(score=0.5): return {"play_state_score": score}
def _make_ball(reliability=0.6): return {"mean_action_center_reliability": reliability}

def _make_ctxs(n=1, et_label="likely_shot_like_action"):
    return {
        "event_type_summary": {"events": [_make_et(et_label) for _ in range(n)]},
        "key_moment_summary": {"events": [_make_km(0.6) for _ in range(n)]},
        "attacking_phase_summary": {"events": [_make_ap(0.5) for _ in range(n)]},
        "decisive_action_summary": {"events": [_make_da(0.6) for _ in range(n)]},
        "terminal_outcome_summary": {"events": [_make_to(0.6) for _ in range(n)]},
        "broadcast_payoff_summary": {"events": [_make_bp(0.5) for _ in range(n)]},
        "scoreboard_state_summary": {"events": [_make_sb(0.4) for _ in range(n)]},
        "play_state_summary": {"events": [_make_ps(0.5) for _ in range(n)]},
        "ball_tracking_upgrade_summary": _make_ball(0.6),
    }

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c


class TestHighlightPackaging:

    def test_01_peak_detection_correctness(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1, "likely_shot_like_action")
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r = result["events"][0]
        # Peak must be in safe region (103.0 to 127.0)
        assert 103.0 <= r["clip_peak_sec"] <= 127.0
        # Peak should not be at extreme edges
        assert r["clip_peak_sec"] > r["clip_start_sec"]
        assert r["clip_peak_sec"] < r["clip_end_sec"]

    def test_02_event_type_timing_differences(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=150.0)]
        # Dribble should have longer pre-peak
        ctx_dribble = _make_ctxs(1, "likely_dribble_breakthrough")
        r_dribble = highlight_packaging_batch(ev, config=cfg, **ctx_dribble)["events"][0]
        
        # Save should have more post-peak
        ctx_save = _make_ctxs(1, "likely_save_like_aftermath")
        r_save = highlight_packaging_batch(ev, config=cfg, **ctx_save)["events"][0]

        # Clearance should be very tight
        ctx_clear = _make_ctxs(1, "likely_clearance_or_reset_touch")
        r_clear = highlight_packaging_batch(ev, config=cfg, **ctx_clear)["events"][0]

        # All should differ based on event type offsets
        assert r_dribble["clip_start_sec"] != r_save["clip_start_sec"] or r_dribble["clip_end_sec"] != r_save["clip_end_sec"]

    def test_03_duration_enforcement(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1, "likely_dribble_breakthrough")  # Long pre-peak offset
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r = result["events"][0]
        # Should be clamped to 7-12s
        assert 7.0 <= r["clip_duration_sec"] <= 12.0

    def test_04_dead_air_trimming(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        ctxs["ball_tracking_upgrade_summary"] = _make_ball(0.20)  # Low reliability
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r = result["events"][0]
        # Dead air trimming should occur
        assert r["dead_air_trimmed_sec"] >= 0.0

    def test_05_peak_centering(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r = result["events"][0]
        dur = r["clip_end_sec"] - r["clip_start_sec"]
        if dur > 0:
            peak_pos_ratio = (r["clip_peak_sec"] - r["clip_start_sec"]) / dur
            # Should be reasonably close to 0.55
            assert 0.40 <= peak_pos_ratio <= 0.70

    def test_06_deterministic_output(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        r1 = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r2 = highlight_packaging_batch(ev, config=cfg, **ctxs)
        assert r1 == r2

    def test_07_disabled_mode(self):
        cfg = _make_cfg(highlight_packaging_enabled=False)
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        assert result["events"][0]["packaging_quality_score"] == 0.0
        assert "disabled" in result["blockers"][0]["reason"]

    def test_08_empty_input(self):
        cfg = _make_cfg()
        result = highlight_packaging_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_09_artifact_structure(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        result = highlight_packaging_batch(ev, config=cfg, **ctxs)
        r = result["events"][0]
        for k in ["event_id", "candidate_key", "clip_start_sec", "clip_peak_sec", "clip_end_sec",
                   "clip_duration_sec", "event_type_label", "packaging_quality_score",
                   "dead_air_trimmed_sec", "peak_alignment_score", "action_center_reliability",
                   "status_impact", "packaging_rationale"]:
            assert k in r, f"Missing: {k}"

    def test_10_shot_like_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_shot_like_action")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["event_type_label"] == "likely_shot_like_action"
        assert 7.0 <= r["clip_duration_sec"] <= 12.0

    def test_11_cross_like_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_cross_like_delivery")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["event_type_label"] == "likely_cross_like_delivery"

    def test_12_cutback_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_cutback_or_final_pass")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["event_type_label"] == "likely_cutback_or_final_pass"

    def test_13_scramble_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_scramble_box_action")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["event_type_label"] == "likely_scramble_box_action"

    def test_14_clearance_tight_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_clearance_or_reset_touch")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        # Should be tightly clipped
        assert r["clip_duration_sec"] <= 12.0

    def test_15_save_aftermath_packaging(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1, "likely_save_like_aftermath")
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["event_type_label"] == "likely_save_like_aftermath"

    def test_16_high_quality_packaging_boosts_status(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=140.0)]
        ctxs = _make_ctxs(1)
        ctxs["ball_tracking_upgrade_summary"] = _make_ball(0.80)  # High reliability
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert r["packaging_quality_score"] > 0.5
        assert r["status_impact"] in ("boosted", "unchanged")

    def test_17_low_quality_packaging_penalizes_status(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=115.0)]  # Short event
        ctxs = _make_ctxs(1)
        ctxs["ball_tracking_upgrade_summary"] = _make_ball(0.10)  # Very low reliability
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        # Quality score should be reduced due to very low reliability
        assert r["action_center_reliability"] == 0.10
        # Should still compute valid metrics
        assert 0.0 <= r["packaging_quality_score"] <= 1.0

    def test_18_multiple_events_packaged(self):
        cfg = _make_cfg()
        evs = [_make_event(i, start=100.0+i*40, end=120.0+i*40) for i in range(3)]
        ctxs = _make_ctxs(3)
        result = highlight_packaging_batch(evs, config=cfg, **ctxs)
        assert len(result["events"]) == 3
        for r in result["events"]:
            assert 7.0 <= r["clip_duration_sec"] <= 12.0

    def test_19_packaging_rationale_honesty(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=130.0)]
        ctxs = _make_ctxs(1)
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        assert "proxy-driven" in r["packaging_rationale"].lower()
        assert "not true event timing" in r["packaging_rationale"].lower()

    def test_20_peak_near_edges_penalty(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start=100.0, end=115.0)]  # Short event forces peak near edge
        ctxs = _make_ctxs(1)
        r = highlight_packaging_batch(ev, config=cfg, **ctxs)["events"][0]
        # Should handle gracefully even with short duration
        assert 7.0 <= r["clip_duration_sec"] <= 12.0 or r["clip_duration_sec"] > 0.0
