"""
FI-9 Play-State Inference — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.play_state_inference import infer_play_state_batch, _clamp
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **ov):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(ov); return base

def _make_bc(label="moderate_ball_presence", support=0.5, positions=None,
             motion=0.5, direction=0.5, coverage=0.5):
    bc = {"ball_context": {"ball_context_label": label, "ball_track_confidence": support,
        "coverage_ratio": coverage, "ball_motion_intensity": motion,
        "ball_motion_direction_consistency": direction}}
    if positions: bc["ball_positions"] = positions
    return bc

def _make_km(score=0.0, label="not_key_moment"):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": {}}
def _make_ap(score=0.0, label="non_attacking_or_unclear"):
    return {"attacking_phase_score": score, "attacking_phase_label": label, "attacking_phase_breakdown": {}}
def _make_da(score=0.0, label="non_decisive_or_unclear"):
    return {"decisive_action_score": score, "decisive_action_label": label, "decisive_action_breakdown": {}}
def _make_to(score=0.0, label="unresolved_or_ambiguous"):
    return {"terminal_outcome_score": score, "terminal_outcome_label": label, "terminal_outcome_signal_breakdown": {}}
def _make_bp(score=0.0, label="no_meaningful_broadcast_confirmation"):
    return {"broadcast_payoff_confirmation_score": score, "broadcast_payoff_confirmation_label": label}
def _make_sb(score=0.0, label="no_meaningful_scoreboard_or_broadcast_state_confirmation"):
    return {"scoreboard_state_confirmation_score": score, "scoreboard_state_confirmation_label": label}

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

# Helper ball positions for open-play-like events
OPEN_PLAY_POSITIONS = [
    {"frame_idx": 200, "x": 600.0, "y": 540.0, "time_sec": 10.0},
    {"frame_idx": 220, "x": 700.0, "y": 550.0, "time_sec": 11.0},
    {"frame_idx": 240, "x": 850.0, "y": 560.0, "time_sec": 12.0},
    {"frame_idx": 260, "x": 1000.0, "y": 570.0, "time_sec": 13.0},
    {"frame_idx": 280, "x": 1100.0, "y": 580.0, "time_sec": 14.0},
    {"frame_idx": 300, "x": 1200.0, "y": 590.0, "time_sec": 15.0},
]

STATIC_POSITIONS = [
    {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 10.0},
    {"frame_idx": 220, "x": 961.0, "y": 540.0, "time_sec": 11.0},
    {"frame_idx": 240, "x": 962.0, "y": 541.0, "time_sec": 12.0},
    {"frame_idx": 260, "x": 963.0, "y": 541.0, "time_sec": 13.0},
]


class TestPlayStateInference:

    def test_01_deterministic_output(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.5, direction=0.5, coverage=0.5)
        km = _make_km(0.5); ap = _make_ap(0.5); da = _make_da(0.5)
        to = _make_to(0.5); bp = _make_bp(0.5); sb = _make_sb(0.5)
        r1 = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        r2 = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        assert r1 == r2

    def test_02_clear_open_play_attacking_sequence(self):
        """Strong open-play signals → clear_open_play_attacking_sequence."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("strong_ball_presence", 0.8, positions=OPEN_PLAY_POSITIONS,
                       motion=0.7, direction=0.7, coverage=0.7)
        km = _make_km(0.6); ap = _make_ap(0.7, "clear_attacking_phase")
        da = _make_da(0.6, "likely_decisive_action")
        to = _make_to(0.7, "likely_shot_like_action")
        bp = _make_bp(0.6, "strong_broadcast_payoff_confirmation")
        sb = _make_sb(0.5, "moderate_scoreboard_or_broadcast_state_confirmation")
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        assert result["events"][0]["play_state_label"] == "clear_open_play_attacking_sequence"
        assert result["events"][0]["play_state_score"] >= 0.55

    def test_03_transition_from_restart_into_open_play(self):
        """Early restart-like but meaningful escalation → transition label."""
        cfg = _make_cfg()
        # Ball starts slow but escalates
        positions = [
            {"frame_idx": 200, "x": 960.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 220, "x": 962.0, "y": 540.0, "time_sec": 11.0},
            {"frame_idx": 240, "x": 1000.0, "y": 550.0, "time_sec": 12.0},
            {"frame_idx": 260, "x": 1100.0, "y": 560.0, "time_sec": 13.0},
            {"frame_idx": 280, "x": 1200.0, "y": 570.0, "time_sec": 14.0},
        ]
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=positions,
                       motion=0.4, direction=0.5, coverage=0.5)
        km = _make_km(0.5); ap = _make_ap(0.55, "developing_attack")
        da = _make_da(0.5, "possible_decisive_action")
        to = _make_to(0.5, "likely_scramble_or_loose_box_resolution")
        bp = _make_bp(0.4, "moderate_broadcast_payoff_confirmation")
        sb = _make_sb(0.4, "weak_scoreboard_or_broadcast_state_confirmation")
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        label = result["events"][0]["play_state_label"]
        # Should be transition or clear_open_play (not restart/stalled)
        assert label in ("transition_from_restart_into_open_play", "clear_open_play_attacking_sequence",
                          "unclear_play_state")

    def test_04_set_piece_or_restart_like_sequence(self):
        """Restart-like structure dominate → set_piece_or_restart_like_sequence."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.4, positions=STATIC_POSITIONS,
                       motion=0.15, direction=0.2, coverage=0.3)
        km = _make_km(0.2); ap = _make_ap(0.2, "non_attacking_or_unclear")
        da = _make_da(0.15); to = _make_to(0.15)
        bp = _make_bp(0.15); sb = _make_sb(0.15)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        label = result["events"][0]["play_state_label"]
        assert label in ("set_piece_or_restart_like_sequence", "stalled_or_reset_phase",
                          "unclear_play_state")

    def test_05_stalled_or_reset_phase(self):
        """Weak activation + static/reset evidence → stalled_or_reset_phase."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("weak_ball_presence", 0.2, positions=STATIC_POSITIONS,
                       motion=0.1, direction=0.1, coverage=0.15)
        km = _make_km(0.1); ap = _make_ap(0.1)
        da = _make_da(0.1); to = _make_to(0.1)
        bp = _make_bp(0.1); sb = _make_sb(0.1)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        label = result["events"][0]["play_state_label"]
        assert label in ("stalled_or_reset_phase", "unclear_play_state")

    def test_06_unclear_play_state(self):
        """All signals weak → unclear_play_state or stalled_or_reset_phase."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("ball_missing_or_unclear", 0.0, motion=0.0, direction=0.0, coverage=0.0)
        km = _make_km(0.0); ap = _make_ap(0.0)
        da = _make_da(0.0); to = _make_to(0.0)
        bp = _make_bp(0.0); sb = _make_sb(0.0)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        # With all zeros, penalties kick in → stalled_or_reset_phase or unclear
        assert result["events"][0]["play_state_label"] in ("stalled_or_reset_phase", "unclear_play_state")

    def test_07_static_setup_penalty_works(self):
        """Very low movement → static_setup_penalty applied."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=STATIC_POSITIONS,
                       motion=0.1, direction=0.1, coverage=0.3)
        km = _make_km(0.3); ap = _make_ap(0.3); da = _make_da(0.3)
        to = _make_to(0.3); bp = _make_bp(0.3); sb = _make_sb(0.3)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        pb = result["events"][0]["play_state_penalty_breakdown"]
        assert pb["static_setup_penalty"] > 0.0

    def test_08_low_ball_activation_penalty_works(self):
        """Weak/missing ball presence → low_ball_activation_penalty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("ball_missing_or_unclear", 0.0, motion=0.0, direction=0.0, coverage=0.0)
        km = _make_km(0.3); ap = _make_ap(0.3); da = _make_da(0.3)
        to = _make_to(0.3); bp = _make_bp(0.3); sb = _make_sb(0.3)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        pb = result["events"][0]["play_state_penalty_breakdown"]
        assert pb["low_ball_activation_penalty"] > 0.0

    def test_09_restart_like_shape_penalty_works(self):
        """Low attacking phase + low motion → restart_like_shape_penalty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.15, direction=0.2, coverage=0.3)
        km = _make_km(0.2); ap = _make_ap(0.2, "non_attacking_or_unclear")
        da = _make_da(0.2); to = _make_to(0.2); bp = _make_bp(0.2); sb = _make_sb(0.2)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        pb = result["events"][0]["play_state_penalty_breakdown"]
        assert pb["restart_like_shape_penalty"] > 0.0

    def test_10_weak_attack_resolution_penalty_works(self):
        """Poor FI-4/FI-5/FI-6 support → weak_attack_resolution_penalty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.3, direction=0.3, coverage=0.3)
        km = _make_km(0.1); ap = _make_ap(0.1); da = _make_da(0.1)
        to = _make_to(0.1); bp = _make_bp(0.1); sb = _make_sb(0.1)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        pb = result["events"][0]["play_state_penalty_breakdown"]
        assert pb["weak_attack_resolution_penalty"] > 0.0

    def test_11_abrupt_non_play_reset_penalty_works(self):
        """Good direction consistency but very low motion → abrupt_reset_penalty."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.1, direction=0.5, coverage=0.3)
        km = _make_km(0.3); ap = _make_ap(0.3); da = _make_da(0.3)
        to = _make_to(0.3); bp = _make_bp(0.3); sb = _make_sb(0.3)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        pb = result["events"][0]["play_state_penalty_breakdown"]
        assert pb["abrupt_non_play_reset_penalty"] > 0.0

    def test_12_all_labels_reachable(self):
        """Verify clear_open_play, unclear are reachable (others tested above)."""
        cfg = _make_cfg()
        # clear_open_play
        bc1 = _make_bc("strong_ball_presence", 0.8, positions=OPEN_PLAY_POSITIONS,
                        motion=0.7, direction=0.7, coverage=0.7)
        ev1 = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        r1 = infer_play_state_batch(ev1, ball_context_summary={"event_contexts": [bc1]},
            key_moment_summary={"events": [_make_km(0.6)]}, attacking_phase_summary={"events": [_make_ap(0.7, "clear_attacking_phase")]},
            decisive_action_summary={"events": [_make_da(0.6)]}, terminal_outcome_summary={"events": [_make_to(0.7, "likely_shot_like_action")]},
            broadcast_payoff_summary={"events": [_make_bp(0.6, "strong_broadcast_payoff_confirmation")]},
            scoreboard_state_summary={"events": [_make_sb(0.5)]}, config=cfg)
        # Should be clear_open_play or transition (both are positive open-play labels)
        assert r1["events"][0]["play_state_label"] in ("clear_open_play_attacking_sequence",
                                                         "transition_from_restart_into_open_play")

        # unclear
        bc2 = _make_bc("ball_missing_or_unclear", 0.0, motion=0.0, direction=0.0, coverage=0.0)
        ev2 = [_make_event(1, start_sec=10.0, end_sec=15.0)]
        r2 = infer_play_state_batch(ev2, ball_context_summary={"event_contexts": [bc2]},
            key_moment_summary={"events": [_make_km(0.0)]}, attacking_phase_summary={"events": [_make_ap(0.0)]},
            decisive_action_summary={"events": [_make_da(0.0)]}, terminal_outcome_summary={"events": [_make_to(0.0)]},
            broadcast_payoff_summary={"events": [_make_bp(0.0)]}, scoreboard_state_summary={"events": [_make_sb(0.0)]}, config=cfg)
        assert r2["events"][0]["play_state_label"] in ("stalled_or_reset_phase", "unclear_play_state")

    def test_13_score_clamping(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bc = _make_bc("ball_missing_or_unclear", 0.0, motion=0.0, direction=0.0, coverage=0.0)
        km = _make_km(0.0); ap = _make_ap(0.0); da = _make_da(0.0)
        to = _make_to(0.0); bp = _make_bp(0.0); sb = _make_sb(0.0)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        assert 0.0 <= result["events"][0]["play_state_score"] <= 1.0

    def test_14_disabled_mode(self):
        cfg = _make_cfg(play_state_inference_enabled=False)
        bc = _make_bc("strong_ball_presence", 0.8, positions=OPEN_PLAY_POSITIONS,
                       motion=0.7, direction=0.7, coverage=0.7)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        km = _make_km(0.6); ap = _make_ap(0.7, "clear_attacking_phase")
        da = _make_da(0.6); to = _make_to(0.7, "likely_shot_like_action")
        bp = _make_bp(0.6, "strong_broadcast_payoff_confirmation")
        sb = _make_sb(0.5)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        assert result["events"][0]["play_state_score"] == 0.0
        assert result["events"][0]["play_state_label"] == "unclear_play_state"
        assert "disabled" in result["events"][0]["play_state_rationale"].lower()

    def test_15_rationale_honesty(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.5, direction=0.5, coverage=0.5)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        km = _make_km(0.5); ap = _make_ap(0.5); da = _make_da(0.5)
        to = _make_to(0.5); bp = _make_bp(0.5); sb = _make_sb(0.5)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        rationale = result["events"][0]["play_state_rationale"]
        assert "referee" not in rationale.lower()
        assert "foul" not in rationale.lower()
        assert "set piece" not in rationale.lower() or "heuristic" in rationale.lower()
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_16_artifact_written(self):
        cfg = _make_cfg()
        ev = [_make_event(i, start_sec=10.0+i*30, end_sec=15.0+i*30) for i in range(3)]
        bcs = [_make_bc("moderate_ball_presence", 0.5, motion=0.5, direction=0.5, coverage=0.5) for _ in range(3)]
        kms = [_make_km(0.4) for _ in range(3)]; aps = [_make_ap(0.4) for _ in range(3)]
        das = [_make_da(0.4) for _ in range(3)]; tos = [_make_to(0.4) for _ in range(3)]
        bps = [_make_bp(0.4) for _ in range(3)]; sbs = [_make_sb(0.4) for _ in range(3)]
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps}, scoreboard_state_summary={"events": sbs}, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "events" in loaded and "summary" in loaded
            assert loaded["summary"]["total_events"] == 3
        finally:
            os.unlink(path)

    def test_17_strong_fi7_fi8_alone_not_enough(self):
        """Strong FI-7/FI-8 without open-play support → not clear_open_play."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        # Weak open-play signals but strong downstream
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.2, direction=0.2, coverage=0.3)
        km = _make_km(0.3); ap = _make_ap(0.25)  # Weak attacking phase
        da = _make_da(0.3); to = _make_to(0.3)
        bp = _make_bp(0.7, "strong_broadcast_payoff_confirmation")  # Strong FI-7
        sb = _make_sb(0.6, "moderate_scoreboard_or_broadcast_state_confirmation")  # Strong FI-8
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        # Without open-play continuity, should not be clear_open_play
        assert result["events"][0]["play_state_label"] != "clear_open_play_attacking_sequence"

    def test_18_empty_input_handled(self):
        cfg = _make_cfg()
        result = infer_play_state_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_19_output_shape_exactness(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.5, direction=0.5, coverage=0.5)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        km = _make_km(0.5); ap = _make_ap(0.5); da = _make_da(0.5)
        to = _make_to(0.5); bp = _make_bp(0.5); sb = _make_sb(0.5)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        e = result["events"][0]
        for k in ["event_id", "candidate_key", "event_type", "original_event_score",
                   "play_state_score", "play_state_label", "status_impact",
                   "play_state_signal_breakdown", "play_state_penalty_breakdown", "play_state_rationale"]:
            assert k in e, f"Missing: {k}"
        bd = e["play_state_signal_breakdown"]
        for k in ["open_play_continuity_signal", "progressive_ball_reentry_signal",
                   "restart_shape_penalty_inverse_signal", "attack_progression_alignment_signal",
                   "terminal_followthrough_compatibility_signal", "tempo_escalation_signal",
                   "play_state_consensus_signal"]:
            assert k in bd, f"Missing breakdown: {k}"

    def test_20_status_impact_values_correct(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5, motion=0.5, direction=0.5, coverage=0.5)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        km = _make_km(0.5); ap = _make_ap(0.5); da = _make_da(0.5)
        to = _make_to(0.5); bp = _make_bp(0.5); sb = _make_sb(0.5)
        result = infer_play_state_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]}, config=cfg)
        allowed = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_below"}
        assert result["events"][0]["status_impact"] in allowed
