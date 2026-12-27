"""
Restart / Dead-Ball / Non-Open-Play Filtering — Batch FI-9

Answers: "Was this event part of real open-play attacking football,
a restart/dead-ball/setup phase, or a transition from restart into
meaningful open play?"

Uses FI-1 through FI-8 outputs plus movement structure, activation,
progression, and downstream football-layer alignment proxies.

This is NOT referee-state understanding.
This is NOT foul or whistle detection.
This is NOT true set-piece recognition.
This is NOT semantic possession analysis.
It is deterministic, football-native, and heuristic.
"""
from __future__ import annotations
import math
from typing import Any
from .config import PipelineConfig


def infer_play_state_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    decisive_action_summary: dict[str, Any] | None = None,
    terminal_outcome_summary: dict[str, Any] | None = None,
    broadcast_payoff_summary: dict[str, Any] | None = None,
    scoreboard_state_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Infer play-state for a batch of events."""
    if config is None: config = PipelineConfig()
    if ball_context_summary is None: ball_context_summary = {}
    if key_moment_summary is None: key_moment_summary = {}
    if attacking_phase_summary is None: attacking_phase_summary = {}
    if decisive_action_summary is None: decisive_action_summary = {}
    if terminal_outcome_summary is None: terminal_outcome_summary = {}
    if broadcast_payoff_summary is None: broadcast_payoff_summary = {}
    if scoreboard_state_summary is None: scoreboard_state_summary = {}

    if not config.play_state_inference_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])
    da_events = decisive_action_summary.get("events", [])
    to_events = terminal_outcome_summary.get("events", [])
    bp_events = broadcast_payoff_summary.get("events", [])
    sb_events = scoreboard_state_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}
        da = da_events[idx] if idx < len(da_events) else {}
        to = to_events[idx] if idx < len(to_events) else {}
        bp = bp_events[idx] if idx < len(bp_events) else {}
        sb = sb_events[idx] if idx < len(sb_events) else {}

        result = _infer_play_state_for_event(
            event=event, ball_context=bc, key_moment=km, attacking_phase=ap,
            decisive_action=da, terminal_outcome=to, broadcast_payoff=bp,
            scoreboard_state=sb, config=config)
        results.append(result)

    # Aggregate
    clear_c = sum(1 for r in results if r["play_state_label"] == "clear_open_play_attacking_sequence")
    transition_c = sum(1 for r in results if r["play_state_label"] == "transition_from_restart_into_open_play")
    restart_c = sum(1 for r in results if r["play_state_label"] == "set_piece_or_restart_like_sequence")
    stalled_c = sum(1 for r in results if r["play_state_label"] == "stalled_or_reset_phase")
    unclear_c = sum(1 for r in results if r["play_state_label"] == "unclear_play_state")
    scores = [r["play_state_score"] for r in results]
    avg_s = sum(scores) / len(scores) if scores else 0.0
    max_s = max(scores) if scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {"total_events": len(results),
            "clear_open_play_attacking_sequence_count": clear_c,
            "transition_from_restart_into_open_play_count": transition_c,
            "set_piece_or_restart_like_sequence_count": restart_c,
            "stalled_or_reset_phase_count": stalled_c,
            "unclear_play_state_count": unclear_c,
            "avg_play_state_score": round(avg_s, 4),
            "max_play_state_score": round(max_s, 4),
            "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"play_state_inference_enabled": config.play_state_inference_enabled,
            "clear_open_play_attacking_sequence_threshold": config.clear_open_play_attacking_sequence_threshold,
            "transition_from_restart_into_open_play_threshold": config.transition_from_restart_into_open_play_threshold,
            "set_piece_or_restart_like_sequence_threshold": config.set_piece_or_restart_like_sequence_threshold,
            "stalled_or_reset_phase_threshold": config.stalled_or_reset_phase_threshold},
        "blockers": [],
    }


def _infer_play_state_for_event(
    *, event: dict[str, Any], ball_context: dict[str, Any], key_moment: dict[str, Any],
    attacking_phase: dict[str, Any], decisive_action: dict[str, Any],
    terminal_outcome: dict[str, Any], broadcast_payoff: dict[str, Any],
    scoreboard_state: dict[str, Any], config: PipelineConfig,
) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    original_event_score = float(event.get("final_score", 0.0) or 0.0)
    event_duration = max(end_sec - start_sec, 0.001)

    # Extract context from upstream layers
    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)
    ap_label = str(attacking_phase.get("attacking_phase_label", "non_attacking_or_unclear"))
    ap_bd = attacking_phase.get("attacking_phase_breakdown", {})
    if not isinstance(ap_bd, dict): ap_bd = {}

    da_score = float(decisive_action.get("decisive_action_score", 0.0) or 0.0)
    da_label = str(decisive_action.get("decisive_action_label", "non_decisive_or_unclear"))
    da_bd = decisive_action.get("decisive_action_breakdown", {})
    if not isinstance(da_bd, dict): da_bd = {}

    to_score = float(terminal_outcome.get("terminal_outcome_score", 0.0) or 0.0)
    to_label = str(terminal_outcome.get("terminal_outcome_label", "unresolved_or_ambiguous"))
    to_bd = terminal_outcome.get("terminal_outcome_signal_breakdown", {})
    if not isinstance(to_bd, dict): to_bd = {}

    bp_score = float(broadcast_payoff.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    bp_label = str(broadcast_payoff.get("broadcast_payoff_confirmation_label", "no_meaningful_broadcast_confirmation"))

    sb_score = float(scoreboard_state.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_label = str(scoreboard_state.get("scoreboard_state_confirmation_label", "no_meaningful_scoreboard_or_broadcast_state_confirmation"))

    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)

    bc_label = str(ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear"))
    ball_positions = ball_context.get("ball_positions", [])
    ball_motion_intensity = float(ball_context.get("ball_context", ball_context).get("ball_motion_intensity", 0.0) or 0.0)
    ball_direction_consistency = float(ball_context.get("ball_context", ball_context).get("ball_motion_direction_consistency", 0.0) or 0.0)
    ball_coverage = float(ball_context.get("ball_context", ball_context).get("coverage_ratio", 0.0) or 0.0)

    # ── 7 Positive signals ────────────────────────────────────────────
    open_play_continuity = _open_play_continuity_signal(
        ap_score=ap_score, ap_label=ap_label, ap_bd=ap_bd,
        ball_coverage=ball_coverage, ball_motion_intensity=ball_motion_intensity,
        ball_direction_consistency=ball_direction_consistency, config=config)

    progressive_ball_reentry = _progressive_ball_reentry_signal(
        ball_positions=ball_positions, ball_motion_intensity=ball_motion_intensity,
        ball_direction_consistency=ball_direction_consistency,
        event_start=start_sec, event_end=end_sec, event_duration=event_duration, config=config)

    restart_shape_inverse = _restart_shape_penalty_inverse_signal(
        event_duration=event_duration, ball_positions=ball_positions,
        ball_motion_intensity=ball_motion_intensity, config=config)

    attack_progression_alignment = _attack_progression_alignment_signal(
        ap_score=ap_score, ap_label=ap_label, da_score=da_score,
        ball_coverage=ball_coverage, ball_motion_intensity=ball_motion_intensity, config=config)

    terminal_followthrough = _terminal_followthrough_compatibility_signal(
        to_score=to_score, to_label=to_label, bp_score=bp_score, bp_label=bp_label,
        sb_score=sb_score, sb_label=sb_label, config=config)

    tempo_escalation = _tempo_escalation_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        event_duration=event_duration, ap_score=ap_score, bp_score=bp_score, config=config)

    play_state_consensus = _play_state_consensus_signal(
        ball_coverage=ball_coverage, ap_score=ap_score, da_score=da_score,
        to_score=to_score, bp_score=bp_score, sb_score=sb_score, config=config)

    # ── 5 Penalties ───────────────────────────────────────────────────
    static_setup_penalty = 0.0
    if ball_motion_intensity < 0.15 and ball_positions and len(ball_positions) >= 3:
        # Check for long static segment: most positions have very low movement
        speeds = []
        for i in range(1, len(ball_positions)):
            dx = float(ball_positions[i].get("x", 0.0)) - float(ball_positions[i-1].get("x", 0.0))
            dy = float(ball_positions[i].get("y", 0.0)) - float(ball_positions[i-1].get("y", 0.0))
            speeds.append(math.sqrt(dx*dx + dy*dy))
        if speeds:
            avg_speed = sum(speeds) / len(speeds)
            if avg_speed < 5.0:  # Very low average movement
                static_setup_penalty = config.play_state_static_setup_penalty_max * (1.0 - avg_speed / 5.0)

    low_ball_activation_penalty = 0.0
    if bc_label == "weak_ball_presence" or bc_label == "ball_missing_or_unclear":
        low_ball_activation_penalty = config.play_state_low_ball_activation_penalty_max * 0.7
    elif ball_coverage < 0.25:
        low_ball_activation_penalty = config.play_state_low_ball_activation_penalty_max * (1.0 - ball_coverage / 0.25)

    restart_like_shape_penalty = 0.0
    # Detect restart-like structure: low early tempo, narrow activation, weak progression
    if ap_score < 0.30 and ball_motion_intensity < 0.20:
        restart_like_shape_penalty = config.play_state_restart_like_shape_penalty_max
    elif ap_score < 0.45 and ball_motion_intensity < 0.30:
        restart_like_shape_penalty = config.play_state_restart_like_shape_penalty_max * 0.5

    weak_attack_resolution_penalty = 0.0
    if ap_score < 0.25 and da_score < 0.20 and to_score < 0.20:
        weak_attack_resolution_penalty = config.play_state_weak_attack_resolution_penalty_max

    abrupt_non_play_reset_penalty = 0.0
    # Detect abrupt collapse: good start but then nothing
    if ball_direction_consistency > 0.3 and ball_motion_intensity < 0.15:
        abrupt_non_play_reset_penalty = config.play_state_abrupt_non_play_reset_penalty_max * 0.5

    # ── Combine ───────────────────────────────────────────────────────
    raw = (
        config.play_state_open_play_continuity_weight * open_play_continuity +
        config.play_state_progressive_ball_reentry_weight * progressive_ball_reentry +
        config.play_state_restart_shape_penalty_inverse_weight * restart_shape_inverse +
        config.play_state_attack_progression_alignment_weight * attack_progression_alignment +
        config.play_state_terminal_followthrough_compatibility_weight * terminal_followthrough +
        config.play_state_tempo_escalation_weight * tempo_escalation +
        config.play_state_play_state_consensus_weight * play_state_consensus
    )

    final_score = _clamp(raw - static_setup_penalty - low_ball_activation_penalty -
                          restart_like_shape_penalty - weak_attack_resolution_penalty -
                          abrupt_non_play_reset_penalty)

    # ── Label ─────────────────────────────────────────────────────────
    label = _classify_play_state(
        score=final_score, open_play_continuity=open_play_continuity,
        progressive_ball_reentry=progressive_ball_reentry,
        restart_like_shape_penalty=restart_like_shape_penalty,
        static_setup_penalty=static_setup_penalty,
        tempo_escalation=tempo_escalation, config=config)

    # ── Status impact ─────────────────────────────────────────────────
    status = _compute_play_state_status_impact(final_score, label, original_event_score, config)

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_play_state_rationale(
        event_id, event_type, final_score, label, open_play_continuity,
        progressive_ball_reentry, restart_shape_inverse, attack_progression_alignment,
        terminal_followthrough, tempo_escalation, play_state_consensus,
        static_setup_penalty, low_ball_activation_penalty, restart_like_shape_penalty,
        weak_attack_resolution_penalty, abrupt_non_play_reset_penalty, bc_label)

    breakdown = {
        "open_play_continuity_signal": round(open_play_continuity, 4),
        "progressive_ball_reentry_signal": round(progressive_ball_reentry, 4),
        "restart_shape_penalty_inverse_signal": round(restart_shape_inverse, 4),
        "attack_progression_alignment_signal": round(attack_progression_alignment, 4),
        "terminal_followthrough_compatibility_signal": round(terminal_followthrough, 4),
        "tempo_escalation_signal": round(tempo_escalation, 4),
        "play_state_consensus_signal": round(play_state_consensus, 4),
    }
    penalties = {
        "static_setup_penalty": round(static_setup_penalty, 4),
        "low_ball_activation_penalty": round(low_ball_activation_penalty, 4),
        "restart_like_shape_penalty": round(restart_like_shape_penalty, 4),
        "weak_attack_resolution_penalty": round(weak_attack_resolution_penalty, 4),
        "abrupt_non_play_reset_penalty": round(abrupt_non_play_reset_penalty, 4),
    }

    return {
        "event_id": event_id, "candidate_key": candidate_key, "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "play_state_score": round(final_score, 4),
        "play_state_label": label, "status_impact": status,
        "play_state_signal_breakdown": breakdown,
        "play_state_penalty_breakdown": penalties,
        "play_state_rationale": rationale,
    }


# ---------------------------------------------------------------------------
# 7 Positive signals
# ---------------------------------------------------------------------------

def _open_play_continuity_signal(
    *, ap_score: float, ap_label: str, ap_bd: dict,
    ball_coverage: float, ball_motion_intensity: float,
    ball_direction_consistency: float, config: PipelineConfig,
) -> float:
    """Measures whether event feels like naturally flowing football."""
    signals: list[float] = []

    # Strong attacking phase continuity
    if ap_score >= 0.55:
        signals.append(ap_score * 0.8)
    elif ap_score >= 0.30:
        signals.append(ap_score * 0.5)

    # Ball motion continuity
    if ball_motion_intensity >= 0.40 and ball_direction_consistency >= 0.40:
        signals.append((ball_motion_intensity * 0.5 + ball_direction_consistency * 0.5) * 0.6)
    elif ball_motion_intensity >= 0.20:
        signals.append(ball_motion_intensity * 0.3)

    # Ball coverage support
    if ball_coverage >= 0.40:
        signals.append(ball_coverage * 0.3)

    return _clamp(max(signals)) if signals else 0.0


def _progressive_ball_reentry_signal(
    *, ball_positions: list[dict], ball_motion_intensity: float,
    ball_direction_consistency: float, event_start: float, event_end: float,
    event_duration: float, config: PipelineConfig,
) -> float:
    """Measures whether ball re-enters meaningful play and continues into attack."""
    if not ball_positions or len(ball_positions) < 3:
        return ball_motion_intensity * 0.3 if ball_motion_intensity > 0.2 else 0.0

    # Compare early vs late ball activity
    mid_idx = len(ball_positions) // 2
    early = ball_positions[:mid_idx]
    late = ball_positions[mid_idx:]

    def _avg_speed(pts):
        if len(pts) < 2: return 0.0
        speeds = []
        for i in range(1, len(pts)):
            dx = float(pts[i].get("x", 0.0)) - float(pts[i-1].get("x", 0.0))
            dy = float(pts[i].get("y", 0.0)) - float(pts[i-1].get("y", 0.0))
            speeds.append(math.sqrt(dx*dx + dy*dy))
        return sum(speeds) / len(speeds)

    early_speed = _avg_speed(early)
    late_speed = _avg_speed(late)

    signals: list[float] = []
    # Ball becomes more active over time
    if late_speed > early_speed * 1.3 and late_speed > 10.0:
        escalation = min(1.0, (late_speed - early_speed) / max(early_speed, 1.0) / 2.0)
        signals.append(escalation * 0.7)
    elif late_speed > 15.0:
        signals.append(min(1.0, late_speed / 40.0) * 0.5)
    elif ball_motion_intensity > 0.30 and ball_direction_consistency > 0.30:
        signals.append((ball_motion_intensity + ball_direction_consistency) / 2.0 * 0.4)

    return _clamp(max(signals)) if signals else 0.0


def _restart_shape_penalty_inverse_signal(
    *, event_duration: float, ball_positions: list[dict],
    ball_motion_intensity: float, config: PipelineConfig,
) -> float:
    """Measures absence of restart-like structure. Higher = less restart-like."""
    # Base: moderate motion intensity suggests non-restart
    base = min(1.0, ball_motion_intensity / 0.4) if ball_motion_intensity > 0.1 else 0.0

    signals: list[float] = [base]

    # If ball positions show consistent movement (not static), bonus
    if ball_positions and len(ball_positions) >= 4:
        speeds = []
        for i in range(1, len(ball_positions)):
            dx = float(ball_positions[i].get("x", 0.0)) - float(ball_positions[i-1].get("x", 0.0))
            dy = float(ball_positions[i].get("y", 0.0)) - float(ball_positions[i-1].get("y", 0.0))
            speeds.append(math.sqrt(dx*dx + dy*dy))
        if speeds:
            avg_speed = sum(speeds) / len(speeds)
            min_speed = min(speeds)
            # Consistent movement = not restart
            if avg_speed > 10.0 and min_speed > 2.0:
                signals.append(0.6)
            elif avg_speed > 5.0:
                signals.append(0.3)

    return _clamp(max(signals))


def _attack_progression_alignment_signal(
    *, ap_score: float, ap_label: str, da_score: float,
    ball_coverage: float, ball_motion_intensity: float, config: PipelineConfig,
) -> float:
    """Measures whether FI-4 attacking phase and FI-5 decisive progression align with open play."""
    signals: list[float] = []

    # Strong attacking phase + decisive support
    if ap_score >= 0.50 and da_score >= 0.40:
        signals.append((ap_score + da_score) / 2.0)
    elif ap_score >= 0.30 and da_score >= 0.25:
        signals.append((ap_score + da_score) / 2.0 * 0.6)

    # Ball progression support
    if ball_coverage >= 0.35 and ball_motion_intensity >= 0.25:
        signals.append((ball_coverage + ball_motion_intensity) / 2.0 * 0.5)

    return _clamp(max(signals)) if signals else 0.0


def _terminal_followthrough_compatibility_signal(
    *, to_score: float, to_label: str, bp_score: float, bp_label: str,
    sb_score: float, sb_label: str, config: PipelineConfig,
) -> float:
    """Measures whether FI-6/FI-7/FI-8 support a live-play ending."""
    signals: list[float] = []

    # Terminal outcome + broadcast payoff compatibility
    if to_score >= 0.50 and bp_score >= 0.40:
        signals.append((to_score * 0.5 + bp_score * 0.5) * 0.7)
    elif to_score >= 0.30 and bp_score >= 0.25:
        signals.append((to_score + bp_score) / 2.0 * 0.4)

    # Scoreboard support bonus
    if sb_score >= 0.30:
        signals.append(sb_score * 0.3)

    # Non-clearance terminal labels are compatible with open play
    if to_label in ("likely_shot_like_action", "likely_scramble_or_loose_box_resolution"):
        signals.append(0.4)
    elif to_label in ("likely_cross_like_delivery", "likely_cutback_or_final_pass"):
        signals.append(0.3)

    return _clamp(max(signals)) if signals else 0.0


def _tempo_escalation_signal(
    *, ball_positions: list[dict], event_start: float, event_end: float,
    event_duration: float, ap_score: float, bp_score: float, config: PipelineConfig,
) -> float:
    """Measures whether event escalates from lower tempo into meaningful live tempo."""
    if not ball_positions or len(ball_positions) < 4:
        # Fallback: use downstream signals
        if ap_score >= 0.40 and bp_score >= 0.30:
            return (ap_score + bp_score) / 2.0 * 0.4
        return 0.0

    # Split into thirds
    n = len(ball_positions)
    early_end = n // 3
    late_start = 2 * n // 3
    early = ball_positions[:early_end]
    late = ball_positions[late_start:]

    def _avg_speed(pts):
        if len(pts) < 2: return 0.0
        speeds = []
        for i in range(1, len(pts)):
            dx = float(pts[i].get("x", 0.0)) - float(pts[i-1].get("x", 0.0))
            dy = float(pts[i].get("y", 0.0)) - float(pts[i-1].get("y", 0.0))
            speeds.append(math.sqrt(dx*dx + dy*dy))
        return sum(speeds) / len(speeds)

    early_speed = _avg_speed(early)
    late_speed = _avg_speed(late)

    signals: list[float] = []
    if early_speed > 0 and late_speed > early_speed:
        ratio = (late_speed - early_speed) / max(early_speed, 1.0)
        signals.append(min(1.0, ratio) * 0.6)
    elif late_speed > 15.0:
        signals.append(min(1.0, late_speed / 40.0) * 0.4)

    return _clamp(max(signals)) if signals else 0.0


def _play_state_consensus_signal(
    *, ball_coverage: float, ap_score: float, da_score: float,
    to_score: float, bp_score: float, sb_score: float, config: PipelineConfig,
) -> float:
    """Consensus across available layers that sequence was real open football."""
    signals = [ball_coverage, ap_score, da_score, to_score, bp_score, sb_score]
    # Count how many are above meaningful threshold
    above = sum(1 for s in signals if s >= 0.30)
    if above >= 5:
        return _clamp(sum(signals) / len(signals) * 1.1)
    elif above >= 4:
        return _clamp(sum(signals) / len(signals) * 0.8)
    elif above >= 3:
        return _clamp(sum(signals) / len(signals) * 0.5)
    return _clamp(sum(signals) / len(signals) * 0.3)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _classify_play_state(
    *, score: float, open_play_continuity: float, progressive_ball_reentry: float,
    restart_like_shape_penalty: float, static_setup_penalty: float,
    tempo_escalation: float, config: PipelineConfig,
) -> str:
    """Classify play state using score and signal pattern."""
    restart_dominant = restart_like_shape_penalty > 0.3 or static_setup_penalty > 0.3

    if (score >= config.clear_open_play_attacking_sequence_threshold and
        not restart_dominant and open_play_continuity >= 0.30):
        return "clear_open_play_attacking_sequence"

    if (score >= config.transition_from_restart_into_open_play_threshold and
        progressive_ball_reentry >= 0.25 and tempo_escalation >= 0.20):
        return "transition_from_restart_into_open_play"

    if restart_dominant and score >= config.set_piece_or_restart_like_sequence_threshold:
        return "set_piece_or_restart_like_sequence"

    if score < config.stalled_or_reset_phase_threshold and (
        static_setup_penalty > 0.1 or restart_like_shape_penalty > 0.1):
        return "stalled_or_reset_phase"

    return "unclear_play_state"


def _compute_play_state_status_impact(
    score: float, label: str, original_event_score: float, config: PipelineConfig,
) -> str:
    if label == "clear_open_play_attacking_sequence":
        return "boosted"
    if label == "transition_from_restart_into_open_play":
        return "boosted"
    if label == "set_piece_or_restart_like_sequence":
        return "ranked_lower"
    if label == "stalled_or_reset_phase":
        if original_event_score < config.stalled_or_reset_phase_threshold:
            return "already_below"
        return "ranked_lower"
    return "unchanged"


def _build_play_state_rationale(
    event_id: str, event_type: str, score: float, label: str,
    open_play_continuity: float, progressive_ball_reentry: float,
    restart_shape_inverse: float, attack_progression_alignment: float,
    terminal_followthrough: float, tempo_escalation: float,
    play_state_consensus: float, static_setup_penalty: float,
    low_ball_activation_penalty: float, restart_like_shape_penalty: float,
    weak_attack_resolution_penalty: float, abrupt_non_play_reset_penalty: float,
    ball_context_label: str,
) -> str:
    parts = [f"Event {event_id} ({event_type}): play_state_score={score:.3f}, label={label}"]

    tops = sorted([
        ("open_play_continuity", open_play_continuity),
        ("progressive_ball_reentry", progressive_ball_reentry),
        ("restart_shape_inverse", restart_shape_inverse),
        ("attack_progression_alignment", attack_progression_alignment),
        ("terminal_followthrough", terminal_followthrough),
        ("tempo_escalation", tempo_escalation),
        ("play_state_consensus", play_state_consensus),
    ], key=lambda x: -x[1])[:2]
    parts.append("Top signals: " + ", ".join(f"{n}={v:.3f}" for n, v in tops))

    pens = []
    if static_setup_penalty > 0.01: pens.append(f"static_setup={static_setup_penalty:.3f}")
    if low_ball_activation_penalty > 0.01: pens.append(f"low_ball_activation={low_ball_activation_penalty:.3f}")
    if restart_like_shape_penalty > 0.01: pens.append(f"restart_like_shape={restart_like_shape_penalty:.3f}")
    if weak_attack_resolution_penalty > 0.01: pens.append(f"weak_attack_resolution={weak_attack_resolution_penalty:.3f}")
    if abrupt_non_play_reset_penalty > 0.01: pens.append(f"abrupt_reset={abrupt_non_play_reset_penalty:.3f}")
    if pens: parts.append("Penalties: " + ", ".join(pens))

    parts.append(f"Ball context: {ball_context_label}")

    if label == "clear_open_play_attacking_sequence":
        parts.append("Note: This is heuristic play-state inference, not referee-state understanding, "
                      "foul detection, true set-piece recognition, or semantic possession analysis.")
    elif label == "unclear_play_state":
        parts.append("Note: Unclear play-state does not prove the event lacks football importance; "
                      "available heuristic signals did not indicate clear open-play structure.")

    return "; ".join(parts)


def _disabled_batch_result(events):
    results = []
    for e in events:
        eid = str(e.get("event_id", "")); etype = str(e.get("event_type", ""))
        orig = float(e.get("final_score", 0.0) or 0.0)
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "event_type": etype, "original_event_score": round(orig, 4),
            "play_state_score": 0.0, "play_state_label": "unclear_play_state",
            "status_impact": "unchanged",
            "play_state_signal_breakdown": {
                "open_play_continuity_signal": 0.0, "progressive_ball_reentry_signal": 0.0,
                "restart_shape_penalty_inverse_signal": 0.0, "attack_progression_alignment_signal": 0.0,
                "terminal_followthrough_compatibility_signal": 0.0, "tempo_escalation_signal": 0.0,
                "play_state_consensus_signal": 0.0},
            "play_state_penalty_breakdown": {
                "static_setup_penalty": 0.0, "low_ball_activation_penalty": 0.0,
                "restart_like_shape_penalty": 0.0, "weak_attack_resolution_penalty": 0.0,
                "abrupt_non_play_reset_penalty": 0.0},
            "play_state_rationale": f"Event {eid} ({etype}): play-state inference disabled. All signals 0.0.",
        })
    return {"events": results,
        "summary": {"total_events": len(results),
            "clear_open_play_attacking_sequence_count": 0, "transition_from_restart_into_open_play_count": 0,
            "set_piece_or_restart_like_sequence_count": 0, "stalled_or_reset_phase_count": 0,
            "unclear_play_state_count": len(results),
            "avg_play_state_score": 0.0, "max_play_state_score": 0.0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
        "config_used": {"play_state_inference_enabled": False},
        "blockers": [{"reason": "play_state_inference_disabled"}]}


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
