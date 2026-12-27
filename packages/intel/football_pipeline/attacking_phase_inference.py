"""
Attacking Phase + Danger State Inference — Batch FI-4

Answers: "Was this sequence actually part of a meaningful attacking phase?"

Infers per event and per candidate whether the ball movement, broadcast-space
positioning, and reaction evidence point to a real attacking progression
versus harmless possession or non-attacking movement.

Uses 7 sub-signals (all deterministic, no ML):
  - forward_progress_signal
  - danger_zone_signal
  - attack_continuity_signal
  - transition_signal
  - pressure_signal
  - ball_control_proxy_signal
  - reaction_support_signal

Classification labels:
  clear_attacking_phase, developing_attack, transition_attack,
  low_danger_possession, non_attacking_or_unclear
"""
from __future__ import annotations

import math
from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def infer_attacking_phase_for_event(
    event: dict[str, Any],
    *,
    ball_context: dict[str, Any] | None = None,
    key_moment: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Infer attacking phase for a single event window.

    Parameters
    ----------
    event : dict
        Event dict with at least: event_id, event_type, final_score,
        start_sec / end_sec (or window_start_sec / window_end_sec).
    ball_context : dict, optional
        FI-1 ball context (ball_positions, ball_context sub-dict).
    key_moment : dict, optional
        FI-3 key moment result for this event.
    config : PipelineConfig, optional
    payoff_events : list, optional
        Payoff events for proximity signals.
    replay_markers : list, optional
        Replay segment markers.
    audio_signal : list, optional
        Audio intensity envelope.
    audio_sample_rate : float
        Samples per second for audio_signal.

    Returns
    -------
    dict
        attacking_phase_score, label, all 7 signals, 3 penalties,
        status_impact, rationale, original_event_score.
    """
    if config is None:
        config = PipelineConfig()
    if ball_context is None:
        ball_context = {}
    if key_moment is None:
        key_moment = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.attacking_phase_inference_enabled:
        return _disabled_result(event)

    # ── Extract event info ────────────────────────────────────────────
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    event_duration = max(end_sec - start_sec, 0.001)
    event_mid = (start_sec + end_sec) / 2.0

    original_event_score = float(event.get("final_score", 0.0) or 0.0)

    # ── Ball data ─────────────────────────────────────────────────────
    ball_positions = ball_context.get("ball_positions", [])
    ball_context_label = str(
        ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear")
    )
    ball_coverage = float(ball_context.get("ball_context", ball_context).get("coverage_ratio", 0.0) or 0.0)
    ball_motion_intensity = float(ball_context.get("ball_context", ball_context).get("ball_motion_intensity", 0.0) or 0.0)
    ball_direction_consistency = float(
        ball_context.get("ball_context", ball_context).get("ball_motion_direction_consistency", 0.0) or 0.0
    )

    # ── FI-3 key moment data ──────────────────────────────────────────
    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)
    km_label = str(key_moment.get("key_moment_label", "not_key_moment"))
    km_breakdown = key_moment.get("score_breakdown", {})
    if not isinstance(km_breakdown, dict):
        km_breakdown = {}

    # ── Compute 7 sub-signals ─────────────────────────────────────────
    forward_progress_signal = _compute_forward_progress_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        ball_motion_intensity=ball_motion_intensity,
        ball_direction_consistency=ball_direction_consistency,
        event=event,
        config=config,
    )

    danger_zone_signal = _compute_danger_zone_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        config=config,
    )

    attack_continuity_signal = _compute_attack_continuity_signal(
        event=event,
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        ball_coverage=ball_coverage,
        config=config,
    )

    transition_signal = _compute_transition_signal(
        event=event,
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        event_mid=event_mid,
        payoff_events=payoff_events,
        config=config,
    )

    pressure_signal = _compute_pressure_signal(
        km_score=km_score,
        km_label=km_label,
        event_mid=event_mid,
        event_end=end_sec,
        replay_markers=replay_markers,
        danger_zone_signal=danger_zone_signal,
        event=event,
        config=config,
    )

    ball_control_proxy_signal = _compute_ball_control_proxy_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        ball_coverage=ball_coverage,
        ball_context_label=ball_context_label,
        ball_direction_consistency=ball_direction_consistency,
        config=config,
    )

    reaction_support_signal = _compute_reaction_support_signal(
        event_mid=event_mid,
        event_end=end_sec,
        replay_markers=replay_markers,
        audio_signal=audio_signal,
        audio_sample_rate=audio_sample_rate,
        km_breakdown=km_breakdown,
        config=config,
    )

    # ── Combine + penalties ───────────────────────────────────────────
    attacking_phase_score, score_breakdown = _compute_attacking_phase_score(
        forward_progress_signal=forward_progress_signal,
        danger_zone_signal=danger_zone_signal,
        attack_continuity_signal=attack_continuity_signal,
        transition_signal=transition_signal,
        pressure_signal=pressure_signal,
        ball_control_proxy_signal=ball_control_proxy_signal,
        reaction_support_signal=reaction_support_signal,
        ball_context_label=ball_context_label,
        danger_zone_signal_raw=danger_zone_signal,
        transition_signal_raw=transition_signal,
        forward_progress_signal_raw=forward_progress_signal,
        event_type=event_type,
        event=event,
        config=config,
    )

    # ── Classify ──────────────────────────────────────────────────────
    attacking_phase_label = _classify_attacking_phase(
        score=attacking_phase_score,
        transition_signal=transition_signal,
        config=config,
    )

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_attacking_phase_rationale(
        event_id=event_id,
        event_type=event_type,
        attacking_phase_score=attacking_phase_score,
        attacking_phase_label=attacking_phase_label,
        score_breakdown=score_breakdown,
        ball_context_label=ball_context_label,
    )

    # ── Status impact ─────────────────────────────────────────────────
    status_impact = _compute_attacking_status_impact(
        attacking_phase_score=attacking_phase_score,
        attacking_phase_label=attacking_phase_label,
        original_event_score=original_event_score,
        config=config,
    )

    return {
        "event_id": event_id,
        "candidate_key": candidate_key,
        "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "attacking_phase_score": round(attacking_phase_score, 4),
        "forward_progress_signal": round(forward_progress_signal, 4),
        "danger_zone_signal": round(danger_zone_signal, 4),
        "attack_continuity_signal": round(attack_continuity_signal, 4),
        "transition_signal": round(transition_signal, 4),
        "pressure_signal": round(pressure_signal, 4),
        "ball_control_proxy_signal": round(ball_control_proxy_signal, 4),
        "reaction_support_signal": round(reaction_support_signal, 4),
        "missing_ball_penalty": score_breakdown["missing_ball_penalty"],
        "low_danger_penalty": score_breakdown["low_danger_penalty"],
        "erratic_attack_penalty": score_breakdown["erratic_attack_penalty"],
        "attacking_phase_label": attacking_phase_label,
        "attacking_phase_status_impact": status_impact,
        "attacking_phase_rationale": rationale,
    }


def infer_attacking_phase_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Run attacking phase inference for a batch of events.

    Parameters
    ----------
    events : list[dict]
        Event dicts.
    ball_context_summary : dict, optional
        FI-1 ball event context summary (event_contexts list).
    key_moment_summary : dict, optional
        FI-3 key moment detection summary (events list).
    config : PipelineConfig, optional
    payoff_events : list, optional
    replay_markers : list, optional
    audio_signal : list, optional
    audio_sample_rate : float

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
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    if not config.attacking_phase_inference_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}

        result = infer_attacking_phase_for_event(
            event=event,
            ball_context=bc,
            key_moment=km,
            config=config,
            payoff_events=payoff_events,
            replay_markers=replay_markers,
            audio_signal=audio_signal,
            audio_sample_rate=audio_sample_rate,
        )
        results.append(result)

    # ── Aggregate ─────────────────────────────────────────────────────
    clear_count = sum(1 for r in results if r["attacking_phase_label"] == "clear_attacking_phase")
    developing_count = sum(1 for r in results if r["attacking_phase_label"] == "developing_attack")
    transition_count = sum(1 for r in results if r["attacking_phase_label"] == "transition_attack")
    low_danger_count = sum(1 for r in results if r["attacking_phase_label"] == "low_danger_possession")
    non_count = sum(1 for r in results if r["attacking_phase_label"] == "non_attacking_or_unclear")

    scores = [r["attacking_phase_score"] for r in results]
    avg_score = sum(scores) / len(scores) if scores else 0.0
    max_score = max(scores) if scores else 0.0

    boosted = sum(1 for r in results if r["attacking_phase_status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["attacking_phase_status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["attacking_phase_status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["attacking_phase_status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "clear_attacking_phase_count": clear_count,
            "developing_attack_count": developing_count,
            "transition_attack_count": transition_count,
            "low_danger_possession_count": low_danger_count,
            "non_attacking_or_unclear_count": non_count,
            "avg_attacking_phase_score": round(avg_score, 4),
            "max_attacking_phase_score": round(max_score, 4),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "attacking_phase_inference_enabled": config.attacking_phase_inference_enabled,
            "clear_attacking_phase_threshold": config.clear_attacking_phase_threshold,
            "developing_attack_threshold": config.developing_attack_threshold,
            "transition_attack_threshold": config.transition_attack_threshold,
            "low_danger_possession_threshold": config.low_danger_possession_threshold,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Sub-signal computations
# ---------------------------------------------------------------------------


def _compute_forward_progress_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    ball_motion_intensity: float,
    ball_direction_consistency: float,
    event: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measure whether ball movement is progressing in one consistent
    attacking direction.

    Sustained forward-like movement = high.
    Jittery / sideways / inconsistent = low.
    """
    if not ball_positions:
        # Fallback: use ball_motion_intensity and direction_consistency
        if ball_motion_intensity > 0 and ball_direction_consistency > 0:
            return _clamp(0.6 * ball_motion_intensity + 0.4 * ball_direction_consistency)
        return 0.0

    fps = max(config.sample_fps, 1.0)
    start_frame = event_start * fps
    end_frame = event_end * fps

    overlapping = [
        p for p in ball_positions
        if start_frame <= p.get("frame_idx", 0) <= end_frame
    ]
    if len(overlapping) < 2:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if len(overlapping) < 2:
        return 0.0

    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Compute displacement vectors
    total_dx = 0.0
    total_dy = 0.0
    total_dist = 0.0
    for i in range(1, len(overlapping)):
        dx = float(overlapping[i].get("x", 0.0)) - float(overlapping[i - 1].get("x", 0.0))
        dy = float(overlapping[i].get("y", 0.0)) - float(overlapping[i - 1].get("y", 0.0))
        dist = math.sqrt(dx * dx + dy * dy)
        total_dx += dx
        total_dy += dy
        total_dist += dist

    if total_dist < 1.0:
        return 0.0

    # Net displacement / total path = straightness ratio [0,1]
    net_disp = math.sqrt(total_dx * total_dx + total_dy * total_dy)
    straightness = min(1.0, net_disp / total_dist)

    # Also consider: does direction stay consistent?
    # Count direction reversals
    reversals = 0
    for i in range(2, len(overlapping)):
        dx_prev = float(overlapping[i - 1].get("x", 0.0)) - float(overlapping[i - 2].get("x", 0.0))
        dx_curr = float(overlapping[i].get("x", 0.0)) - float(overlapping[i - 1].get("x", 0.0))
        if dx_prev * dx_curr < 0:
            reversals += 1

    reversal_penalty = min(0.5, reversals * 0.15)

    # Combine straightness with direction consistency
    direction_factor = ball_direction_consistency if ball_direction_consistency > 0 else 0.5
    signal = straightness * direction_factor - reversal_penalty

    return _clamp(signal)


def _compute_danger_zone_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    config: PipelineConfig,
) -> float:
    """Measure whether ball presence occurs in visually dangerous broadcast
    regions (lower final-third / box-adjacent screen zones).

    Uses broadcast proxy only — no pitch mapping.
    Central dangerous lanes > wide harmless zones.
    """
    if not ball_positions:
        return 0.0

    fps = max(config.sample_fps, 1.0)
    start_frame = event_start * fps
    end_frame = event_end * fps

    overlapping = [
        p for p in ball_positions
        if start_frame <= p.get("frame_idx", 0) <= end_frame
    ]
    if not overlapping:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if not overlapping:
        return 0.0

    # In typical 1920x1080 broadcast:
    # Dangerous zones: lower-central area (penalty box region on screen)
    #   x in [400, 1500] (central lanes, not extreme wide)
    #   y in [350, 800] (lower half, not sky/stands)
    # Most dangerous: very center-low [700-1200, 500-750]
    danger_scores: list[float] = []
    for p in overlapping:
        x = float(p.get("x", 0.0))
        y = float(p.get("y", 0.0))

        # Normalize if pixel values
        nx = x / 1920.0 if x > 1.0 else x
        ny = y / 1080.0 if y > 1.0 else y

        if x > 1.0 and y > 1.0:
            # Pixel coordinates — danger zone
            if 400 <= x <= 1500 and 350 <= y <= 800:
                # Central dangerous
                if 700 <= x <= 1200 and 500 <= y <= 750:
                    danger_scores.append(0.9)
                else:
                    danger_scores.append(0.5)
            elif 200 <= x <= 1700 and 300 <= y <= 900:
                # Wide but still in attacking third
                danger_scores.append(0.25)
            else:
                # Sky / stands / non-dangerous
                danger_scores.append(0.05)
        else:
            # Normalized [0,1]
            if 0.20 <= nx <= 0.80 and 0.30 <= ny <= 0.75:
                if 0.35 <= nx <= 0.65 and 0.45 <= ny <= 0.70:
                    danger_scores.append(0.9)
                else:
                    danger_scores.append(0.5)
            elif 0.10 <= nx <= 0.90 and 0.25 <= ny <= 0.85:
                danger_scores.append(0.25)
            else:
                danger_scores.append(0.05)

    if not danger_scores:
        return 0.0

    return _clamp(sum(danger_scores) / len(danger_scores))


def _compute_attack_continuity_signal(
    *,
    event: dict[str, Any],
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    ball_coverage: float,
    config: PipelineConfig,
) -> float:
    """Measure whether the event feels like a continuous attack phase rather
    than isolated motion.

    Uses: FI-3 buildup shape, sustained motion, ball presence continuity.
    """
    signals: list[float] = []

    # Signal 1: FI-3 buildup shape signal (if available in score_breakdown)
    score_breakdown = event.get("score_breakdown", event.get("event_structure", {}))
    if isinstance(score_breakdown, dict):
        buildup = float(score_breakdown.get("buildup_shape_signal", 0.0) or 0.0)
        if buildup > 0:
            signals.append(buildup * 0.7)
        pre_payoff = float(score_breakdown.get("pre_payoff_coherence", 0.0) or 0.0)
        if pre_payoff > 0:
            signals.append(pre_payoff * 0.6)

    # Signal 2: ball coverage across the window
    if ball_coverage > 0.3:
        signals.append(ball_coverage * 0.5)

    # Signal 3: event type is build-up or dribble (inherently continuous)
    event_type = str(event.get("event_type", "")).lower()
    if event_type in ("build_up_candidate", "build_up_sequence"):
        signals.append(0.5)
    elif event_type in ("dribble_sequence_candidate", "dribble_candidate"):
        signals.append(0.4)

    # Signal 4: sustained motion intensity
    motion = float(score_breakdown.get("motion", score_breakdown.get("motion_intensity", 0.0)) or 0.0)
    if motion > 0.3:
        signals.append(min(1.0, motion * 0.6))

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_transition_signal(
    *,
    event: dict[str, Any],
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    event_mid: float,
    payoff_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Measure whether there is a sharp rise from low structure into attack-like
    progression. Catches counter-like or breakaway-like moments.

    Uses: increase in motion, rising ball speed, payoff proximity,
    sudden directional commitment.
    """
    signals: list[float] = []

    # Signal 1: ball speed increase in the window
    if ball_positions and len(ball_positions) >= 3:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps

        overlapping = [
            p for p in ball_positions
            if start_frame <= p.get("frame_idx", 0) <= end_frame
        ]
        if len(overlapping) >= 3:
            overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

            # Compare first-half speed vs second-half speed
            mid_idx = len(overlapping) // 2
            first_half = overlapping[:mid_idx]
            second_half = overlapping[mid_idx:]

            first_speeds = []
            for i in range(1, len(first_half)):
                dx = float(first_half[i].get("x", 0.0)) - float(first_half[i - 1].get("x", 0.0))
                dy = float(first_half[i].get("y", 0.0)) - float(first_half[i - 1].get("y", 0.0))
                first_speeds.append(math.sqrt(dx * dx + dy * dy))

            second_speeds = []
            for i in range(1, len(second_half)):
                dx = float(second_half[i].get("x", 0.0)) - float(second_half[i - 1].get("x", 0.0))
                dy = float(second_half[i].get("y", 0.0)) - float(second_half[i - 1].get("y", 0.0))
                second_speeds.append(math.sqrt(dx * dx + dy * dy))

            avg_first = sum(first_speeds) / len(first_speeds) if first_speeds else 0.0
            avg_second = sum(second_speeds) / len(second_speeds) if second_speeds else 0.0

            if avg_first > 0 and avg_second > avg_first:
                speed_increase = (avg_second - avg_first) / avg_first
                signals.append(min(1.0, speed_increase / 2.0))

    # Signal 2: payoff proximity (transitions often lead to payoff)
    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        gap = pe_start - event_mid
        if 2.0 <= gap <= 12.0:
            proximity = 1.0 - ((gap - 2.0) / 10.0)
            signals.append(proximity * 0.6)

    # Signal 3: event type suggests transition
    event_type = str(event.get("event_type", "")).lower()
    if "transition" in event_type or "counter" in event_type:
        signals.append(0.7)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_pressure_signal(
    *,
    km_score: float,
    km_label: str,
    event_mid: float,
    event_end: float,
    replay_markers: list[dict[str, Any]],
    danger_zone_signal: float,
    event: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measure whether the event looks like pressure near a dangerous area.

    Uses: key moment score, reaction support, replay proximity,
    audio reaction, box proxy.
    """
    signals: list[float] = []

    # Signal 1: key moment score (higher = more pressure-like)
    if km_score > 0.3:
        signals.append(km_score * 0.7)

    # Signal 2: danger zone contribution
    if danger_zone_signal > 0.3:
        signals.append(danger_zone_signal * 0.5)

    # Signal 3: replay nearby (broadcast replays pressure moments)
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 8.0:
            proximity = 1.0 - (gap / 8.0)
            signals.append(proximity * 0.6)

    # Signal 4: audio spike in event
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 1.0:
        signals.append(min(1.0, audio_spike / 4.0) * 0.5)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_ball_control_proxy_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    ball_coverage: float,
    ball_context_label: str,
    ball_direction_consistency: float,
    config: PipelineConfig,
) -> float:
    """Proxy for 'the ball seems meaningfully under play control.'

    Not real possession — uses ball coverage, continuity, non-erratic motion.
    """
    signals: list[float] = []

    # Signal 1: ball coverage ratio
    if ball_coverage > 0.2:
        signals.append(ball_coverage * 0.6)

    # Signal 2: ball context label
    label_scores = {
        "strong_ball_presence": 0.85,
        "moderate_ball_presence": 0.55,
        "weak_ball_presence": 0.25,
        "ball_missing_or_unclear": 0.0,
    }
    signals.append(label_scores.get(ball_context_label, 0.0) * 0.5)

    # Signal 3: direction consistency (controlled = less erratic)
    if ball_direction_consistency > 0.3:
        signals.append(ball_direction_consistency * 0.4)

    # Signal 4: enough ball positions for continuity
    if ball_positions:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [
            p for p in ball_positions
            if start_frame <= p.get("frame_idx", 0) <= end_frame
        ]
        if len(overlapping) >= 3:
            signals.append(0.4)
        elif len(overlapping) >= 2:
            signals.append(0.2)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_reaction_support_signal(
    *,
    event_mid: float,
    event_end: float,
    replay_markers: list[dict[str, Any]],
    audio_signal: list[float],
    audio_sample_rate: float,
    km_breakdown: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measure whether broadcast reaction supports that this attack matters.

    Uses: FI-3 reaction signal, audio reaction, replay proximity.
    """
    signals: list[float] = []

    # Signal 1: FI-3 reaction signal (if passed through km_breakdown)
    km_reaction = float(km_breakdown.get("reaction_signal", 0.0) or 0.0)
    if km_reaction > 0:
        signals.append(km_reaction * 0.7)

    # Signal 2: replay proximity
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 10.0:
            proximity = 1.0 - (gap / 10.0)
            signals.append(proximity * 0.5)

    # Signal 3: audio reaction after event
    if audio_signal:
        start_idx = int(event_end * audio_sample_rate)
        end_idx = int((event_end + 5.0) * audio_sample_rate)
        end_idx = min(end_idx, len(audio_signal))
        if start_idx < end_idx and start_idx >= 0:
            post = audio_signal[start_idx:end_idx]
            if post:
                peak = max(abs(s) for s in post)
                signals.append(min(1.0, peak / 1.5) * 0.5)

    if not signals:
        return 0.0

    return _clamp(max(signals))


# ---------------------------------------------------------------------------
# Score combination
# ---------------------------------------------------------------------------


def _compute_attacking_phase_score(
    *,
    forward_progress_signal: float,
    danger_zone_signal: float,
    attack_continuity_signal: float,
    transition_signal: float,
    pressure_signal: float,
    ball_control_proxy_signal: float,
    reaction_support_signal: float,
    ball_context_label: str,
    danger_zone_signal_raw: float,
    transition_signal_raw: float,
    forward_progress_signal_raw: float,
    event_type: str,
    event: dict[str, Any],
    config: PipelineConfig,
) -> tuple[float, dict[str, float]]:
    """Compute weighted attacking phase score with penalties."""
    # Positive weighted combination
    raw = (
        config.attacking_forward_progress_weight * forward_progress_signal +
        config.attacking_danger_zone_weight * danger_zone_signal +
        config.attacking_continuity_weight * attack_continuity_signal +
        config.attacking_transition_weight * transition_signal +
        config.attacking_pressure_weight * pressure_signal +
        config.attacking_ball_control_weight * ball_control_proxy_signal +
        config.attacking_reaction_support_weight * reaction_support_signal
    )

    # ── Penalties ─────────────────────────────────────────────────────
    missing_ball_penalty = 0.0
    if ball_context_label == "ball_missing_or_unclear":
        missing_ball_penalty = config.attacking_missing_ball_penalty_max

    low_danger_penalty = 0.0
    if danger_zone_signal_raw < 0.20:
        deficit = 0.20 - danger_zone_signal_raw
        low_danger_penalty = config.attacking_low_danger_penalty_max * (deficit / 0.20)

    erratic_attack_penalty = 0.0
    # Erratic attack: high forward_progress_raw but very low continuity
    # means the ball moved a lot but in a chaotic, non-attacking way
    if forward_progress_signal_raw > 0.5 and attack_continuity_signal < 0.2:
        erratic_attack_penalty = config.attacking_erratic_penalty_max * (
            1.0 - attack_continuity_signal / 0.2
        )

    final = _clamp(raw - missing_ball_penalty - low_danger_penalty - erratic_attack_penalty)

    breakdown = {
        "missing_ball_penalty": round(missing_ball_penalty, 4),
        "low_danger_penalty": round(low_danger_penalty, 4),
        "erratic_attack_penalty": round(erratic_attack_penalty, 4),
    }

    return final, breakdown


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _classify_attacking_phase(
    *,
    score: float,
    transition_signal: float,
    config: PipelineConfig,
) -> str:
    """Map score + transition signal to attacking phase label."""
    if score >= config.clear_attacking_phase_threshold:
        return "clear_attacking_phase"
    elif score >= config.developing_attack_threshold:
        return "developing_attack"
    elif score >= config.transition_attack_threshold and transition_signal >= 0.4:
        return "transition_attack"
    elif score >= config.low_danger_possession_threshold:
        return "low_danger_possession"
    else:
        return "non_attacking_or_unclear"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------


def _build_attacking_phase_rationale(
    *,
    event_id: str,
    event_type: str,
    attacking_phase_score: float,
    attacking_phase_label: str,
    score_breakdown: dict[str, Any],
    ball_context_label: str,
) -> str:
    """Build factual, non-hyped rationale."""
    parts: list[str] = []

    parts.append(
        f"Event {event_id} ({event_type}): "
        f"attacking_phase_score={attacking_phase_score:.3f}, "
        f"label={attacking_phase_label}"
    )

    # Penalties
    penalties = {k: v for k, v in score_breakdown.items() if v > 0.01}
    if penalties:
        pen_str = ", ".join(f"{k}={v:.3f}" for k, v in penalties.items())
        parts.append(f"Penalties: {pen_str}")

    # Ball context
    parts.append(f"Ball context: {ball_context_label}")

    # Honest limitation
    if attacking_phase_label == "clear_attacking_phase":
        parts.append(
            "Note: This is a heuristic attacking-state inference, "
            "not tactical understanding or pitch-calibrated danger modeling."
        )
    elif attacking_phase_label == "non_attacking_or_unclear":
        parts.append(
            "Note: Low score does not prove the event is unimportant; "
            "available heuristic signals did not indicate attacking progression."
        )

    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Status impact
# ---------------------------------------------------------------------------


def _compute_attacking_status_impact(
    *,
    attacking_phase_score: float,
    attacking_phase_label: str,
    original_event_score: float,
    config: PipelineConfig,
) -> str:
    """Compute attacking phase status impact."""
    if attacking_phase_label == "clear_attacking_phase":
        return "boosted"
    elif attacking_phase_label == "developing_attack":
        return "boosted"
    elif attacking_phase_label == "transition_attack":
        return "boosted"
    elif attacking_phase_label == "low_danger_possession":
        return "ranked_lower"
    else:
        if original_event_score < config.low_danger_possession_threshold:
            return "already_low"
        return "ranked_lower"


# ---------------------------------------------------------------------------
# Disabled / empty result helpers
# ---------------------------------------------------------------------------


def _disabled_result(event: dict[str, Any]) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("event_type") or "")
    original = float(event.get("final_score", 0.0) or 0.0)

    return {
        "event_id": event_id,
        "candidate_key": str(event.get("candidate_key", "")),
        "event_type": event_type,
        "original_event_score": round(original, 4),
        "attacking_phase_score": 0.0,
        "forward_progress_signal": 0.0,
        "danger_zone_signal": 0.0,
        "attack_continuity_signal": 0.0,
        "transition_signal": 0.0,
        "pressure_signal": 0.0,
        "ball_control_proxy_signal": 0.0,
        "reaction_support_signal": 0.0,
        "missing_ball_penalty": 0.0,
        "low_danger_penalty": 0.0,
        "erratic_attack_penalty": 0.0,
        "attacking_phase_label": "non_attacking_or_unclear",
        "attacking_phase_status_impact": "unchanged",
        "attacking_phase_rationale": (
            f"Event {event_id} ({event_type}): attacking phase inference is "
            f"disabled (attacking_phase_inference_enabled=False). "
            f"All signals set to 0.0."
        ),
    }


def _disabled_batch_result(events: list[dict[str, Any]]) -> dict[str, Any]:
    results = [_disabled_result(e) for e in events]
    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "clear_attacking_phase_count": 0,
            "developing_attack_count": 0,
            "transition_attack_count": 0,
            "low_danger_possession_count": 0,
            "non_attacking_or_unclear_count": len(results),
            "avg_attacking_phase_score": 0.0,
            "max_attacking_phase_score": 0.0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "attacking_phase_inference_enabled": False,
            "clear_attacking_phase_threshold": 0.0,
            "developing_attack_threshold": 0.0,
            "transition_attack_threshold": 0.0,
            "low_danger_possession_threshold": 0.0,
        },
        "blockers": [{"reason": "attacking_phase_inference_disabled"}],
    }


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))
