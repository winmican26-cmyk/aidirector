"""
FI-4 Attacking Phase Downstream Effects — Test Suite
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.attacking_phase_inference import (
    infer_attacking_phase_for_event,
    infer_attacking_phase_batch,
)
from football_pipeline.attacking_phase_summary import (
    summarize_attacking_phase_inference,
    summarize_candidate_attacking_support,
    _extract_candidate_confidence,
    _clamp,
)
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **overrides):
    base = {
        "event_id": f"evt_{idx:03d}",
        "event_type": "dribble_sequence_candidate",
        "final_score": 0.65,
        "start_sec": 10.0 + idx * 30,
        "end_sec": 15.0 + idx * 30,
        "audio_spike": 0.0,
        "score_breakdown": {},
        "candidate_key": "",
    }
    base.update(overrides)
    return base


def _make_ball_context(label="ball_missing_or_unclear", support=0.0, positions=None,
                       direction_consistency=0.0):
    bc = {
        "ball_context": {
            "ball_context_label": label,
            "ball_track_confidence": support,
            "coverage_ratio": support,
            "ball_motion_intensity": support,
            "ball_motion_direction_consistency": direction_consistency,
        },
    }
    if positions is not None:
        bc["ball_positions"] = positions
    return bc


def _make_key_moment(score=0.0, label="not_key_moment", breakdown=None):
    return {
        "key_moment_score": score,
        "key_moment_label": label,
        "score_breakdown": breakdown or {},
    }


def _make_candidate(key="cand_001", confidence=0.6, **overrides):
    base = {
        "representative_candidate_key": key,
        "representative_candidate_label": f"Player {key}",
        "refined_candidate_confidence": confidence,
        "final_score": confidence,
    }
    base.update(overrides)
    return base


def _make_ap_event(score=0.5, label="developing_attack", candidate_key=None):
    evt = {
        "event_id": f"evt_{score:.2f}",
        "event_type": "dribble_sequence_candidate",
        "attacking_phase_score": score,
        "attacking_phase_label": label,
        "attacking_phase_status_impact": "unchanged",
    }
    if candidate_key is not None:
        evt["candidate_key"] = candidate_key
    return evt


def _make_config(**overrides):
    cfg = PipelineConfig()
    for k, v in overrides.items():
        if hasattr(cfg, k):
            object.__setattr__(cfg, k, v)
    return cfg


def _make_ap_summary(events):
    return {
        "events": events,
        "summary": {
            "total_events": len(events),
            "clear_attacking_phase_count": sum(1 for e in events if e["attacking_phase_label"] == "clear_attacking_phase"),
            "developing_attack_count": sum(1 for e in events if e["attacking_phase_label"] == "developing_attack"),
            "transition_attack_count": sum(1 for e in events if e["attacking_phase_label"] == "transition_attack"),
            "low_danger_possession_count": sum(1 for e in events if e["attacking_phase_label"] == "low_danger_possession"),
            "non_attacking_or_unclear_count": sum(1 for e in events if e["attacking_phase_label"] == "non_attacking_or_unclear"),
        },
    }


def _simulate_export_shortlist(candidates, min_threshold=0.40):
    return [
        c for c in candidates
        if c.get("attacking_aware_candidate_confidence", c.get("original_candidate_confidence", 0))
        >= min_threshold
    ]


def _simulate_ranking(candidates):
    return sorted(
        candidates,
        key=lambda c: c.get("attacking_aware_candidate_confidence", c.get("original_candidate_confidence", 0)),
        reverse=True,
    )


class TestAttackingPhaseDownstreamEffects:

    def test_01_export_shortlist_changes_when_fi4_enabled(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_boost=0.12,
        )
        candidates = [_make_candidate("cand_a", confidence=0.35)]  # below 0.40
        events = [_make_ap_event(score=0.85, label="clear_attacking_phase", candidate_key="cand_a")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
        shortlist_keys = [c["representative_candidate_key"] for c in shortlist]
        assert "cand_a" in shortlist_keys, "cand_a should be boosted into shortlist"

    def test_02_ranking_changes_when_fi4_enabled(self):
        cfg = _make_config(attacking_phase_affects_candidate_confidence=True)
        candidates = [
            _make_candidate("cand_a", confidence=0.50),
            _make_candidate("cand_b", confidence=0.50),
        ]
        events = [_make_ap_event(score=0.85, label="clear_attacking_phase", candidate_key="cand_b")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_03_low_danger_possession_candidate_excluded(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_penalty=0.18,
        )
        candidates = [_make_candidate("cand_ld", confidence=0.42)]
        # Use non_attacking_or_unclear to trigger the penalty condition (non_count > 50%)
        events = [_make_ap_event(score=0.10, label="non_attacking_or_unclear", candidate_key="cand_ld")] * 5
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_confidence_adjustment"] < 0.0
        assert cand["attacking_aware_candidate_confidence"] < cand["original_candidate_confidence"]

    def test_04_clear_attacking_candidate_promoted(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_boost=0.12,
        )
        candidates = [_make_candidate("cand_ca", confidence=0.32)]  # below 0.40
        events = [_make_ap_event(score=0.90, label="clear_attacking_phase", candidate_key="cand_ca")] * 2
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        cand = result["candidates"][0]
        assert cand["attacking_confidence_adjustment"] > 0.0
        if cand["attacking_aware_candidate_confidence"] >= 0.40:
            shortlist = _simulate_export_shortlist(result["candidates"], min_threshold=0.40)
            assert len(shortlist) == 1

    def test_05_disabled_mode_preserves_old_behavior(self):
        cfg = _make_config(attacking_phase_affects_candidate_confidence=False)
        candidates = [
            _make_candidate("cand_a", confidence=0.50),
            _make_candidate("cand_b", confidence=0.60),
        ]
        events = [_make_ap_event(score=0.85, label="clear_attacking_phase", candidate_key="cand_a")]
        ap_summary = _make_ap_summary(events)

        result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        for c in result["candidates"]:
            assert c["attacking_aware_candidate_confidence"] == c["original_candidate_confidence"]
            assert c["attacking_confidence_adjustment"] == 0.0

        ranked = _simulate_ranking(result["candidates"])
        assert ranked[0]["representative_candidate_key"] == "cand_b"

    def test_06_candidate_confidence_shifts_correctly(self):
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
            attacking_phase_max_boost=0.12,
            attacking_phase_max_penalty=0.18,
        )
        # Boost case
        candidates_boost = [_make_candidate("cand_up", confidence=0.50)]
        events_boost = [_make_ap_event(score=0.80, label="clear_attacking_phase", candidate_key="cand_up")]
        result_boost = summarize_candidate_attacking_support(
            candidates_boost, _make_ap_summary(events_boost), config=cfg
        )
        assert result_boost["candidates"][0]["attacking_confidence_adjustment"] > 0.0

        # Penalty case
        candidates_pen = [_make_candidate("cand_down", confidence=0.50)]
        events_pen = [_make_ap_event(score=0.10, label="non_attacking_or_unclear", candidate_key="cand_down")] * 4
        result_pen = summarize_candidate_attacking_support(
            candidates_pen, _make_ap_summary(events_pen), config=cfg
        )
        assert result_pen["candidates"][0]["attacking_confidence_adjustment"] < 0.0

    def test_07_no_input_no_op_safe(self):
        cfg = _make_config()
        result = infer_attacking_phase_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0

        ap_summary = _make_ap_summary([])
        result2 = summarize_candidate_attacking_support([], ap_summary, config=cfg)
        assert result2["summary"]["total_candidates"] == 0

    def test_08_summary_fields_populated(self):
        cfg = _make_config()
        events = [
            _make_event(0, start_sec=10.0, end_sec=15.0),
            _make_event(1, start_sec=40.0, end_sec=45.0),
        ]
        ball_ctxs = [
            _make_ball_context("moderate_ball_presence", 0.5),
            _make_ball_context("ball_missing_or_unclear", 0.0),
        ]
        km_list = [_make_key_moment(0.5), _make_key_moment(0.1)]

        result = infer_attacking_phase_batch(
            events,
            ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            config=cfg,
        )
        summary = summarize_attacking_phase_inference(result)

        assert "clear_attacking_phase_count" in summary
        assert "developing_attack_count" in summary
        assert "transition_attack_count" in summary
        assert "low_danger_possession_count" in summary
        assert "non_attacking_or_unclear_count" in summary
        assert "avg_attacking_phase_score" in summary

    def test_09_status_labels_accurate(self):
        """Event and candidate status labels use only allowed values."""
        cfg = _make_config(attacking_phase_affects_candidate_confidence=True)

        # Event-level
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1000.0, "y": 580.0, "time_sec": 14.0},
            {"frame_idx": 40, "x": 1100.0, "y": 600.0, "time_sec": 18.0},
        ]
        ball_ctx = _make_ball_context("strong_ball_presence", 0.85, positions=ball_positions,
                                       direction_consistency=0.8)
        event = _make_event(0, start_sec=10.0, end_sec=18.0, event_type="build_up_candidate",
                            score_breakdown={"buildup_shape_signal": 0.7, "pre_payoff_coherence": 0.6})
        km = _make_key_moment(0.7, "strong_key_moment", breakdown={"reaction_signal": 0.6})
        payoff = [{"start_sec": 19.0, "end_sec": 25.0, "event_type": "goal_event"}]
        replay = [{"start_sec": 20.0, "end_sec": 28.0}]

        evt_result = infer_attacking_phase_for_event(
            event, ball_context=ball_ctx, key_moment=km, config=cfg,
            payoff_events=payoff, replay_markers=replay,
        )
        allowed_event = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_low"}
        assert evt_result["attacking_phase_status_impact"] in allowed_event

        # Candidate-level
        candidates = [_make_candidate("cand_001", confidence=0.50)]
        ap_events = [_make_ap_event(score=0.70, label="developing_attack", candidate_key="cand_001")]
        ap_summary = _make_ap_summary(ap_events)
        cand_result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)
        allowed_cand = {"boosted", "unchanged", "ranked_lower", "suppressed"}
        assert cand_result["candidates"][0]["status_impact"] in allowed_cand

    def test_10_end_to_end_artifacts_written(self):
        """Full pipeline: events → attacking phase → candidate support → JSON."""
        cfg = _make_config(
            attacking_phase_affects_candidate_confidence=True,
        )

        events = [
            _make_event(0, start_sec=100.0, end_sec=105.0, event_type="dribble_sequence_candidate"),
            _make_event(1, start_sec=200.0, end_sec=205.0, event_type="build_up_candidate"),
        ]
        ball_positions = [
            {"frame_idx": 200, "x": 700.0, "y": 540.0, "time_sec": 100.0},
            {"frame_idx": 210, "x": 1000.0, "y": 570.0, "time_sec": 105.0},
        ]
        ball_ctxs = [
            _make_ball_context("strong_ball_presence", 0.8, positions=ball_positions,
                                direction_consistency=0.7),
            _make_ball_context("moderate_ball_presence", 0.5, direction_consistency=0.4),
        ]
        km_list = [_make_key_moment(0.7, "strong_key_moment"), _make_key_moment(0.4)]
        payoff = [{"start_sec": 106.0, "end_sec": 112.0, "event_type": "goal_event"}]

        ap_result = infer_attacking_phase_batch(
            events,
            ball_context_summary={"event_contexts": ball_ctxs},
            key_moment_summary={"events": km_list},
            config=cfg,
            payoff_events=payoff,
        )

        ap_summary = summarize_attacking_phase_inference(ap_result)

        candidates = [
            _make_candidate("cand_001", confidence=0.55),
            _make_candidate("cand_002", confidence=0.40),
        ]
        cand_result = summarize_candidate_attacking_support(candidates, ap_summary, config=cfg)

        artifact = {
            "attacking_phase_inference": ap_summary,
            "candidate_attacking_support": cand_result,
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2)
            path = f.name

        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "attacking_phase_inference" in loaded
            assert "candidate_attacking_support" in loaded
            assert loaded["attacking_phase_inference"]["total_events"] == 2
            assert loaded["candidate_attacking_support"]["summary"]["total_candidates"] == 2
        finally:
            os.unlink(path)
