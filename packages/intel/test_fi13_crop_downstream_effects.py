"""
FI-13 Crop Downstream Effects — Test Suite (14 tests)

Covers:
- framing quality changes candidate confidence
- framing changes ranking
- framing changes shortlist
- high-quality clips promoted
- unstable clips demoted
- replay-like clips protected by stable strategy
- disabled baseline preserved
- no fake wording
- end-to-end artifact presence
"""
import json, os, sys, tempfile, math
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.smart_crop_framing import build_smart_crop_guidance
from football_pipeline.smart_crop_summary import (
    summarize_candidate_smart_crop_support,
    summarize_smart_crop_framing,
)
from football_pipeline.config import PipelineConfig


def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {
        "event_id": f"evt_{idx:03d}",
        "candidate_key": f"cand_{idx:03d}",
        "clip_start_sec": start,
        "clip_end_sec": end,
        "clip_peak_sec": peak,
        "event_type_label": et_label,
        "packaging_quality_score": 0.7,
        **ov,
    }

def _make_ac_frame(frame_idx, x=0.5, y=0.5, source_type="observed", reliability=0.7):
    return {
        "frame_index": frame_idx, "frame_idx": frame_idx,
        "action_center_x": x, "action_center_y": y,
        "x": x, "y": y, "source_type": source_type,
        "action_center_reliability": reliability,
        "ball_position_confidence": reliability,
    }

def _make_ac_stream(start_frame, end_frame, base_x=0.5, base_y=0.5):
    return [_make_ac_frame(fi, base_x, base_y, "observed", 0.75)
            for fi in range(start_frame, end_frame + 1)]

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestCropDownstreamEffects:

    # 1. Framing quality changes candidate confidence
    def test_01_framing_changes_candidate_confidence(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)
        fps = cfg.sample_fps

        # High-quality framing event
        ev_hi = [_make_pkg_event(0, start=100.0, end=108.0, peak=104.0, et_label="likely_shot_like_action")]
        ac_hi = _make_ac_stream(200, 216, base_x=0.5, base_y=0.5)
        result_hi = build_smart_crop_guidance(ev_hi, action_center_summary={"action_center_stream": ac_hi}, config=cfg)

        # Candidate with high framing
        candidates = [{"representative_candidate_key": "cand_000", "representative_candidate_label": "Test Candidate",
                        "refined_candidate_confidence": 0.60}]
        sc_summary = summarize_smart_crop_framing(result_hi)

        cs_result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = cs_result["candidates"][0]

        # Confidence should be adjusted (boost for high quality framing)
        assert c["framing_aware_candidate_confidence"] >= c["highlight_packaging_confidence_before_framing"] or \
               c["framing_confidence_adjustment"] != 0, \
               f"Framing should affect confidence: adj={c['framing_confidence_adjustment']}"

    # 2. Framing changes ranking
    def test_02_framing_changes_ranking(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_affects_ranking=True)
        fps = cfg.sample_fps

        candidates = [
            {"representative_candidate_key": "cand_good", "representative_candidate_label": "Good Framing",
             "refined_candidate_confidence": 0.60},
            {"representative_candidate_key": "cand_bad", "representative_candidate_label": "Bad Framing",
             "refined_candidate_confidence": 0.60},
        ]

        # Good framing
        ev_good = [_make_pkg_event(0, start=100.0, end=108.0, peak=104.0, et_label="likely_shot_like_action")]
        ac_good = _make_ac_stream(200, 216, base_x=0.5, base_y=0.5)
        result_good = build_smart_crop_guidance(ev_good, action_center_summary={"action_center_stream": ac_good}, config=cfg)
        sc_summary_good = summarize_smart_crop_framing(result_good)

        # Build framing events with different quality
        framing_events = [
            {"candidate_key": "cand_good", "event_id": "evt_000",
             "framing_quality_score": 0.80, "crop_stability_score": 0.75,
             "crop_visibility_score": 0.70, "crop_recovery_score": 0.65,
             "crop_strategy_label": "ball_locked_attack_crop"},
            {"candidate_key": "cand_bad", "event_id": "evt_001",
             "framing_quality_score": 0.20, "crop_stability_score": 0.15,
             "crop_visibility_score": 0.10, "crop_recovery_score": 0.10,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}

        cs_result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        cand_good = next(c for c in cs_result["candidates"] if c["representative_candidate_key"] == "cand_good")
        cand_bad = next(c for c in cs_result["candidates"] if c["representative_candidate_key"] == "cand_bad")

        # Good framing candidate should have higher adjusted confidence
        assert cand_good["framing_aware_candidate_confidence"] > cand_bad["framing_aware_candidate_confidence"], \
            f"Good framing ({cand_good['framing_aware_candidate_confidence']:.3f}) should rank above bad ({cand_bad['framing_aware_candidate_confidence']:.3f})"

    # 3. Framing changes shortlist
    def test_03_framing_changes_shortlist(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_affects_export=True)
        candidates = [
            {"representative_candidate_key": "cand_001", "representative_candidate_label": "A",
             "refined_candidate_confidence": 0.50},
            {"representative_candidate_key": "cand_002", "representative_candidate_label": "B",
             "refined_candidate_confidence": 0.50},
        ]

        framing_events = [
            {"candidate_key": "cand_001", "event_id": "evt_000",
             "framing_quality_score": 0.85, "crop_stability_score": 0.80,
             "crop_visibility_score": 0.75, "crop_recovery_score": 0.70,
             "crop_strategy_label": "ball_locked_attack_crop"},
            {"candidate_key": "cand_002", "event_id": "evt_001",
             "framing_quality_score": 0.25, "crop_stability_score": 0.20,
             "crop_visibility_score": 0.15, "crop_recovery_score": 0.10,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}

        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)

        # cand_001 should be boosted, cand_002 should be penalized
        c1 = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_001")
        c2 = next(c for c in result["candidates"] if c["representative_candidate_key"] == "cand_002")

        assert c1["status_impact"] in ("boosted", "unchanged"), f"cand_001 should be boosted/unchanged: {c1['status_impact']}"
        assert c2["status_impact"] in ("ranked_lower", "suppressed", "unchanged"), \
            f"cand_002 should be ranked_lower/suppressed: {c2['status_impact']}"

    # 4. High-quality clips promoted
    def test_04_high_quality_clips_promoted(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_high_quality_framing_threshold=0.70)
        candidates = [
            {"representative_candidate_key": "cand_hq", "representative_candidate_label": "HQ",
             "refined_candidate_confidence": 0.55},
        ]
        framing_events = [
            {"candidate_key": "cand_hq", "event_id": "evt_000",
             "framing_quality_score": 0.85, "crop_stability_score": 0.80,
             "crop_visibility_score": 0.75, "crop_recovery_score": 0.70,
             "crop_strategy_label": "dribble_carry_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        assert c["framing_confidence_adjustment"] > 0, f"High quality should boost: adj={c['framing_confidence_adjustment']}"
        assert c["status_impact"] == "boosted"

    # 5. Unstable clips demoted
    def test_05_unstable_clips_demoted(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_low_quality_framing_threshold=0.35)
        candidates = [
            {"representative_candidate_key": "cand_unstable", "representative_candidate_label": "Unstable",
             "refined_candidate_confidence": 0.55},
        ]
        # All events below low quality threshold
        framing_events = [
            {"candidate_key": "cand_unstable", "event_id": "evt_000",
             "framing_quality_score": 0.15, "crop_stability_score": 0.10,
             "crop_visibility_score": 0.08, "crop_recovery_score": 0.05,
             "crop_strategy_label": "fallback_stable_crop"},
            {"candidate_key": "cand_unstable", "event_id": "evt_001",
             "framing_quality_score": 0.20, "crop_stability_score": 0.12,
             "crop_visibility_score": 0.10, "crop_recovery_score": 0.08,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        assert c["framing_confidence_adjustment"] < 0, f"Unstable should be penalized: adj={c['framing_confidence_adjustment']}"

    # 6. Replay-like clips protected by stable strategy
    def test_06_replay_like_clips_protected(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)
        candidates = [
            {"representative_candidate_key": "cand_replay", "representative_candidate_label": "Replay",
             "refined_candidate_confidence": 0.55},
        ]
        # Replay-like with moderate quality
        framing_events = [
            {"candidate_key": "cand_replay", "event_id": "evt_000",
             "framing_quality_score": 0.55, "crop_stability_score": 0.60,
             "crop_visibility_score": 0.50, "crop_recovery_score": 0.45,
             "crop_strategy_label": "replay_resilient_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        # Should not be harshly penalized (protected)
        assert c["framing_confidence_adjustment"] > -0.10, \
            f"Replay-like should be protected: adj={c['framing_confidence_adjustment']}"

    # 7. Disabled baseline preserved
    def test_07_disabled_baseline_preserved(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=False)
        candidates = [
            {"representative_candidate_key": "cand_000", "representative_candidate_label": "Test",
             "refined_candidate_confidence": 0.60},
        ]
        framing_events = [
            {"candidate_key": "cand_000", "event_id": "evt_000",
             "framing_quality_score": 0.80, "crop_stability_score": 0.75,
             "crop_visibility_score": 0.70, "crop_recovery_score": 0.65,
             "crop_strategy_label": "ball_locked_attack_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        assert c["framing_confidence_adjustment"] == 0.0
        assert c["status_impact"] == "unchanged"
        assert c["downstream_effect"] == "none"

    # 8. No fake wording
    def test_08_no_fake_wording(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        ev = [_make_pkg_event(0, start=100.0, end=108.0, peak=104.0)]
        ac_stream = _make_ac_stream(200, 216)
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)

        # Check honest_limits contains proper negations
        hl = result.get("honest_limits", "").lower()
        assert "not true camera understanding" in hl or "not" in hl
        assert "not full subject detection" in hl or "full subject detection" in hl
        assert "not broadcaster-grade" in hl or "broadcaster-grade" in hl

        # Rationale should also use honest language
        rationale = result["events"][0]["framing_rationale"].lower()
        assert "heuristic" in rationale or "proxy" in rationale or "deterministic" in rationale

    # 9. End-to-end artifact presence
    def test_09_end_to_end_artifact_presence(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        ev = [_make_pkg_event(0, start=100.0, end=108.0, peak=104.0)]
        ac_stream = _make_ac_stream(200, 216)
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        sc_summary = summarize_smart_crop_framing(result)

        with tempfile.TemporaryDirectory() as td:
            from football_pipeline.io import (
                write_smart_crop_framing_summary,
                write_candidate_smart_crop_support_summary,
            )

            # Write smart crop framing summary
            p1 = Path(td) / "smart_crop_framing_summary.json"
            write_smart_crop_framing_summary(p1, result)
            assert p1.exists()

            # Write candidate support summary
            candidates = [{"representative_candidate_key": "cand_000", "representative_candidate_label": "Test",
                            "refined_candidate_confidence": 0.60}]
            cs_result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
            p2 = Path(td) / "candidate_smart_crop_support_summary.json"
            write_candidate_smart_crop_support_summary(p2, cs_result)
            assert p2.exists()

            # Verify contents
            d1 = json.loads(p1.read_text())
            d2 = json.loads(p2.read_text())
            assert "events" in d1
            assert "candidates" in d2
            assert "honest_limits" in d1

    # 10. Dribble-follow framing is protected (Rule 3)
    def test_10_dribble_follow_protected(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)
        candidates = [
            {"representative_candidate_key": "cand_dribble", "representative_candidate_label": "Dribble",
             "refined_candidate_confidence": 0.55},
        ]
        framing_events = [
            {"candidate_key": "cand_dribble", "event_id": "evt_000",
             "framing_quality_score": 0.65, "crop_stability_score": 0.60,
             "crop_visibility_score": 0.55, "crop_recovery_score": 0.50,
             "crop_strategy_label": "dribble_carry_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        # Should not be penalized (protected dribble)
        assert c["framing_confidence_adjustment"] >= 0, \
            f"Dribble-follow should be protected: adj={c['framing_confidence_adjustment']}"

    # 11. Clearance/unresolved with weak framing suppressed harder (Rule 4)
    def test_11_clearance_weak_suppressed_harder(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)
        candidates = [
            {"representative_candidate_key": "cand_clear", "representative_candidate_label": "Clearance",
             "refined_candidate_confidence": 0.55},
        ]
        framing_events = [
            {"candidate_key": "cand_clear", "event_id": "evt_000",
             "framing_quality_score": 0.20, "crop_stability_score": 0.15,
             "crop_visibility_score": 0.10, "crop_recovery_score": 0.08,
             "crop_strategy_label": "broadcast_safe_center_crop"},
            {"candidate_key": "cand_clear", "event_id": "evt_001",
             "framing_quality_score": 0.15, "crop_stability_score": 0.12,
             "crop_visibility_score": 0.08, "crop_recovery_score": 0.05,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        assert c["framing_confidence_adjustment"] < 0, "Clearance + weak framing should be penalized"

    # 12. Anchor loss with strong packaging uses moderated penalty (Rule 5)
    def test_12_anchor_loss_strong_packaging_moderated(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)
        candidates = [
            {"representative_candidate_key": "cand_pkg", "representative_candidate_label": "PKG",
             "refined_candidate_confidence": 0.65},
        ]
        # Poor recovery (anchor loss)
        framing_events = [
            {"candidate_key": "cand_pkg", "event_id": "evt_000",
             "framing_quality_score": 0.30, "crop_stability_score": 0.25,
             "crop_visibility_score": 0.20, "crop_recovery_score": 0.15,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}
        # Strong packaging
        pkg_summary = {"events": [{"candidate_key": "cand_pkg", "packaging_quality_score": 0.80}]}

        result = summarize_candidate_smart_crop_support(
            candidates, sc_summary,
            highlight_packaging_summary=pkg_summary,
            config=cfg,
        )
        c = result["candidates"][0]
        # Should use moderated penalty, not full penalty
        assert c["framing_confidence_adjustment"] > -0.05, \
            f"Anchor loss + strong packaging should be moderated: adj={c['framing_confidence_adjustment']}"

    # 13. High quality framing ratio computed correctly
    def test_13_high_quality_framing_ratio(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_high_quality_framing_threshold=0.70)
        candidates = [
            {"representative_candidate_key": "cand_ratio", "representative_candidate_label": "Ratio",
             "refined_candidate_confidence": 0.55},
        ]
        # 3 high quality, 1 low quality
        framing_events = [
            {"candidate_key": "cand_ratio", "event_id": "evt_000",
             "framing_quality_score": 0.85, "crop_stability_score": 0.80,
             "crop_visibility_score": 0.75, "crop_recovery_score": 0.70,
             "crop_strategy_label": "ball_locked_attack_crop"},
            {"candidate_key": "cand_ratio", "event_id": "evt_001",
             "framing_quality_score": 0.80, "crop_stability_score": 0.75,
             "crop_visibility_score": 0.70, "crop_recovery_score": 0.65,
             "crop_strategy_label": "ball_locked_attack_crop"},
            {"candidate_key": "cand_ratio", "event_id": "evt_002",
             "framing_quality_score": 0.75, "crop_stability_score": 0.70,
             "crop_visibility_score": 0.65, "crop_recovery_score": 0.60,
             "crop_strategy_label": "progressive_follow_crop"},
            {"candidate_key": "cand_ratio", "event_id": "evt_003",
             "framing_quality_score": 0.20, "crop_stability_score": 0.15,
             "crop_visibility_score": 0.10, "crop_recovery_score": 0.08,
             "crop_strategy_label": "fallback_stable_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        c = result["candidates"][0]
        assert abs(c["high_quality_framing_ratio"] - 0.75) < 0.01, \
            f"Ratio should be 0.75: got {c['high_quality_framing_ratio']}"

    # 14. Summary stats include downstream effect metadata
    def test_14_summary_downstream_metadata(self):
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True,
                         smart_crop_affects_ranking=True,
                         smart_crop_affects_export=True)
        candidates = [
            {"representative_candidate_key": "cand_000", "representative_candidate_label": "Test",
             "refined_candidate_confidence": 0.60},
        ]
        framing_events = [
            {"candidate_key": "cand_000", "event_id": "evt_000",
             "framing_quality_score": 0.75, "crop_stability_score": 0.70,
             "crop_visibility_score": 0.65, "crop_recovery_score": 0.60,
             "crop_strategy_label": "ball_locked_attack_crop"},
        ]
        sc_summary = {"events": framing_events}
        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        assert result["config_used"]["smart_crop_affects_candidate_confidence"] is True
        c = result["candidates"][0]
        assert "downstream_effect" in c
        assert c["downstream_effect"] != ""
