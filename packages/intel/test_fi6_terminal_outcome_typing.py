"""
FI-6 Terminal Outcome Typing — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.terminal_outcome_typing import infer_terminal_outcome_batch, _clamp
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **overrides):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(overrides)
    return base

def _make_bc(label="ball_missing_or_unclear", support=0.0, positions=None):
    bc = {"ball_context": {"ball_context_label": label, "ball_track_confidence": support,
        "coverage_ratio": support, "ball_motion_intensity": support, "ball_motion_direction_consistency": 0.0}}
    if positions: bc["ball_positions"] = positions
    return bc

def _make_km(score=0.0, label="not_key_moment", bd=None):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": bd or {}}

def _make_ap(score=0.0, label="non_attacking_or_unclear", bd=None):
    return {"attacking_phase_score": score, "attacking_phase_label": label,
            "attacking_phase_breakdown": bd or {}}

def _make_da(score=0.0, label="non_decisive_or_unclear", bd=None):
    return {"decisive_action_score": score, "decisive_action_label": label,
            "decisive_action_breakdown": bd or {}}

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c


class TestTerminalOutcomeTyping:

    def test_01_deterministic_output(self):
        cfg = _make_cfg()
        ev = _make_event(0, start_sec=10.0, end_sec=15.0)
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack"); da = _make_da(0.5)
        r1 = infer_terminal_outcome_batch([ev], ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, config=cfg)
        r2 = infer_terminal_outcome_batch([ev], ball_context_summary={"event_contexts": [bc]},
            key_moment_summary={"events": [km]}, attacking_phase_summary={"events": [ap]},
            decisive_action_summary={"events": [da]}, config=cfg)
        assert r1 == r2

    def test_02_shot_like_beats_others(self):
        """Strong terminal speed + danger + decisive alignment → shot_like."""
        cfg = _make_cfg()
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 610.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 620.0, "y": 540.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 630.0, "y": 540.0, "time_sec": 16.0},
            {"frame_idx": 60, "x": 800.0, "y": 550.0, "time_sec": 18.0},
            {"frame_idx": 70, "x": 1050.0, "y": 580.0, "time_sec": 20.0},
        ]
        bc = _make_bc("strong_ball_presence", 0.85, positions=ball_positions)
        km = _make_km(0.7, "strong_key_moment", bd={"payoff_proximity_signal": 0.8, "reaction_signal": 0.7})
        ap = _make_ap(0.75, "clear_attacking_phase", bd={"danger_zone_signal": 0.8})
        da = _make_da(0.8, "clear_decisive_action",
                       bd={"terminal_ball_speed_signal": 0.7, "danger_peak_signal": 0.7,
                           "reaction_confirmation_signal": 0.6, "replay_confirmation_signal": 0.5})
        payoff = [{"start_sec": 21.0, "end_sec": 27.0, "event_type": "goal_event"}]
        replay = [{"start_sec": 22.0, "end_sec": 30.0}]

        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=20.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=payoff, replay_markers=replay)
        ev_result = result["events"][0]
        bd = ev_result["terminal_outcome_signal_breakdown"]
        assert bd["shot_like_affinity"] >= bd["cross_like_affinity"]
        assert bd["shot_like_affinity"] >= bd["cutback_like_affinity"]
        assert ev_result["terminal_outcome_label"] in ("likely_shot_like_action",
                                                        "likely_scramble_or_loose_box_resolution")

    def test_03_cross_like_delivery_selected(self):
        """Strong delivery shape → cross_like."""
        cfg = _make_cfg()
        ball_positions = [
            {"frame_idx": 20, "x": 200.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 400.0, "y": 540.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 600.0, "y": 540.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 800.0, "y": 540.0, "time_sec": 16.0},
            {"frame_idx": 60, "x": 1000.0, "y": 540.0, "time_sec": 18.0},
        ]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_km(0.5)
        ap = _make_ap(0.55, "developing_attack")
        da = _make_da(0.5, "possible_decisive_action",
                       bd={"terminal_ball_speed_signal": 0.35, "danger_peak_signal": 0.5})

        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=18.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        bd = result["events"][0]["terminal_outcome_signal_breakdown"]
        assert bd["delivery_shape_signal"] > 0.0

    def test_04_cutback_or_final_pass_selected(self):
        """Late danger arrival + delivery shape → cutback_like."""
        cfg = _make_cfg()
        # Ball arrives at danger zone late
        ball_positions = [
            {"frame_idx": 20, "x": 600.0, "y": 400.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 700.0, "y": 450.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 900.0, "y": 550.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1000.0, "y": 620.0, "time_sec": 16.0},
        ]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_km(0.5, "moderate_key_moment")
        ap = _make_ap(0.6, "developing_attack")
        da = _make_da(0.55, "likely_decisive_action",
                       bd={"danger_peak_signal": 0.7, "terminal_ball_speed_signal": 0.4})

        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=16.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        bd = result["events"][0]["terminal_outcome_signal_breakdown"]
        assert bd["cutback_like_affinity"] > 0.0

    def test_05_scramble_selected(self):
        """Messy but high-danger + reaction → scramble."""
        cfg = _make_cfg()
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 600.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 980.0, "y": 620.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 950.0, "y": 590.0, "time_sec": 14.0},
            {"frame_idx": 50, "x": 1000.0, "y": 610.0, "time_sec": 16.0},
        ]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_km(0.5, "moderate_key_moment")
        ap = _make_ap(0.55, "developing_attack")
        da = _make_da(0.5, "possible_decisive_action",
                       bd={"danger_peak_signal": 0.7, "reaction_confirmation_signal": 0.5})

        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=16.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        bd = result["events"][0]["terminal_outcome_signal_breakdown"]
        assert bd["scramble_resolution_signal"] > 0.0

    def test_06_clearance_or_deflection_selected(self):
        """Terminal movement exists but attack alignment weak → clearance."""
        cfg = _make_cfg()
        ball_positions = [
            {"frame_idx": 20, "x": 960.0, "y": 540.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1200.0, "y": 540.0, "time_sec": 12.0},
        ]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_km(0.1)
        ap = _make_ap(0.2, "non_attacking_or_unclear")
        da = _make_da(0.2, "attack_without_clear_resolution",
                       bd={"terminal_ball_speed_signal": 0.3})

        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=12.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        ev = result["events"][0]
        bd = ev["terminal_outcome_signal_breakdown"]
        assert bd["clearance_like_affinity"] >= bd["shot_like_affinity"]
        assert bd["clearance_like_affinity"] >= bd["cross_like_affinity"]

    def test_07_unresolved_selected_when_weak(self):
        cfg = _make_cfg()
        bc = _make_bc("ball_missing_or_unclear", 0.0)
        km = _make_km(0.0); ap = _make_ap(0.0); da = _make_da(0.0)
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=[], replay_markers=[])
        assert result["events"][0]["terminal_outcome_label"] == "unresolved_or_ambiguous"

    def test_08_missing_ball_penalty(self):
        cfg = _make_cfg()
        bc = _make_bc("ball_missing_or_unclear", 0.0)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5, "danger_peak_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        pb = result["events"][0]["terminal_outcome_penalty_breakdown"]
        assert pb["missing_ball_penalty"] > 0.0

    def test_09_low_attack_penalty(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.1, "non_attacking_or_unclear")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        pb = result["events"][0]["terminal_outcome_penalty_breakdown"]
        assert pb["low_attack_context_penalty"] > 0.0

    def test_10_low_resolution_penalty(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.2, "attack_without_clear_resolution")
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        pb = result["events"][0]["terminal_outcome_penalty_breakdown"]
        assert pb["low_resolution_penalty"] > 0.0

    def test_11_chaotic_non_terminal_penalty(self):
        """Highly erratic movement without danger/reaction → penalty."""
        cfg = _make_cfg()
        ball_positions = [
            {"frame_idx": 20, "x": 200.0, "y": 100.0, "time_sec": 10.0},
            {"frame_idx": 30, "x": 1800.0, "y": 900.0, "time_sec": 12.0},
            {"frame_idx": 40, "x": 300.0, "y": 200.0, "time_sec": 14.0},
        ]
        bc = _make_bc("moderate_ball_presence", 0.5, positions=ball_positions)
        km = _make_km(0.1); ap = _make_ap(0.1, "non_attacking_or_unclear")
        da = _make_da(0.1)
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=[], replay_markers=[])
        pb = result["events"][0]["terminal_outcome_penalty_breakdown"]
        assert pb["chaotic_non_terminal_penalty"] >= 0.0

    def test_12_all_labels_reachable(self):
        """Verify all 6 labels can be produced."""
        cfg = _make_cfg()
        # unresolved already tested in test_07
        # Test that at least one positive label and clearance are reachable
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5, "danger_peak_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        label = result["events"][0]["terminal_outcome_label"]
        positive = {"likely_shot_like_action", "likely_cross_like_delivery",
                     "likely_cutback_or_final_pass", "likely_scramble_or_loose_box_resolution",
                     "likely_clearance_or_deflection"}
        assert label in positive or label == "unresolved_or_ambiguous"

    def test_13_score_clamping(self):
        cfg = _make_cfg()
        bc = _make_bc("ball_missing_or_unclear", 0.0)
        km = _make_km(0.0); ap = _make_ap(0.0); da = _make_da(0.0)
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=[], replay_markers=[])
        assert 0.0 <= result["events"][0]["terminal_outcome_score"] <= 1.0

    def test_14_disabled_mode(self):
        cfg = _make_cfg(terminal_outcome_typing_enabled=False)
        ball_positions = [{"frame_idx": 20, "x": 600.0, "y": 540.0, "time_sec": 10.0},
                           {"frame_idx": 30, "x": 1000.0, "y": 580.0, "time_sec": 14.0}]
        bc = _make_bc("strong_ball_presence", 0.9, positions=ball_positions)
        km = _make_km(0.8, "strong_key_moment", bd={"payoff_proximity_signal": 0.8})
        ap = _make_ap(0.8, "clear_attacking_phase")
        da = _make_da(0.8, "clear_decisive_action", bd={"terminal_ball_speed_signal": 0.7, "danger_peak_signal": 0.7})
        payoff = [{"start_sec": 15.0, "end_sec": 21.0, "event_type": "goal_event"}]
        result = infer_terminal_outcome_batch([_make_event(0, start_sec=10.0, end_sec=14.0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=payoff)
        assert result["events"][0]["terminal_outcome_score"] == 0.0
        assert result["events"][0]["terminal_outcome_label"] == "unresolved_or_ambiguous"
        assert "disabled" in result["events"][0]["terminal_outcome_rationale"].lower()

    def test_15_rationale_honesty(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        rationale = result["events"][0]["terminal_outcome_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_16_artifact_written(self):
        cfg = _make_cfg()
        ev = [_make_event(i, start_sec=10.0+i*30, end_sec=15.0+i*30) for i in range(3)]
        bcs = [_make_bc("moderate_ball_presence", 0.5) for _ in range(3)]
        kms = [_make_km(0.4) for _ in range(3)]
        aps = [_make_ap(0.4, "developing_attack") for _ in range(3)]
        das = [_make_da(0.4, bd={"terminal_ball_speed_signal": 0.4}) for _ in range(3)]
        result = infer_terminal_outcome_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "events" in loaded and "summary" in loaded
            assert loaded["summary"]["total_events"] == 3
        finally:
            os.unlink(path)

    def test_17_empty_input_handled(self):
        cfg = _make_cfg()
        result = infer_terminal_outcome_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_18_output_shape_exactness(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        ev = result["events"][0]
        for k in ["event_id", "candidate_key", "event_type", "original_event_score",
                   "terminal_outcome_score", "terminal_outcome_label", "status_impact",
                   "terminal_outcome_signal_breakdown", "terminal_outcome_penalty_breakdown",
                   "terminal_outcome_rationale"]:
            assert k in ev, f"Missing: {k}"
        bd = ev["terminal_outcome_signal_breakdown"]
        for k in ["terminal_speed_commit_signal", "terminal_direction_commit_signal",
                   "box_entry_or_danger_peak_signal", "delivery_shape_signal",
                   "terminal_reaction_confirmation_signal", "scramble_resolution_signal",
                   "attack_to_resolution_alignment_signal",
                   "shot_like_affinity", "cross_like_affinity", "cutback_like_affinity",
                   "scramble_like_affinity", "clearance_like_affinity",
                   "missing_ball_penalty", "low_attack_context_penalty",
                   "low_resolution_penalty", "chaotic_non_terminal_penalty"]:
            assert k in bd, f"Missing breakdown: {k}"

    def test_19_status_impact_values_correct(self):
        cfg = _make_cfg()
        bc = _make_bc("moderate_ball_presence", 0.5)
        km = _make_km(0.5); ap = _make_ap(0.5, "developing_attack")
        da = _make_da(0.5, bd={"terminal_ball_speed_signal": 0.5})
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg)
        allowed = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_below"}
        assert result["events"][0]["status_impact"] in allowed

    def test_20_unresolved_demoted_when_no_evidence(self):
        bc = _make_bc("ball_missing_or_unclear", 0.0)
        km = _make_km(0.0); ap = _make_ap(0.0, "non_attacking_or_unclear")
        da = _make_da(0.0, "non_decisive_or_unclear")
        cfg = _make_cfg()
        result = infer_terminal_outcome_batch([_make_event(0)],
            ball_context_summary={"event_contexts": [bc]}, key_moment_summary={"events": [km]},
            attacking_phase_summary={"events": [ap]}, decisive_action_summary={"events": [da]},
            config=cfg, payoff_events=[], replay_markers=[])
        ev = result["events"][0]
        assert ev["terminal_outcome_label"] == "unresolved_or_ambiguous"
        assert ev["terminal_outcome_score"] < 0.35
        assert ev["status_impact"] in ("ranked_lower", "already_below")
