"""
Terminal Outcome Typing and Resolution Semantics — Batch FI-6

Answers: "What kind of likely football ending happened here?"

Infers per-event terminal outcome type using label-specific affinities
based on already-available football-native proxies from FI-1 through FI-5.

Labels:
  likely_shot_like_action
  likely_cross_like_delivery
  likely_cutback_or_final_pass
  likely_scramble_or_loose_box_resolution
  likely_clearance_or_deflection
  unresolved_or_ambiguous

This is NOT true shot/pass/cross recognition, NOT xG, NOT event semantics.
It is broadcast-space proxy logic for terminal football realism.
"""
from __future__ import annotations

import math
from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def infer_terminal_outcome_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    decisive_action_summary: dict[str, Any] | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Infer terminal outcome type for a batch of events.

    Parameters
    ----------
    events : list[dict]
        Must contain: event_id, event_type, final_score, start_sec/end_sec.
    ball_context_summary : dict, optional
        FI-1 ball event context summary (event_contexts list).
    key_moment_summary : dict, optional
        FI-3 key moment summary (events list).
    attacking_phase_summary : dict, optional
        FI-4 attacking phase summary (events list).
    decisive_action_summary : dict, optional
        FI-5 decisive action summary (events list).
    payoff_events : list, optional
    replay_markers : list, optional
    audio_signal : list, optional
    audio_sample_rate : float
    config : PipelineConfig, optional

    Returns
    -------
    dict
        events: per-event results
        summary: aggregate stats
        blockers: list
    """
    if config is None:
        config = PipelineConfig()
    if ball_context_summary is None:
        ball_context_summary = {}
    if key_moment_summary is None:
        key_moment_summary = {}
    if attacking_phase_summary is None:
        attacking_phase_summary = {}
    if decisive_action_summary is None:
        decisive_action_summary = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    if not config.terminal_outcome_typing_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])
    da_events = decisive_action_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}
        da = da_events[idx] if idx < len(da_events) else {}

        result = _infer_terminal_outcome_for_event(
            event=event,
            ball_context=bc,
            key_moment=km,
            attacking_phase=ap,
            decisive_action=da,
            payoff_events=payoff_events,
            replay_markers=replay_markers,
            audio_signal=audio_signal,
            audio_sample_rate=audio_sample_rate,
            config=config,
        )
        results.append(result)

    # ── Aggregate stats ───────────────────────────────────────────────
    shot_count = sum(1 for r in results if r["terminal_outcome_label"] == "likely_shot_like_action")
    cross_count = sum(1 for r in results if r["terminal_outcome_label"] == "likely_cross_like_delivery")
    cutback_count = sum(1 for r in results if r["terminal_outcome_label"] == "likely_cutback_or_final_pass")
    scramble_count = sum(1 for r in results if r["terminal_outcome_label"] == "likely_scramble_or_loose_box_resolution")
    clearance_count = sum(1 for r in results if r["terminal_outcome_label"] == "likely_clearance_or_deflection")
    unresolved_count = sum(1 for r in results if r["terminal_outcome_label"] == "unresolved_or_ambiguous")

    scores = [r["terminal_outcome_score"] for r in results]
    avg_score = sum(scores) / len(scores) if scores else 0.0
    max_score = max(scores) if scores else 0.0

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "likely_shot_like_action_count": shot_count,
            "likely_cross_like_delivery_count": cross_count,
            "likely_cutback_or_final_pass_count": cutback_count,
            "likely_scramble_or_loose_box_resolution_count": scramble_count,
            "likely_clearance_or_deflection_count": clearance_count,
            "unresolved_or_ambiguous_count": unresolved_count,
            "avg_terminal_outcome_score": round(avg_score, 4),
            "max_terminal_outcome_score": round(max_score, 4),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "terminal_outcome_typing_enabled": config.terminal_outcome_typing_enabled,
            "clear_terminal_outcome_threshold": config.clear_terminal_outcome_threshold,
            "likely_terminal_outcome_threshold": config.likely_terminal_outcome_threshold,
            "possible_terminal_outcome_threshold": config.possible_terminal_outcome_threshold,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Per-event inference
# ---------------------------------------------------------------------------


def _infer_terminal_outcome_for_event(
    *,
    event: dict[str, Any],
    ball_context: dict[str, Any],
    key_moment: dict[str, Any],
    attacking_phase: dict[str, Any],
    decisive_action: dict[str, Any],
    payoff_events: list[dict[str, Any]],
    replay_markers: list[dict[str, Any]],
    audio_signal: list[float],
    audio_sample_rate: float,
    config: PipelineConfig,
) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    original_event_score = float(event.get("final_score", 0.0) or 0.0)

    # Ball data
    ball_positions = ball_context.get("ball_positions", [])
    ball_context_label = str(
        ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear")
    )

    # FI-3 context
    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)
    km_breakdown = key_moment.get("score_breakdown", {})
    if not isinstance(km_breakdown, dict):
        km_breakdown = {}

    # FI-4 context
    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)
    ap_label = str(attacking_phase.get("attacking_phase_label", "non_attacking_or_unclear"))

    # FI-5 context
    da_score = float(decisive_action.get("decisive_action_score", 0.0) or 0.0)
    da_label = str(decisive_action.get("decisive_action_label", "non_decisive_or_unclear"))
    da_breakdown = decisive_action.get("decisive_action_breakdown", {})
    if not isinstance(da_breakdown, dict):
        da_breakdown = {}

    # ── Compute 7 positive signals ────────────────────────────────────
    terminal_speed_commit = _compute_terminal_speed_commit_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        da_breakdown=da_breakdown, config=config,
    )

    terminal_direction_commit = _compute_terminal_direction_commit_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        da_breakdown=da_breakdown, config=config,
    )

    box_entry_or_danger_peak = _compute_box_entry_or_danger_peak_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        attacking_phase=attacking_phase, decisive_action=decisive_action, config=config,
    )

    delivery_shape = _compute_delivery_shape_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        ap_score=ap_score, da_score=da_score, terminal_speed_commit=terminal_speed_commit,
        config=config,
    )

    terminal_reaction_confirmation = _compute_terminal_reaction_confirmation_signal(
        km_breakdown=km_breakdown, da_breakdown=da_breakdown,
        event_end=end_sec, replay_markers=replay_markers,
        audio_signal=audio_signal, audio_sample_rate=audio_sample_rate,
        event=event, config=config,
    )

    scramble_resolution = _compute_scramble_resolution_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        terminal_reaction_confirmation=terminal_reaction_confirmation,
        terminal_direction_commit=terminal_direction_commit,
        da_score=da_score, config=config,
    )

    attack_to_resolution_alignment = _compute_attack_to_resolution_alignment_signal(
        ap_score=ap_score, km_score=km_score, da_score=da_score, config=config,
    )

    # ── Compute penalties ─────────────────────────────────────────────
    missing_ball_penalty = 0.0
    if ball_context_label == "ball_missing_or_unclear":
        missing_ball_penalty = config.terminal_missing_ball_penalty_max

    low_attack_context_penalty = 0.0
    if ap_score < 0.30:
        deficit = 0.30 - ap_score
        low_attack_context_penalty = config.terminal_low_attack_context_penalty_max * (deficit / 0.30)

    low_resolution_penalty = 0.0
    if da_label in ("attack_without_clear_resolution", "non_decisive_or_unclear"):
        low_resolution_penalty = config.terminal_low_resolution_penalty_max * 0.7

    chaotic_non_terminal_penalty = 0.0
    has_real_support = (
        box_entry_or_danger_peak >= 0.3 or
        terminal_reaction_confirmation >= 0.2 or
        attack_to_resolution_alignment >= 0.3
    )
    if not has_real_support and terminal_direction_commit < 0.2:
        # Check if ball motion is erratic (direction changes wildly)
        if ball_positions and len(ball_positions) >= 3:
            chaotic_non_terminal_penalty = config.terminal_chaotic_non_terminal_penalty_max * 0.5

    # ── Compute label affinities ──────────────────────────────────────
    shot_affinity = _shot_like_affinity(
        terminal_speed_commit=terminal_speed_commit,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        attack_to_resolution_alignment=attack_to_resolution_alignment,
        terminal_reaction_confirmation=terminal_reaction_confirmation,
    )
    cross_affinity = _cross_like_affinity(
        delivery_shape=delivery_shape,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        attack_to_resolution_alignment=attack_to_resolution_alignment,
        terminal_speed_commit=terminal_speed_commit,
    )
    cutback_affinity = _cutback_like_affinity(
        delivery_shape=delivery_shape,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        attack_to_resolution_alignment=attack_to_resolution_alignment,
        terminal_reaction_confirmation=terminal_reaction_confirmation,
    )
    scramble_affinity = _scramble_like_affinity(
        scramble_resolution=scramble_resolution,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        terminal_reaction_confirmation=terminal_reaction_confirmation,
        terminal_direction_commit=terminal_direction_commit,
        da_score=da_score,
    )
    clearance_affinity = _clearance_like_affinity(
        attack_to_resolution_alignment=attack_to_resolution_alignment,
        terminal_speed_commit=terminal_speed_commit,
        box_entry_or_danger_peak=box_entry_or_danger_peak,
        terminal_reaction_confirmation=terminal_reaction_confirmation,
    )

    # ── Apply penalties to affinities ─────────────────────────────────
    total_penalty = (
        missing_ball_penalty + low_attack_context_penalty +
        low_resolution_penalty + chaotic_non_terminal_penalty
    )

    shot_affinity = max(0.0, shot_affinity - total_penalty)
    cross_affinity = max(0.0, cross_affinity - total_penalty)
    cutback_affinity = max(0.0, cutback_affinity - total_penalty)
    scramble_affinity = max(0.0, scramble_affinity - total_penalty)
    clearance_affinity = max(0.0, clearance_affinity - total_penalty)

    # Overall terminal outcome score = max affinity
    terminal_outcome_score = _clamp(max(shot_affinity, cross_affinity, cutback_affinity,
                                         scramble_affinity, clearance_affinity))

    # ── Select label ──────────────────────────────────────────────────
    affinities = {
        "likely_shot_like_action": shot_affinity,
        "likely_cross_like_delivery": cross_affinity,
        "likely_cutback_or_final_pass": cutback_affinity,
        "likely_scramble_or_loose_box_resolution": scramble_affinity,
        "likely_clearance_or_deflection": clearance_affinity,
    }

    # Find highest affinity
    best_label = max(affinities, key=affinities.get)
    best_score = affinities[best_label]

    # Threshold check: if best affinity is below threshold, label is unresolved
    if best_score < config.possible_terminal_outcome_threshold:
        terminal_outcome_label = "unresolved_or_ambiguous"
    else:
        terminal_outcome_label = best_label

    # ── Status impact ─────────────────────────────────────────────────
    status_impact = _compute_terminal_status_impact(
        terminal_outcome_score=terminal_outcome_score,
        terminal_outcome_label=terminal_outcome_label,
        original_event_score=original_event_score,
        config=config,
    )

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_terminal_outcome_rationale(
        event_id=event_id, event_type=event_type,
        terminal_outcome_score=terminal_outcome_score,
        terminal_outcome_label=terminal_outcome_label,
        shot_affinity=shot_affinity, cross_affinity=cross_affinity,
        cutback_affinity=cutback_affinity, scramble_affinity=scramble_affinity,
        clearance_affinity=clearance_affinity,
        total_penalty=total_penalty, ball_context_label=ball_context_label,
    )

    # ── Breakdown dict ────────────────────────────────────────────────
    breakdown = {
        "terminal_speed_commit_signal": round(terminal_speed_commit, 4),
        "terminal_direction_commit_signal": round(terminal_direction_commit, 4),
        "box_entry_or_danger_peak_signal": round(box_entry_or_danger_peak, 4),
        "delivery_shape_signal": round(delivery_shape, 4),
        "terminal_reaction_confirmation_signal": round(terminal_reaction_confirmation, 4),
        "scramble_resolution_signal": round(scramble_resolution, 4),
        "attack_to_resolution_alignment_signal": round(attack_to_resolution_alignment, 4),
        "shot_like_affinity": round(shot_affinity, 4),
        "cross_like_affinity": round(cross_affinity, 4),
        "cutback_like_affinity": round(cutback_affinity, 4),
        "scramble_like_affinity": round(scramble_affinity, 4),
        "clearance_like_affinity": round(clearance_affinity, 4),
        "missing_ball_penalty": round(missing_ball_penalty, 4),
        "low_attack_context_penalty": round(low_attack_context_penalty, 4),
        "low_resolution_penalty": round(low_resolution_penalty, 4),
        "chaotic_non_terminal_penalty": round(chaotic_non_terminal_penalty, 4),
    }

    return {
        "event_id": event_id,
        "candidate_key": candidate_key,
        "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "terminal_outcome_score": round(terminal_outcome_score, 4),
        "terminal_outcome_label": terminal_outcome_label,
        "status_impact": status_impact,
        "terminal_outcome_signal_breakdown": breakdown,
        "terminal_outcome_penalty_breakdown": {
            "missing_ball_penalty": round(missing_ball_penalty, 4),
            "low_attack_context_penalty": round(low_attack_context_penalty, 4),
            "low_resolution_penalty": round(low_resolution_penalty, 4),
            "chaotic_non_terminal_penalty": round(chaotic_non_terminal_penalty, 4),
        },
        "terminal_outcome_rationale": rationale,
    }


# ---------------------------------------------------------------------------
# 7 Positive signals
# ---------------------------------------------------------------------------


def _compute_terminal_speed_commit_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float, event_end: float,
    da_breakdown: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures strong terminal acceleration or commitment in last part
    of event. Uses FI-5 terminal_ball_speed support.
    """
    signals: list[float] = []

    # FI-5 terminal ball speed signal
    fi5_speed = float(da_breakdown.get("terminal_ball_speed_signal", 0.0) or 0.0)
    if fi5_speed > 0.3:
        signals.append(fi5_speed)

    # Direct speed computation
    if ball_positions and len(ball_positions) >= 4:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
        if len(overlapping) < 4:
            overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]

        if len(overlapping) >= 4:
            overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))
            split_idx = max(1, int(len(overlapping) * 0.7))
            early = overlapping[:split_idx]
            late = overlapping[split_idx:]

            def _avg_speed(pts):
                if len(pts) < 2: return 0.0
                speeds = []
                for i in range(1, len(pts)):
                    dx = float(pts[i].get("x", 0.0)) - float(pts[i-1].get("x", 0.0))
                    dy = float(pts[i].get("y", 0.0)) - float(pts[i-1].get("y", 0.0))
                    speeds.append(math.sqrt(dx*dx + dy*dy))
                return sum(speeds) / len(speeds)

            early_s = _avg_speed(early)
            late_s = _avg_speed(late)
            if early_s > 1.0 and late_s > early_s:
                ratio = min(1.0, (late_s - early_s) / max(early_s, 1.0) / 2.0)
                signals.append(ratio)
            elif late_s > 10.0:
                signals.append(min(1.0, late_s / 80.0))

    return _clamp(max(signals)) if signals else 0.0


def _compute_terminal_direction_commit_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float, event_end: float,
    da_breakdown: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures coherent end-direction vs drifting/zig-zag."""
    signals: list[float] = []

    # FI-5 terminal direction change
    fi5_dir = float(da_breakdown.get("terminal_direction_change_signal", 0.0) or 0.0)
    if fi5_dir > 0.2:
        signals.append(fi5_dir * 0.7)

    if ball_positions:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
        if not overlapping:
            overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]

        if len(overlapping) >= 3:
            overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))
            # Last 40% for terminal direction
            split_idx = max(1, int(len(overlapping) * 0.6))
            terminal = overlapping[split_idx:]
            if len(terminal) >= 3:
                vectors = []
                for i in range(1, len(terminal)):
                    dx = float(terminal[i].get("x", 0.0)) - float(terminal[i-1].get("x", 0.0))
                    dy = float(terminal[i].get("y", 0.0)) - float(terminal[i-1].get("y", 0.0))
                    vectors.append((dx, dy))
                if len(vectors) >= 2:
                    # Check direction consistency
                    angle_changes = []
                    for i in range(1, len(vectors)):
                        v0, v1 = vectors[i-1], vectors[i]
                        m0 = math.sqrt(v0[0]**2 + v0[1]**2)
                        m1 = math.sqrt(v1[0]**2 + v1[1]**2)
                        if m0 < 1.0 or m1 < 1.0:
                            continue
                        cos_sim = (v0[0]*v1[0] + v0[1]*v1[1]) / (m0 * m1)
                        cos_sim = _clamp(cos_sim, -1.0, 1.0)
                        angle_changes.append(math.acos(cos_sim) / math.pi)

                    if angle_changes:
                        avg_angle = sum(angle_changes) / len(angle_changes)
                        std_angle = math.sqrt(sum((a - avg_angle)**2 for a in angle_changes) / len(angle_changes)) if len(angle_changes) > 1 else 0.0
                        # Coherent direction = moderate angle change with low variance
                        coherence = max(0.0, avg_angle - std_angle)
                        signals.append(_clamp(coherence))

    return _clamp(max(signals)) if signals else 0.0


def _compute_box_entry_or_danger_peak_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float, event_end: float,
    attacking_phase: dict[str, Any],
    decisive_action: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures whether terminal phase occurs in most dangerous broadcast-space region."""
    signals: list[float] = []

    # FI-4 danger zone signal (from attacking phase breakdown if available)
    ap_breakdown = attacking_phase.get("attacking_phase_breakdown", {})
    if isinstance(ap_breakdown, dict):
        ap_danger = float(ap_breakdown.get("danger_zone_signal", 0.0) or 0.0)
        if ap_danger > 0.3:
            signals.append(ap_danger * 0.6)

    # FI-5 danger peak
    da_breakdown = decisive_action.get("decisive_action_breakdown", {})
    if isinstance(da_breakdown, dict):
        da_danger = float(da_breakdown.get("danger_peak_signal", 0.0) or 0.0)
        if da_danger > 0.3:
            signals.append(da_danger * 0.7)

    # Direct danger zone computation for late window
    if ball_positions:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
        if not overlapping:
            overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]

        if overlapping:
            # Focus on last 50%
            split = max(1, len(overlapping) // 2)
            late = overlapping[split:]
            late_danger_scores = []
            for p in late:
                x, y = float(p.get("x", 0.0)), float(p.get("y", 0.0))
                nx = x / 1920.0 if x > 1.0 else x
                ny = y / 1080.0 if y > 1.0 else y
                if x > 1.0 and y > 1.0:
                    if 400 <= x <= 1500 and 350 <= y <= 800:
                        late_danger_scores.append(0.9 if (700 <= x <= 1200 and 500 <= y <= 750) else 0.5)
                    elif 200 <= x <= 1700 and 300 <= y <= 900:
                        late_danger_scores.append(0.25)
                    else:
                        late_danger_scores.append(0.05)
                else:
                    if 0.20 <= nx <= 0.80 and 0.30 <= ny <= 0.75:
                        late_danger_scores.append(0.9 if (0.35 <= nx <= 0.65 and 0.45 <= ny <= 0.70) else 0.5)
                    elif 0.10 <= nx <= 0.90 and 0.25 <= ny <= 0.85:
                        late_danger_scores.append(0.25)
                    else:
                        late_danger_scores.append(0.05)
            if late_danger_scores:
                signals.append(max(late_danger_scores))

    return _clamp(max(signals)) if signals else 0.0


def _compute_delivery_shape_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float, event_end: float,
    ap_score: float, da_score: float,
    terminal_speed_commit: float,
    config: PipelineConfig,
) -> float:
    """Measures whether movement shape looks like delivery/final-ball rather
    than direct terminal strike.

    Rewards: sustained directional travel into dangerous zone, moderate-to-strong
    movement arc without abrupt terminal collapse.
    Helps identify: cross-like, cutback/final-pass actions.
    """
    signals: list[float] = []

    # Delivery shape: moderate terminal speed (not too fast for a strike)
    # but still strong attacking + decisive support
    if 0.2 <= terminal_speed_commit <= 0.6:
        signals.append(0.4)

    # Attacking + decisive support together
    if ap_score >= 0.50 and da_score >= 0.40:
        signals.append(0.5)

    # Sustained travel without abrupt speed collapse
    if ball_positions and len(ball_positions) >= 4:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
        if not overlapping:
            overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]

        if len(overlapping) >= 4:
            overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))
            speeds = []
            for i in range(1, len(overlapping)):
                dx = float(overlapping[i].get("x", 0.0)) - float(overlapping[i-1].get("x", 0.0))
                dy = float(overlapping[i].get("y", 0.0)) - float(overlapping[i-1].get("y", 0.0))
                speeds.append(math.sqrt(dx*dx + dy*dy))

            if speeds:
                avg_speed = sum(speeds) / len(speeds)
                speed_std = math.sqrt(sum((s - avg_speed)**2 for s in speeds) / len(speeds)) if len(speeds) > 1 else 0.0
                # Delivery = consistent speed, not abrupt changes
                if avg_speed > 5.0 and speed_std < avg_speed * 0.6:
                    signals.append(0.4)

    return _clamp(max(signals)) if signals else 0.0


def _compute_terminal_reaction_confirmation_signal(
    *,
    km_breakdown: dict[str, Any],
    da_breakdown: dict[str, Any],
    event_end: float,
    replay_markers: list[dict[str, Any]],
    audio_signal: list[float],
    audio_sample_rate: float,
    event: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures whether audio/replay/reaction confirms something terminal happened."""
    signals: list[float] = []

    # FI-3 reaction
    km_reaction = float(km_breakdown.get("reaction_signal", 0.0) or 0.0)
    if km_reaction > 0.3:
        signals.append(km_reaction * 0.6)

    # FI-5 reaction confirmation
    da_reaction = float(da_breakdown.get("reaction_confirmation_signal", 0.0) or 0.0)
    if da_reaction > 0.2:
        signals.append(da_reaction * 0.7)

    # FI-5 replay confirmation
    da_replay = float(da_breakdown.get("replay_confirmation_signal", 0.0) or 0.0)
    if da_replay > 0.2:
        signals.append(da_replay * 0.5)

    # Replay proximity
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 8.0:
            signals.append((1.0 - gap / 8.0) * 0.4)

    # Audio spike
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 1.5:
        signals.append(min(1.0, audio_spike / 4.0) * 0.5)

    return _clamp(max(signals)) if signals else 0.0


def _compute_scramble_resolution_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float, event_end: float,
    box_entry_or_danger_peak: float,
    terminal_reaction_confirmation: float,
    terminal_direction_commit: float,
    da_score: float,
    config: PipelineConfig,
) -> float:
    """Measures whether ending looks like messy but real box resolution.

    Reward: high danger zone, moderate/high reaction, lower direction cleanliness,
    weaker continuity but still strong decisive support, short noisy late movement.
    """
    signals: list[float] = []

    # Scramble needs: high danger + reaction + messy direction + decisive support
    if box_entry_or_danger_peak >= 0.4 and terminal_reaction_confirmation >= 0.2:
        if da_score >= 0.40:
            # Messy direction acceptable for scramble
            direction_score = terminal_direction_commit
            if direction_score < 0.4:
                # Messy but decisive = scramble
                signals.append(0.5 + (1.0 - direction_score) * 0.3)
            elif direction_score >= 0.4:
                signals.append(0.3)

    # Short, noisy late movement near danger area
    if box_entry_or_danger_peak >= 0.5 and da_score >= 0.30:
        signals.append(0.35)

    return _clamp(max(signals)) if signals else 0.0


def _compute_attack_to_resolution_alignment_signal(
    *,
    ap_score: float,
    km_score: float,
    da_score: float,
    config: PipelineConfig,
) -> float:
    """Measures whether FI-3, FI-4, and FI-5 strongly agree:
    attack existed, decisive action likely, key moment evidence exists.
    """
    signals: list[float] = []

    # All three layers must show evidence
    if ap_score >= 0.50 and da_score >= 0.40 and km_score >= 0.30:
        alignment = (ap_score + da_score + km_score) / 3.0
        signals.append(alignment)

    # At minimum: attack + decisive
    if ap_score >= 0.55 and da_score >= 0.50:
        signals.append((ap_score + da_score) / 2.0 * 0.7)

    # Key moment + decisive
    if km_score >= 0.50 and da_score >= 0.50:
        signals.append((km_score + da_score) / 2.0 * 0.6)

    return _clamp(max(signals)) if signals else 0.0


# ---------------------------------------------------------------------------
# Label affinities
# ---------------------------------------------------------------------------


def _shot_like_affinity(
    *, terminal_speed_commit, box_entry_or_danger_peak,
    attack_to_resolution_alignment, terminal_reaction_confirmation,
) -> float:
    """Strong terminal speed + strong danger + strong alignment + decent reaction."""
    if terminal_speed_commit < 0.3 or attack_to_resolution_alignment < 0.3:
        return 0.0
    return _clamp(
        0.35 * terminal_speed_commit +
        0.25 * box_entry_or_danger_peak +
        0.25 * attack_to_resolution_alignment +
        0.15 * terminal_reaction_confirmation
    )


def _cross_like_affinity(
    *, delivery_shape, box_entry_or_danger_peak,
    attack_to_resolution_alignment, terminal_speed_commit,
) -> float:
    """Strong delivery shape + moderate danger + good alignment + less strike-like speed."""
    if delivery_shape < 0.3 or attack_to_resolution_alignment < 0.25:
        return 0.0
    # Penalize if speed is too strike-like
    speed_penalty = max(0.0, (terminal_speed_commit - 0.6) * 0.5)
    return _clamp(
        0.35 * delivery_shape +
        0.20 * box_entry_or_danger_peak +
        0.25 * attack_to_resolution_alignment +
        0.20 * terminal_speed_commit - speed_penalty
    )


def _cutback_like_affinity(
    *, delivery_shape, box_entry_or_danger_peak,
    attack_to_resolution_alignment, terminal_reaction_confirmation,
) -> float:
    """Delivery shape + strong danger-zone arrival late + strong alignment + moderate reaction."""
    if delivery_shape < 0.25 or box_entry_or_danger_peak < 0.3:
        return 0.0
    return _clamp(
        0.30 * delivery_shape +
        0.25 * box_entry_or_danger_peak +
        0.25 * attack_to_resolution_alignment +
        0.20 * terminal_reaction_confirmation
    )


def _scramble_like_affinity(
    *, scramble_resolution, box_entry_or_danger_peak,
    terminal_reaction_confirmation, terminal_direction_commit, da_score,
) -> float:
    """Strong scramble resolution + high danger + reaction + messy direction ok + decisive support."""
    if scramble_resolution < 0.3 or da_score < 0.30:
        return 0.0
    return _clamp(
        0.30 * scramble_resolution +
        0.25 * box_entry_or_danger_peak +
        0.20 * terminal_reaction_confirmation +
        0.15 * max(0.0, 1.0 - terminal_direction_commit) +
        0.10 * da_score
    )


def _clearance_like_affinity(
    *, attack_to_resolution_alignment, terminal_speed_commit,
    box_entry_or_danger_peak, terminal_reaction_confirmation,
) -> float:
    """Terminal speed/direction exists but attack alignment is weak/mixed,
    danger/context/reaction does not support real positive attacking resolution."""
    # Clearance activates when there's some terminal movement but poor attack alignment
    if attack_to_resolution_alignment >= 0.5:
        return 0.0  # Strong alignment = not clearance

    # Some terminal movement but weak context
    if terminal_speed_commit >= 0.2:
        # Weak attack context/reaction = likely clearance/deflection
        context_weakness = max(0.0, 1.0 - attack_to_resolution_alignment)
        return _clamp(
            0.30 * terminal_speed_commit +
            0.30 * context_weakness +
            0.20 * max(0.0, 1.0 - terminal_reaction_confirmation) +
            0.20 * max(0.0, 1.0 - box_entry_or_danger_peak)
        )
    return 0.0


# ---------------------------------------------------------------------------
# Status impact
# ---------------------------------------------------------------------------


def _compute_terminal_status_impact(
    *,
    terminal_outcome_score: float,
    terminal_outcome_label: str,
    original_event_score: float,
    config: PipelineConfig,
) -> str:
    positive_labels = {
        "likely_shot_like_action", "likely_cross_like_delivery",
        "likely_cutback_or_final_pass", "likely_scramble_or_loose_box_resolution",
    }
    negative_labels = {
        "likely_clearance_or_deflection", "unresolved_or_ambiguous",
    }

    if terminal_outcome_label in positive_labels and terminal_outcome_score >= config.clear_terminal_outcome_threshold:
        return "boosted"
    elif terminal_outcome_label in positive_labels and terminal_outcome_score >= config.possible_terminal_outcome_threshold:
        return "boosted"
    elif terminal_outcome_label == "unresolved_or_ambiguous":
        if original_event_score < config.possible_terminal_outcome_threshold:
            return "already_below"
        return "ranked_lower"
    elif terminal_outcome_label == "likely_clearance_or_deflection":
        return "ranked_lower"
    else:
        return "unchanged"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------


def _build_terminal_outcome_rationale(
    *,
    event_id: str, event_type: str,
    terminal_outcome_score: float, terminal_outcome_label: str,
    shot_affinity: float, cross_affinity: float, cutback_affinity: float,
    scramble_affinity: float, clearance_affinity: float,
    total_penalty: float, ball_context_label: str,
) -> str:
    parts: list[str] = []
    parts.append(
        f"Event {event_id} ({event_type}): "
        f"terminal_outcome_score={terminal_outcome_score:.3f}, "
        f"label={terminal_outcome_label}"
    )

    # Top affinities
    affs = [
        ("shot_like", shot_affinity), ("cross_like", cross_affinity),
        ("cutback_like", cutback_affinity), ("scramble_like", scramble_affinity),
        ("clearance_like", clearance_affinity),
    ]
    top = sorted(affs, key=lambda x: -x[1])[:2]
    top_str = ", ".join(f"{n}={v:.3f}" for n, v in top)
    parts.append(f"Top affinities: {top_str}")

    if total_penalty > 0.01:
        parts.append(f"Penalties applied: {total_penalty:.3f}")

    parts.append(f"Ball context: {ball_context_label}")

    if terminal_outcome_label in ("likely_shot_like_action", "likely_cross_like_delivery",
                                   "likely_cutback_or_final_pass", "likely_scramble_or_loose_box_resolution"):
        parts.append(
            "Note: This is heuristic resolution typing, not true shot/pass/cross "
            "recognition, xG, or semantic football understanding."
        )
    elif terminal_outcome_label == "unresolved_or_ambiguous":
        parts.append(
            "Note: Low score means available heuristic signals did not indicate "
            "a clear terminal football action."
        )

    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Disabled batch result
# ---------------------------------------------------------------------------


def _disabled_batch_result(events: list[dict[str, Any]]) -> dict[str, Any]:
    results = []
    for e in events:
        eid = str(e.get("event_id", ""))
        etype = str(e.get("event_type", ""))
        orig = float(e.get("final_score", 0.0) or 0.0)
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "event_type": etype, "original_event_score": round(orig, 4),
            "terminal_outcome_score": 0.0, "terminal_outcome_label": "unresolved_or_ambiguous",
            "status_impact": "unchanged",
            "terminal_outcome_signal_breakdown": {
                "terminal_speed_commit_signal": 0.0, "terminal_direction_commit_signal": 0.0,
                "box_entry_or_danger_peak_signal": 0.0, "delivery_shape_signal": 0.0,
                "terminal_reaction_confirmation_signal": 0.0, "scramble_resolution_signal": 0.0,
                "attack_to_resolution_alignment_signal": 0.0,
                "shot_like_affinity": 0.0, "cross_like_affinity": 0.0,
                "cutback_like_affinity": 0.0, "scramble_like_affinity": 0.0,
                "clearance_like_affinity": 0.0,
                "missing_ball_penalty": 0.0, "low_attack_context_penalty": 0.0,
                "low_resolution_penalty": 0.0, "chaotic_non_terminal_penalty": 0.0,
            },
            "terminal_outcome_penalty_breakdown": {
                "missing_ball_penalty": 0.0, "low_attack_context_penalty": 0.0,
                "low_resolution_penalty": 0.0, "chaotic_non_terminal_penalty": 0.0,
            },
            "terminal_outcome_rationale": (
                f"Event {eid} ({etype}): terminal outcome typing is "
                f"disabled (terminal_outcome_typing_enabled=False). All signals 0.0."
            ),
        })

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "likely_shot_like_action_count": 0, "likely_cross_like_delivery_count": 0,
            "likely_cutback_or_final_pass_count": 0,
            "likely_scramble_or_loose_box_resolution_count": 0,
            "likely_clearance_or_deflection_count": 0,
            "unresolved_or_ambiguous_count": len(results),
            "avg_terminal_outcome_score": 0.0, "max_terminal_outcome_score": 0.0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0,
        },
        "config_used": {
            "terminal_outcome_typing_enabled": False,
            "clear_terminal_outcome_threshold": 0.0,
            "likely_terminal_outcome_threshold": 0.0,
            "possible_terminal_outcome_threshold": 0.0,
        },
        "blockers": [{"reason": "terminal_outcome_typing_disabled"}],
    }


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))
