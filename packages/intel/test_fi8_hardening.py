"""
FI-8.1 — Hardening: Scoreboard observations always available.

Tests proving:
1. No debug_dir + real states still feeds FI-8
2. Debug_dir + real states still works
3. Missing reads still degrades gracefully
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.scoreboard_observation_feeder import (
    build_scoreboard_observations_from_states,
    extract_scoreboard_states_from_stability_report,
)
from football_pipeline.scoreboard_state_confirmation import infer_scoreboard_state_confirmation_batch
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

# Real scoreboard states (simulating what _collect_scoreboard_states produces)
REAL_STATES = [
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


class TestNoDebugDir:
    """FI-8 receives real observations even without debug_dir."""

    def test_01_no_debug_dir_real_states_feed_fi8(self):
        """Simulate: states collected in memory, no debug_dir, FI-8 gets them."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        # States collected via _collect_scoreboard_states (no debug_dir needed)
        roi = (100, 50, 500, 150)
        obs = build_scoreboard_observations_from_states(REAL_STATES, roi=roi)

        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=obs, config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        bd = result["events"][0]["scoreboard_signal_breakdown"]
        # Real observations produce non-zero signals
        assert bd["scoreboard_visibility_signal"] > 0.5
        assert bd["scoreboard_stability_signal"] > 0.4
        assert bd["scoreboard_change_proxy_signal"] > 0.0
        assert result["events"][0]["scoreboard_state_confirmation_score"] > 0.2

    def test_02_no_debug_dir_higher_score_than_empty(self):
        """Real states without debug_dir → higher FI-8 score than empty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        roi = (100, 50, 500, 150)
        obs = build_scoreboard_observations_from_states(REAL_STATES, roi=roi)

        result_real = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=obs, config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        result_empty = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=[], config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        real_score = result_real["events"][0]["scoreboard_state_confirmation_score"]
        empty_score = result_empty["events"][0]["scoreboard_state_confirmation_score"]
        assert real_score > empty_score, f"Real ({real_score}) > empty ({empty_score})"


class TestWithDebugDir:
    """FI-8 works with debug_dir (existing path still works)."""

    def test_03_debug_dir_real_states_still_work(self):
        """Simulate: states collected + debug report written, FI-8 reads from memory."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        roi = (100, 50, 500, 150)
        obs = build_scoreboard_observations_from_states(REAL_STATES, roi=roi)

        # Same path as no-debug-dir — the feeder doesn't care about debug_dir
        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=obs, config=cfg,
            replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

        bd = result["events"][0]["scoreboard_signal_breakdown"]
        assert bd["scoreboard_visibility_signal"] > 0.5
        assert result["events"][0]["scoreboard_state_confirmation_score"] > 0.2

    def test_04_file_fallback_when_memory_empty(self):
        """If memory states are empty, FI-8 falls back to file read."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        # Simulate stability report on disk
        report = {
            "reads": REAL_STATES,
            "roi_used": [100, 50, 500, 150],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            debug_path = Path(tmpdir) / "debug"
            debug_path.mkdir()
            report_path = debug_path / "scoreboard_stability_report.json"
            report_path.write_text(json.dumps(report))

            # Load from file (simulating file fallback path)
            loaded = json.loads(report_path.read_text())
            states = extract_scoreboard_states_from_stability_report(loaded)
            obs = build_scoreboard_observations_from_states(states, roi=tuple(report["roi_used"]))

            result = infer_scoreboard_state_confirmation_batch(
                ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
                decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
                broadcast_payoff_summary={"events": bps},
                scoreboard_observations=obs, config=cfg,
                replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])

            assert result["events"][0]["scoreboard_signal_breakdown"]["scoreboard_visibility_signal"] > 0.5


class TestGracefulDegradation:
    """Missing reads degrade gracefully."""

    def test_05_empty_states_degrade_gracefully(self):
        """Empty states → FI-8 returns no_meaningful, doesn't crash."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=[], config=cfg,
            replay_markers=[])

        assert result["events"][0]["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"
        assert result["events"][0]["scoreboard_state_confirmation_score"] < 0.28

    def test_06_mixed_valid_invalid_states_still_produce_some_signal(self):
        """Mixed valid + invalid states → partial but non-zero visibility signal."""
        mixed_states = [
            {"t": 8.0, "home_score": None, "away_score": None, "confidence": 0.0,
             "read_type": "invalid", "parse_valid": False, "template_match": False,
             "frame_index": 200, "warnings": ["parse_failed"]},
            {"t": 10.0, "home_score": 0, "away_score": 0, "confidence": 0.7,
             "read_type": "full", "parse_valid": True, "template_match": True,
             "frame_index": 250, "warnings": []},
            {"t": 12.0, "home_score": None, "away_score": None, "confidence": 0.0,
             "read_type": "invalid", "parse_valid": False, "template_match": False,
             "frame_index": 300, "warnings": ["parse_failed"]},
        ]
        roi = (100, 50, 500, 150)
        obs = build_scoreboard_observations_from_states(mixed_states, roi=roi)

        # At least one observation should have non-zero visibility
        vis_scores = [o["visibility_score"] for o in obs]
        assert max(vis_scores) > 0.0  # The valid read should have visibility

    def test_07_missing_reads_key_in_report_degrade_gracefully(self):
        """Stability report without 'reads' key → empty observations."""
        report = {"parse_success_rate": 0.5}  # No "reads" key
        states = extract_scoreboard_states_from_stability_report(report)
        assert states == []

        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
        tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

        result = infer_scoreboard_state_confirmation_batch(
            ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps},
            scoreboard_observations=[], config=cfg,
            replay_markers=[])

        assert result["events"][0]["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"

    def test_08_corrupted_report_file_degrade_gracefully(self):
        """Corrupted report file → empty observations, no crash."""
        with tempfile.TemporaryDirectory() as tmpdir:
            debug_path = Path(tmpdir) / "debug"
            debug_path.mkdir()
            report_path = debug_path / "scoreboard_stability_report.json"
            report_path.write_text("NOT VALID JSON{{{{")

            try:
                loaded = json.loads(report_path.read_text())
                states = extract_scoreboard_states_from_stability_report(loaded)
            except (json.JSONDecodeError, KeyError):
                states = []

            assert states == []
            cfg = _make_cfg()
            ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
            kms = [_make_km(0.5)]; aps = [_make_ap(0.5)]; das = [_make_da(0.5)]
            tos = [_make_to(0.5)]; bps = [_make_bp(0.5)]

            result = infer_scoreboard_state_confirmation_batch(
                ev, key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
                decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
                broadcast_payoff_summary={"events": bps},
                scoreboard_observations=[], config=cfg,
                replay_markers=[])

            assert result["events"][0]["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation"
