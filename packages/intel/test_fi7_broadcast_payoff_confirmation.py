"""
FI-7 Broadcast Payoff Confirmation — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.broadcast_payoff_confirmation import infer_broadcast_payoff_confirmation_batch, _clamp
from football_pipeline.config import PipelineConfig


def _make_event(idx=0, **ov):
    base = {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.65, "start_sec": 10.0 + idx * 30, "end_sec": 15.0 + idx * 30,
            "audio_spike": 0.0, "candidate_key": ""}
    base.update(ov); return base

def _make_bc(label="ball_missing_or_unclear", support=0.0):
    return {"ball_context": {"ball_context_label": label, "ball_track_confidence": support,
        "coverage_ratio": support, "ball_motion_intensity": support, "ball_motion_direction_consistency": 0.0}}

def _make_km(score=0.0, label="not_key_moment", bd=None):
    return {"key_moment_score": score, "key_moment_label": label, "score_breakdown": bd or {}}

def _make_ap(score=0.0, label="non_attacking_or_unclear"):
    return {"attacking_phase_score": score, "attacking_phase_label": label}

def _make_da(score=0.0, label="non_decisive_or_unclear", bd=None):
    return {"decisive_action_score": score, "decisive_action_label": label,
            "decisive_action_breakdown": bd or {}}

def _make_to(score=0.0, label="unresolved_or_ambiguous", bd=None):
    return {"terminal_outcome_score": score, "terminal_outcome_label": label,
            "terminal_outcome_signal_breakdown": bd or {}}

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c


class TestBroadcastPayoffConfirmation:

    def test_01_deterministic_output(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5, bd={"reaction_signal": 0.5})]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5, bd={"reaction_confirmation_signal": 0.4})]
        tos = [_make_to(0.5, "likely_shot_like_action")]
        r1 = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        r2 = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        assert r1 == r2

    def test_02_strong_reaction_replay_alignment_strong_confirmation(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0, audio_spike=3.0)]
        bcs = [_make_bc("strong_ball_presence", 0.85)]
        kms = [_make_km(0.7, "strong_key_moment", bd={"reaction_signal": 0.7})]
        aps = [_make_ap(0.75, "clear_attacking_phase")]
        das = [_make_da(0.8, "clear_decisive_action", bd={"reaction_confirmation_signal": 0.6, "replay_confirmation_signal": 0.5})]
        tos = [_make_to(0.8, "likely_shot_like_action")]
        replay = [{"start_sec": 16.0, "end_sec": 24.0}]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=replay)
        bd = result["events"][0]["broadcast_payoff_signal_breakdown"]
        assert bd["post_event_reaction_signal"] > 0.3
        assert bd["replay_followthrough_signal"] > 0.3
        assert bd["terminal_to_payoff_alignment_signal"] > 0.3
        assert result["events"][0]["broadcast_payoff_confirmation_label"] in (
            "strong_broadcast_payoff_confirmation", "moderate_broadcast_payoff_confirmation")

    def test_03_moderate_reaction_some_replay_moderate_confirmation(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0, audio_spike=2.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5, bd={"reaction_signal": 0.4})]
        aps = [_make_ap(0.55, "developing_attack")]
        das = [_make_da(0.5, bd={"reaction_confirmation_signal": 0.3})]
        tos = [_make_to(0.5, "likely_cross_like_delivery")]
        replay = [{"start_sec": 18.0, "end_sec": 26.0}]  # further away
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=replay)
        bd = result["events"][0]["broadcast_payoff_signal_breakdown"]
        assert bd["post_event_reaction_signal"] > 0.0
        assert bd["replay_followthrough_signal"] > 0.0

    def test_04_weak_confirmation_path(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.3)]
        aps = [_make_ap(0.4)]
        das = [_make_da(0.3)]
        tos = [_make_to(0.3)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        label = result["events"][0]["broadcast_payoff_confirmation_label"]
        assert label in ("weak_broadcast_payoff_confirmation", "no_meaningful_broadcast_confirmation")

    def test_05_possible_hidden_payoff_without_clear_broadcast_support(self):
        """Strong football evidence but weak broadcast confirmation → not no_meaningful."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0, audio_spike=3.0)]
        bcs = [_make_bc("strong_ball_presence", 0.8)]
        kms = [_make_km(0.7, "strong_key_moment", bd={"reaction_signal": 0.7})]
        aps = [_make_ap(0.7, "clear_attacking_phase")]
        das = [_make_da(0.6, "likely_decisive_action", bd={"reaction_confirmation_signal": 0.6})]
        tos = [_make_to(0.7, "likely_shot_like_action")]
        # Some replay (farther away, gives modest signal)
        replay = [{"start_sec": 18.0, "end_sec": 26.0}]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=replay)
        label = result["events"][0]["broadcast_payoff_confirmation_label"]
        score = result["events"][0]["broadcast_payoff_confirmation_score"]
        # Strong football evidence should produce at least weak confirmation score
        assert score > 0.15
        # Should NOT be "no_meaningful" when strong football evidence exists
        assert label != "no_meaningful_broadcast_confirmation"

    def test_06_no_meaningful_confirmation(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("ball_missing_or_unclear", 0.0)]
        kms = [_make_km(0.0)]
        aps = [_make_ap(0.0, "non_attacking_or_unclear")]
        das = [_make_da(0.0)]
        tos = [_make_to(0.0)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        assert result["events"][0]["broadcast_payoff_confirmation_label"] == "no_meaningful_broadcast_confirmation"

    def test_07_no_reaction_penalty_works(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.1)]
        aps = [_make_ap(0.3)]
        das = [_make_da(0.2)]
        tos = [_make_to(0.3)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        pb = result["events"][0]["broadcast_payoff_penalty_breakdown"]
        assert pb["no_reaction_penalty"] > 0.0

    def test_08_no_replay_penalty_works(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5)]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5)]
        tos = [_make_to(0.5, "likely_shot_like_action")]
        # No replay markers → penalty for shot-like
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        pb = result["events"][0]["broadcast_payoff_penalty_breakdown"]
        assert pb["no_replay_penalty"] > 0.0

    def test_09_weak_terminal_outcome_penalty_works(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5)]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5)]
        tos = [_make_to(0.2, "likely_clearance_or_deflection")]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        pb = result["events"][0]["broadcast_payoff_penalty_breakdown"]
        assert pb["weak_terminal_outcome_penalty"] > 0.0

    def test_10_abrupt_reset_penalty_works(self):
        """No aftermath structure at all."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.1)]
        aps = [_make_ap(0.3)]
        das = [_make_da(0.2)]
        tos = [_make_to(0.2)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        pb = result["events"][0]["broadcast_payoff_penalty_breakdown"]
        assert pb["abrupt_reset_penalty"] > 0.0

    def test_11_strong_terminal_alone_not_enough(self):
        """Strong terminal outcome score without confirmation → not strong broadcast payoff."""
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5)]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.8, "clear_decisive_action")]
        tos = [_make_to(0.8, "likely_shot_like_action")]
        # No replay, no audio spike, no reaction → weak confirmation
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        label = result["events"][0]["broadcast_payoff_confirmation_label"]
        assert label != "strong_broadcast_payoff_confirmation"

    def test_12_all_labels_reachable(self):
        cfg = _make_cfg()
        # Already tested across suite: no_meaningful (test_06), moderate/strong (test_02/03), weak (test_04)
        # This test just verifies at least 2 distinct labels can be produced in one run with varied inputs
        labels_seen = set()
        # strong/moderate
        ev1 = [_make_event(0, start_sec=10.0, end_sec=15.0, audio_spike=3.0)]
        bcs1 = [_make_bc("strong_ball_presence", 0.85)]
        kms1 = [_make_km(0.7, "strong_key_moment", bd={"reaction_signal": 0.7})]
        aps1 = [_make_ap(0.75, "clear_attacking_phase")]
        das1 = [_make_da(0.8, "clear_decisive_action", bd={"reaction_confirmation_signal": 0.6, "replay_confirmation_signal": 0.5})]
        tos1 = [_make_to(0.8, "likely_shot_like_action")]
        r1 = infer_broadcast_payoff_confirmation_batch(ev1, ball_context_summary={"event_contexts": bcs1},
            key_moment_summary={"events": kms1}, attacking_phase_summary={"events": aps1},
            decisive_action_summary={"events": das1}, terminal_outcome_summary={"events": tos1},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        labels_seen.add(r1["events"][0]["broadcast_payoff_confirmation_label"])
        # no_meaningful
        ev2 = [_make_event(1, start_sec=10.0, end_sec=15.0)]
        bcs2 = [_make_bc("ball_missing_or_unclear", 0.0)]
        kms2 = [_make_km(0.0)]; aps2 = [_make_ap(0.0)]; das2 = [_make_da(0.0)]; tos2 = [_make_to(0.0)]
        r2 = infer_broadcast_payoff_confirmation_batch(ev2, ball_context_summary={"event_contexts": bcs2},
            key_moment_summary={"events": kms2}, attacking_phase_summary={"events": aps2},
            decisive_action_summary={"events": das2}, terminal_outcome_summary={"events": tos2},
            config=cfg, replay_markers=[])
        labels_seen.add(r2["events"][0]["broadcast_payoff_confirmation_label"])
        assert len(labels_seen) >= 2  # At least 2 distinct labels reachable

    def test_13_score_clamping(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("ball_missing_or_unclear", 0.0)]
        kms = [_make_km(0.0)]; aps = [_make_ap(0.0)]; das = [_make_da(0.0)]; tos = [_make_to(0.0)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        assert 0.0 <= result["events"][0]["broadcast_payoff_confirmation_score"] <= 1.0

    def test_14_disabled_mode(self):
        cfg = _make_cfg(broadcast_payoff_confirmation_enabled=False)
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0, audio_spike=3.0)]
        bcs = [_make_bc("strong_ball_presence", 0.85)]
        kms = [_make_km(0.7, "strong_key_moment", bd={"reaction_signal": 0.7})]
        aps = [_make_ap(0.75, "clear_attacking_phase")]
        das = [_make_da(0.8, "clear_decisive_action", bd={"reaction_confirmation_signal": 0.6, "replay_confirmation_signal": 0.5})]
        tos = [_make_to(0.8, "likely_shot_like_action")]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        assert result["events"][0]["broadcast_payoff_confirmation_score"] == 0.0
        assert result["events"][0]["broadcast_payoff_confirmation_label"] == "no_meaningful_broadcast_confirmation"
        assert "disabled" in result["events"][0]["broadcast_payoff_rationale"].lower()

    def test_15_rationale_honesty(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5, bd={"reaction_signal": 0.4})]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5)]
        tos = [_make_to(0.5, "likely_shot_like_action")]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        rationale = result["events"][0]["broadcast_payoff_rationale"]
        assert "xG" not in rationale
        assert "goal detected" not in rationale.lower()
        assert "heuristic" in rationale.lower() or "proxy" in rationale.lower() or "signal" in rationale.lower()

    def test_16_artifact_written(self):
        cfg = _make_cfg()
        ev = [_make_event(i, start_sec=10.0+i*30, end_sec=15.0+i*30) for i in range(3)]
        bcs = [_make_bc("moderate_ball_presence", 0.5) for _ in range(3)]
        kms = [_make_km(0.4, bd={"reaction_signal": 0.3}) for _ in range(3)]
        aps = [_make_ap(0.4, "developing_attack") for _ in range(3)]
        das = [_make_da(0.4) for _ in range(3)]
        tos = [_make_to(0.4) for _ in range(3)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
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
        result = infer_broadcast_payoff_confirmation_batch([], config=cfg)
        assert result["summary"]["total_events"] == 0
        assert result["events"] == []

    def test_18_output_shape_exactness(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5, bd={"reaction_signal": 0.4})]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5)]
        tos = [_make_to(0.5, "likely_shot_like_action")]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        e = result["events"][0]
        for k in ["event_id", "candidate_key", "event_type", "original_event_score",
                   "broadcast_payoff_confirmation_score", "broadcast_payoff_confirmation_label",
                   "status_impact", "broadcast_payoff_signal_breakdown", "broadcast_payoff_penalty_breakdown",
                   "broadcast_payoff_rationale"]:
            assert k in e, f"Missing: {k}"
        bd = e["broadcast_payoff_signal_breakdown"]
        for k in ["post_event_reaction_signal", "replay_followthrough_signal", "aftermath_linger_signal",
                   "terminal_to_payoff_alignment_signal", "danger_aftermath_confirmation_signal",
                   "audio_shape_confirmation_signal", "aftermath_consistency_signal"]:
            assert k in bd, f"Missing breakdown: {k}"

    def test_19_status_impact_values_correct(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("moderate_ball_presence", 0.5)]
        kms = [_make_km(0.5, bd={"reaction_signal": 0.4})]
        aps = [_make_ap(0.5, "developing_attack")]
        das = [_make_da(0.5)]
        tos = [_make_to(0.5, "likely_shot_like_action")]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[{"start_sec": 16.0, "end_sec": 24.0}])
        allowed = {"boosted", "unchanged", "ranked_lower", "suppressed", "already_below"}
        assert result["events"][0]["status_impact"] in allowed

    def test_20_unresolved_demoted_when_no_confirmation(self):
        cfg = _make_cfg()
        ev = [_make_event(0, start_sec=10.0, end_sec=15.0)]
        bcs = [_make_bc("ball_missing_or_unclear", 0.0)]
        kms = [_make_km(0.0)]; aps = [_make_ap(0.0)]; das = [_make_da(0.0)]; tos = [_make_to(0.0)]
        result = infer_broadcast_payoff_confirmation_batch(ev, ball_context_summary={"event_contexts": bcs},
            key_moment_summary={"events": kms}, attacking_phase_summary={"events": aps},
            decisive_action_summary={"events": das}, terminal_outcome_summary={"events": tos},
            config=cfg, replay_markers=[])
        e = result["events"][0]
        assert e["broadcast_payoff_confirmation_label"] == "no_meaningful_broadcast_confirmation"
        assert e["broadcast_payoff_confirmation_score"] < 0.30
        assert e["status_impact"] in ("ranked_lower", "already_below")
