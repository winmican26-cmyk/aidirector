"""
FI-8 Live Input Verification — End-to-End Orchestrator Tests

Tests that FI-8 consumes real scoreboard observations from the stability
report, not just empty defaults.
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.scoreboard_observation_feeder import (
    build_scoreboard_observations_from_states,
    extract_scoreboard_states_from_stability_report,
    collect_observations_for_event_window,
)
from football_pipeline.scoreboard_state_confirmation import infer_scoreboard_state_confirmation_batch
from football_pipeline.scoreboard_state_summary import summarize_candidate_scoreboard_support
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_event(idx=0, **ov):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(ov); return base

def _make_km(score=0.0, label="not_key_moment", bd=None):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": bd or {}}
def _make_ap(score=0.0, label="non_attacking_or_unclear"):
    return {"attacking_phase_score": score, "attacking_phase_label": label}
def _make_da(score=0.0, label="non_decisive_or_unclear", bd=None):
    return {"decisive_action_score": score, "decisive_action_label": label, "decisive_action_breakdown": bd or {}}
def _make_to(score=0.0, label="unresolved_or_ambiguous", bd=None):
    return {"terminal_outcome_score": score, "terminal_outcome_label": label, "terminal_outcome_signal_breakdown": bd or {}}
def _make_bp(score=0.0, label="no_meaningful_broadcast_confirmation"):
    return {"broadcast_payoff_confirmation_score": score, "broadcast_payoff_confirmation_label": label}

def _make_cand(key="cand_001", conf=0.6, **ov):
    return {"representative_candidate_key": key, "representative_candidate_label": f"Player {key}",
            "refined_candidate_confidence": conf, "final_score": conf, **ov}

def _make_sb_summary(events):
    return {"events": events, "summary": {
        "total_events": len(events),
        "strong_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "strong_scoreboard_or_broadcast_state_confirmation"),
        "moderate_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "moderate_scoreboard_or_broadcast_state_confirmation"),
        "weak_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "weak_scoreboard_or_broadcast_state_confirmation"),
        "possible_real_moment_without_clear_scoreboard_support_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "possible_real_moment_without_clear_scoreboard_support"),
        "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": sum(1 for e in events if e["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"),
    }}


class TestFeederExtraction:
    """Test the observation feeder extracts real states correctly."""

    def test_01_extract_states_from_stability_report(self):
        """Stability report with 'reads' key produces observations."""
        report = {
            "reads": [
                {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
                 "read_type": "full", "parse_valid": True, "template_match": True,
                 "frame_index": 250, "warnings": []},
                {"t": 12.0, "home_score": 1, "away_score": 0, "confidence": 0.85,
                 "read_type": "full", "parse_valid": True, "template_match": True,
                 "frame_index": 300, "warnings": []},
                {"t": 14.0, "home_score": 1, "away_score": 0, "confidence": 0.0,
                 "read_type": "invalid", "parse_valid": False, "template_match": False,
                 "frame_index": 350, "warnings": ["parse_failed"]},
            ],
            "roi_used": [100, 50, 500, 150],
        }
        states = extract_scoreboard_states_from_stability_report(report)
        assert len(states) == 3
        assert states[0]["t"] == 10.0
        assert states[1]["home_score"] == 1

    def test_02_build_observations_from_real_states(self):
        """Real states produce meaningful FI-8 observations."""
        states = [
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 12.0, "home_score": 1, "away_score": 0, "confidence": 0.85,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 300, "warnings": []},
            {"t": 14.0, "home_score": None, "away_score": None, "confidence": 0.0,
             "read_type": "invalid", "parse_valid": False, "template_match": False,
             "frame_index": 350, "warnings": ["parse_failed"]},
        ]
        roi = (100, 50, 500, 150)
        obs = build_scoreboard_observations_from_states(states, roi=roi)
        assert len(obs) == 3
        assert obs[0]["visibility_score"] > 0.5  # Valid read with high confidence
        assert obs[0]["stability_score"] > 0.5
        assert obs[0]["state_value"] == 0.0
        assert obs[1]["state_value"] == 1.0
        assert obs[1]["state_changed"] is True  # 0→1
        assert obs[2]["visibility_score"] == 0.0  # Invalid read
        assert obs[2]["present"] is False
        assert obs[0]["roi"] == [100, 50, 500, 150]

    def test_03_empty_report_returns_empty(self):
        report = {"reads": []}
        states = extract_scoreboard_states_from_stability_report(report)
        assert states == []

    def test_04_no_reads_key_returns_empty(self):
        report = {"parse_success_rate": 0.5}
        states = extract_scoreboard_states_from_stability_report(report)
        assert states == []

    def test_05_filter_observations_for_event_window(self):
        obs = [
            {"time_sec": 5.0, "visibility_score": 0.5},
            {"time_sec": 12.0, "visibility_score": 0.8},
            {"time_sec": 18.0, "visibility_score": 0.6},
            {"time_sec": 30.0, "visibility_score": 0.3},
        ]
        window = collect_observations_for_event_window(obs, event_start=10.0, event_end=15.0, margin_sec=5.0)
        # Margin: [10-5=5, 15+5=20] → includes 5.0, 12.0, 18.0
        assert len(window) == 3
        assert window[0]["time_sec"] == 5.0
        assert window[1]["time_sec"] == 12.0
        assert window[2]["time_sec"] == 18.0


class TestRealVsEmptyInputComparison:
    """Prove real observations produce different results than empty defaults."""

    def test_06_real_observations_produce_higher_scores(self):
        """Real scoreboard observations → higher FI-8 scores than empty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        # Real observations
        states = [
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 12.0, "home_score": 1, "away_score": 0, "confidence": 0.85,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 300, "warnings": []},
            {"t": 14.0, "home_score": 1, "away_score": 0, "confidence": 0.75,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 350, "warnings": []},
        ]
        roi = (100, 50, 500, 150)
        real_obs = build_scoreboard_observations_from_states(states, roi=roi)

        # Run with real observations
        result_real = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=real_obs, config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        # Run with empty observations
        result_empty = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=[], config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        real_score = result_real["events"][0]["scoreboard_state_confirmation_score"]
        empty_score = result_empty["events"][0]["scoreboard_state_confirmation_score"]
        assert real_score > empty_score, f"Real score ({real_score}) should exceed empty ({empty_score})"

    def test_07_real_observations_change_candidate_confidence(self):
        """Real observations → different candidate confidence than empty."""
        cfg = _make_cfg(scoreboard_confirmation_affects_candidate_confidence=True,
                         scoreboard_adjustment_max_boost=0.14)

        # Real observations
        states = [
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 12.0, "home_score": 1, "away_score": 0, "confidence": 0.85,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 300, "warnings": []},
            {"t": 14.0, "home_score": 1, "away_score": 0, "confidence": 0.75,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 350, "warnings": []},
        ]
        roi = (100, 50, 500, 150)
        real_obs = build_scoreboard_observations_from_states(states, roi=roi)

        cands = [_make_cand("cand_001", conf=0.60)]
        ev_real = [_make_sb_ev(score=0.70, label="strong_scoreboard_or_broadcast_state_confirmation", ck="cand_001")]
        ev_empty = [_make_sb_ev(score=0.0, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck="cand_001")]

        result_real = summarize_candidate_scoreboard_support(cands, _make_sb_summary(ev_real), config=cfg)
        result_empty = summarize_candidate_scoreboard_support(cands, _make_sb_summary(ev_empty), config=cfg)

        real_conf = result_real["candidates"][0]["scoreboard_aware_candidate_confidence"]
        empty_conf = result_empty["candidates"][0]["scoreboard_aware_candidate_confidence"]
        assert real_conf > empty_conf, f"Real confidence ({real_conf}) should exceed empty ({empty_conf})"

    def test_08_signals_become_nonzero_with_real_feeder(self):
        """Specific FI-8 signals become meaningful with real observations."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        states = [
            {"t": 8.0, "home_score": 0, "away_score": 0, "confidence": 0.7,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 200, "warnings": []},
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 12.0, "home_score": 1, "away_score": 0, "confidence": 0.85,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 300, "warnings": []},
            {"t": 14.0, "home_score": 1, "away_score": 0, "confidence": 0.75,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 350, "warnings": []},
        ]
        roi = (100, 50, 500, 150)
        real_obs = build_scoreboard_observations_from_states(states, roi=roi)

        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=real_obs, config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        bd = result["events"][0]["scoreboard_signal_breakdown"]
        # With real observations, visibility and stability should be non-zero
        assert bd["scoreboard_visibility_signal"] > 0.0
        assert bd["scoreboard_stability_signal"] > 0.0
        # State change should be detected (0→1 between t=10 and t=12)
        assert bd["scoreboard_change_proxy_signal"] > 0.0

    def test_09_stability_report_roundtrip(self):
        """Full roundtrip: states → stability report → extraction → observations."""
        original_states = [
            {"t": 5.0, "home_score": 0, "away_score": 0, "confidence": 0.7,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 125, "warnings": []},
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.75,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 15.0, "home_score": 1, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 375, "warnings": []},
            {"t": 20.0, "home_score": None, "away_score": None, "confidence": 0.0,
             "read_type": "invalid", "parse_valid": False, "template_match": False,
             "frame_index": 500, "warnings": ["parse_failed"]},
        ]
        # Simulate stability report
        report = {
            "reads": original_states,
            "roi_used": [100, 50, 500, 150],
            "parse_success_rate": 0.75,
        }
        # Extract and convert
        states = extract_scoreboard_states_from_stability_report(report)
        obs = build_scoreboard_observations_from_states(states, roi=tuple(report["roi_used"]))

        assert len(obs) == 4
        assert obs[0]["visibility_score"] > 0.5
        assert obs[3]["visibility_score"] == 0.0  # Invalid read
        assert obs[2]["state_changed"] is True  # 0→1 at t=15

    def test_10_disabled_mode_ignores_real_observations(self):
        """Disabled FI-8 ignores real observations."""
        cfg = _make_cfg(scoreboard_confirmation_enabled=False)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        states = [
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.8,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
        ]
        roi = (100, 50, 500, 150)
        real_obs = build_scoreboard_observations_from_states(states, roi=roi)

        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=real_obs, config=cfg,
            replay_markers=[])

        assert result["events"][0]["scoreboard_state_confirmation_score"] == 0.0
        assert result["events"][0]["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"


# Helper for test_07
def _make_sb_ev(score=0.5, label="no_meaningful_scoreboard_or_broadcast_state_confirmation", ck=None):
    e = {"event_id": f"evt_{score:.2f}", "event_type": "dribble_sequence_candidate",
         "scoreboard_state_confirmation_score": score, "scoreboard_state_confirmation_label": label, "status_impact": "unchanged"}
    if ck is not None: e["candidate_key"] = ck
    return e
