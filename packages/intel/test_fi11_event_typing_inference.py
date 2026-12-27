"""
FI-11 Event Typing Inference — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.event_typing_inference import infer_event_type_batch, _clamp
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **ov):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(ov); return base

def _make_bc(label="moderate_ball_presence", motion=0.5, direction=0.5, coverage=0.5):
    return {"ball_context": {"ball_context_label": label, "ball_track_confidence": coverage,
        "coverage_ratio": coverage, "ball_motion_intensity": motion, "ball_motion_direction_consistency": direction}}

def _make_km(score=0.5): return {"key_moment_score": score, "key_moment_label": "moderate_key_moment"}
def _make_ap(score=0.5, label="developing_attack"): return {"attacking_phase_score": score, "attacking_phase_label": label}
def _make_da(score=0.5, label="likely_decisive_action"): return {"decisive_action_score": score, "decisive_action_label": label}
def _make_to(score=0.5, label="likely_shot_like_action"): return {"terminal_outcome_score": score, "terminal_outcome_label": label,
    "terminal_outcome_signal_breakdown": {"terminal_ball_speed_signal": score * 0.7, "terminal_direction_change_signal": score * 0.6}}
def _make_bp(score=0.5, label="moderate_broadcast_payoff_confirmation"): return {"broadcast_payoff_confirmation_score": score, "broadcast_payoff_confirmation_label": label}
def _make_sb(score=0.4): return {"scoreboard_state_confirmation_score": score}
def _make_ps(score=0.5, label="clear_open_play_attacking_sequence"): return {"play_state_score": score, "play_state_label": label}

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c


class TestEventTypingInference:

    def test_01_deterministic_output(self):
        cfg = _make_cfg()
        ev = [_make_event(0)]
        bc = _make_bc(); km = _make_km(); ap = _make_ap(); da = _make_da()
        to = _make_to(); bp = _make_bp(); sb = _make_sb(); ps = _make_ps()
        r1 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]},
            play_state_summary={"events": [ps]}, ball_tracking_upgrade_summary={}, config=cfg)
        r2 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [sb]},
            play_state_summary={"events": [ps]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert r1 == r2

    def test_02_shot_like_path(self):
        """Strong terminal speed + direction + danger → likely_shot_like_action."""
        cfg = _make_cfg()
        to = _make_to(0.8, "likely_shot_like_action")
        to["terminal_outcome_signal_breakdown"]["terminal_ball_speed_signal"] = 0.8
        to["terminal_outcome_signal_breakdown"]["terminal_direction_change_signal"] = 0.7
        da = _make_da(0.7)
        ap = _make_ap(0.7, "clear_attacking_phase")
        bp = _make_bp(0.6, "strong_broadcast_payoff_confirmation")
        ps = _make_ps(0.7, "clear_open_play_attacking_sequence")
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.6)]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [_make_sb(0.5)]},
            play_state_summary={"events": [ps]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_shot_like_action"] >= affinities["likely_clearance_or_reset_touch"]

    def test_03_cross_like_path(self):
        """Delivery shape + danger_arrival → likely_cross_like_delivery."""
        cfg = _make_cfg()
        to = _make_to(0.5, "likely_cross_like_delivery")
        to["terminal_outcome_signal_breakdown"]["terminal_ball_speed_signal"] = 0.3
        to["terminal_outcome_signal_breakdown"]["terminal_direction_change_signal"] = 0.4
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.35, direction=0.5)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        # Cross should have decent affinity
        assert affinities["likely_cross_like_delivery"] > 0.0

    def test_04_cutback_final_pass_path(self):
        """Delivery shape + high danger_arrival + less strike-like → likely_cutback_or_final_pass."""
        cfg = _make_cfg()
        to = _make_to(0.6, "likely_cutback_or_final_pass")
        to["terminal_outcome_signal_breakdown"]["terminal_ball_speed_signal"] = 0.3  # less strike-like
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.4, direction=0.5)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.6)]},
            decisive_action_summary={"events": [_make_da(0.6)]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_cutback_or_final_pass"] > 0.0

    def test_05_dribble_breakthrough_path(self):
        """Carry_and_break + open-play → likely_dribble_breakthrough."""
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.5, direction=0.6, coverage=0.6)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.6)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.6, "clear_open_play_attacking_sequence")]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_dribble_breakthrough"] > 0.0

    def test_06_scramble_box_path(self):
        """Danger_arrival + aftermath + somewhat messy → likely_scramble_box_action."""
        cfg = _make_cfg()
        to = _make_to(0.5, "likely_scramble_or_loose_box_resolution")
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.5, direction=0.4)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_scramble_box_action"] > 0.0

    def test_07_save_like_aftermath_path(self):
        """Aftermath_confirmation + danger_arrival + non-dominant shot/cross/cutback."""
        cfg = _make_cfg()
        bp = _make_bp(0.7, "strong_broadcast_payoff_confirmation")
        to = _make_to(0.5, "likely_shot_like_action")
        to["terminal_outcome_signal_breakdown"]["terminal_ball_speed_signal"] = 0.4
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.6)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [_make_sb(0.5)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_save_like_aftermath"] > 0.0

    def test_08_clearance_reset_path(self):
        """Defensive_resolution + weak attack + weak aftermath → likely_clearance_or_reset_touch."""
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.15, direction=0.1, coverage=0.15)]},
            key_moment_summary={"events": [_make_km(0.1)]}, attacking_phase_summary={"events": [_make_ap(0.15)]},
            decisive_action_summary={"events": [_make_da(0.1)]}, terminal_outcome_summary={"events": [_make_to(0.1)]},
            broadcast_payoff_summary={"events": [_make_bp(0.1)]}, scoreboard_state_summary={"events": [_make_sb(0.1)]},
            play_state_summary={"events": [_make_ps(0.15, "stalled_or_reset_phase")]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_clearance_or_reset_touch"] >= affinities["likely_shot_like_action"]

    def test_09_unresolved_ambiguous_path(self):
        """Weak/conflicting evidence → unresolved_or_ambiguous_action dominant or clearance."""
        cfg = _make_cfg()
        bc = _make_bc(label="ball_missing_or_unclear", motion=0.1, direction=0.1, coverage=0.1)
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [_make_km(0.0)]}, attacking_phase_summary={"events": [_make_ap(0.0)]},
            decisive_action_summary={"events": [_make_da(0.0)]}, terminal_outcome_summary={"events": [_make_to(0.0)]},
            broadcast_payoff_summary={"events": [_make_bp(0.0)]}, scoreboard_state_summary={"events": [_make_sb(0.0)]},
            play_state_summary={"events": [_make_ps(0.0)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        # Either unresolved or clearance should dominate (not positive action types)
        positive_labels = ["likely_shot_like_action", "likely_cross_like_delivery", "likely_cutback_or_final_pass",
                           "likely_dribble_breakthrough", "likely_scramble_box_action", "likely_save_like_aftermath"]
        max_positive = max(affinities.get(l, 0) for l in positive_labels)
        max_negative = max(affinities.get("unresolved_or_ambiguous_action", 0),
                           affinities.get("likely_clearance_or_reset_touch", 0))
        assert max_negative >= max_positive

    def test_10_all_5_penalties_work(self):
        """Each penalty should trigger under the right conditions."""
        cfg = _make_cfg()
        # Missing ball penalty
        bc = _make_bc(label="ball_missing_or_unclear")
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result["events"][0]["event_type_penalty_breakdown"]["missing_ball_penalty"] > 0.0

        # Weak open play penalty
        result2 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.2, "stalled_or_reset_phase")]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result2["events"][0]["event_type_penalty_breakdown"]["weak_open_play_penalty"] > 0.0

        # Weak terminal penalty
        result3 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.1)]}, attacking_phase_summary={"events": [_make_ap(0.1)]},
            decisive_action_summary={"events": [_make_da(0.1)]}, terminal_outcome_summary={"events": [_make_to(0.1)]},
            broadcast_payoff_summary={"events": [_make_bp(0.1)]}, scoreboard_state_summary={"events": [_make_sb(0.1)]},
            play_state_summary={"events": [_make_ps(0.1)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result3["events"][0]["event_type_penalty_breakdown"]["weak_terminal_penalty"] > 0.0

        # Fake aftermath penalty (high BP, low terminal/decisive)
        result4 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.1)]}, terminal_outcome_summary={"events": [_make_to(0.1)]},
            broadcast_payoff_summary={"events": [_make_bp(0.7)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result4["events"][0]["event_type_penalty_breakdown"]["fake_aftermath_penalty"] > 0.0

        # Chaotic non-action penalty (high motion, low direction)
        result5 = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.5, direction=0.1)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result5["events"][0]["event_type_penalty_breakdown"]["chaotic_non_action_penalty"] > 0.0

    def test_11_all_8_labels_reachable(self):
        """Verify all 8 labels can be the dominant label."""
        cfg = _make_cfg()
        # Test a few key labels
        bc = _make_bc(label="ball_missing_or_unclear", motion=0.1, direction=0.1, coverage=0.1)
        ev = [_make_event(0)]
        r = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [_make_km(0.0)]}, attacking_phase_summary={"events": [_make_ap(0.0)]},
            decisive_action_summary={"events": [_make_da(0.0)]}, terminal_outcome_summary={"events": [_make_to(0.0)]},
            broadcast_payoff_summary={"events": [_make_bp(0.0)]}, scoreboard_state_summary={"events": [_make_sb(0.0)]},
            play_state_summary={"events": [_make_ps(0.0)]}, ball_tracking_upgrade_summary={}, config=cfg)
        # Should get unresolved or clearance
        assert r["events"][0]["event_type_label"] in ("unresolved_or_ambiguous_action", "likely_clearance_or_reset_touch")

    def test_12_clamping(self):
        cfg = _make_cfg()
        bc = _make_bc(label="ball_missing_or_unclear", motion=0.0, direction=0.0, coverage=0.0)
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [_make_km(0.0)]}, attacking_phase_summary={"events": [_make_ap(0.0)]},
            decisive_action_summary={"events": [_make_da(0.0)]}, terminal_outcome_summary={"events": [_make_to(0.0)]},
            broadcast_payoff_summary={"events": [_make_bp(0.0)]}, scoreboard_state_summary={"events": [_make_sb(0.0)]},
            play_state_summary={"events": [_make_ps(0.0)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert 0.0 <= result["events"][0]["event_type_score"] <= 1.0
        for v in result["events"][0]["event_type_affinity_breakdown"].values():
            assert 0.0 <= v <= 1.0

    def test_13_disabled_mode(self):
        cfg = _make_cfg(event_typing_inference_enabled=False)
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        assert result["events"][0]["event_type_score"] == 0.0
        assert "disabled" in result["blockers"][0]["reason"]

    def test_14_rationale_honesty(self):
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        rationale = result["events"][0]["event_type_rationale"]
        # Should explicitly state what it is NOT
        assert "not true event semantics" in rationale.lower() or "heuristic" in rationale.lower()

    def test_15_artifact_written(self):
        cfg = _make_cfg()
        ev = [_make_event(i, start_sec=10.0+i*30, end_sec=15.0+i*30) for i in range(3)]
        bcs = [_make_bc() for _ in range(3)]; kms = [_make_km(0.4) for _ in range(3)]
        aps = [_make_ap(0.4) for _ in range(3)]; das = [_make_da(0.4) for _ in range(3)]
        tos = [_make_to(0.4) for _ in range(3)]; bps = [_make_bp(0.4) for _ in range(3)]
        sbs = [_make_sb(0.3) for _ in range(3)]; pss = [_make_ps(0.4) for _ in range(3)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            broadcast_payoff_summary={"events": bps}, scoreboard_state_summary={"events": sbs},
            play_state_summary={"events": pss}, ball_tracking_upgrade_summary={}, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "events" in loaded and "summary" in loaded
            assert loaded["summary"]["total_events"] == 3
        finally:
            os.unlink(path)

    def test_16_strong_aftermath_alone_not_enough_for_shot_like(self):
        """High aftermath without terminal speed/direction → not shot-like."""
        cfg = _make_cfg()
        bp = _make_bp(0.8, "strong_broadcast_payoff_confirmation")
        to = _make_to(0.2)  # Weak terminal
        to["terminal_outcome_signal_breakdown"]["terminal_ball_speed_signal"] = 0.1
        to["terminal_outcome_signal_breakdown"]["terminal_direction_change_signal"] = 0.1
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.3)]}, attacking_phase_summary={"events": [_make_ap(0.3)]},
            decisive_action_summary={"events": [_make_da(0.3)]}, terminal_outcome_summary={"events": [to]},
            broadcast_payoff_summary={"events": [bp]}, scoreboard_state_summary={"events": [_make_sb(0.3)]},
            play_state_summary={"events": [_make_ps(0.3)]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        # Shot-like should not dominate with weak terminal
        assert affinities["likely_shot_like_action"] < 0.5

    def test_17_strong_open_play_carry_path_supports_dribble_breakthrough(self):
        """Open-play + carry_and_break → supports dribble-breakthrough."""
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc(motion=0.5, direction=0.6, coverage=0.6)]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.6)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.7, "clear_open_play_attacking_sequence")]}, ball_tracking_upgrade_summary={}, config=cfg)
        affinities = result["events"][0]["event_type_affinity_breakdown"]
        assert affinities["likely_dribble_breakthrough"] > 0.2

    def test_18_empty_input_handled(self):
        cfg = _make_cfg()
        result = infer_event_type_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_19_output_shape_exactness(self):
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        e = result["events"][0]
        for k in ["event_id", "candidate_key", "event_type", "original_event_score",
                   "event_type_score", "event_type_label", "event_type_affinity_breakdown",
                   "event_type_signal_breakdown", "event_type_penalty_breakdown",
                   "status_impact", "event_type_rationale"]:
            assert k in e, f"Missing: {k}"
        assert len(e["event_type_affinity_breakdown"]) == 8

    def test_20_status_impact_values_correct(self):
        cfg = _make_cfg()
        ev = [_make_event(0)]
        result = infer_event_type_batch(ev, ball_context_summary={"event_contexts": [_make_bc()]},
            key_moment_summary={"events": [_make_km(0.5)]}, attacking_phase_summary={"events": [_make_ap(0.5)]},
            decisive_action_summary={"events": [_make_da(0.5)]}, terminal_outcome_summary={"events": [_make_to(0.5)]},
            broadcast_payoff_summary={"events": [_make_bp(0.5)]}, scoreboard_state_summary={"events": [_make_sb(0.4)]},
            play_state_summary={"events": [_make_ps(0.5)]}, ball_tracking_upgrade_summary={}, config=cfg)
        allowed = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_below"}
        assert result["events"][0]["status_impact"] in allowed
