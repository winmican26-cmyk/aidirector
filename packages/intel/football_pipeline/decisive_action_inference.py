"""
Decisive Action / Final-Action Inference — Batch FI-5

Answers: "Did this attacking sequence likely culminate in a meaningful
final football action?"

Scores each event for likely decisive resolution using already-available
football-native proxies:
  - FI-1 ball truth
  - FI-2 ball-aware quality
  - FI-3 key-moment support
  - FI-4 attacking-phase support
  - replay/reaction/audio proxies
  - payoff proximity
  - ball speed burst / terminal movement shape
  - danger-zone occupancy
  - post-event reaction shape

This is NOT goal detection, xG, or semantic football understanding.
It is a final-action likelihood layer using broadcast-space and temporal
proxies.
"""
from __future__ import annotations

import math
from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def infer_decisive_action(
    event: dict[str, Any],
    *,
    ball_context: dict[str, Any] | None = None,
    key_moment: dict[str, Any] | None = None,
    attacking_phase: dict[str, Any] | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Score a single event for decisive-action likelihood.

    Parameters
    ----------
    event : dict
        Must contain: event_id, event_type, final_score,
        start_sec/end_sec (or window_start_sec/window_end_sec).
    ball_context : dict, optional
        FI-1 ball context with ball_positions and ball_context sub-dict.
    key_moment : dict, optional
        FI-3 key moment result for this event.
    attacking_phase : dict, optional
        FI-4 attacking phase result for this event.
    payoff_events : list, optional
        Payoff events for proximity.
    replay_markers : list, optional
        Replay segments detected in broadcast.
    audio_signal : list, optional
        Audio intensity envelope.
    audio_sample_rate : float
        Samples per second for audio_signal.
    config : PipelineConfig, optional

    Returns
    -------
    dict
        decisive_action_score, decisive_action_label, status_impact,
        decisive_action_breakdown, decisive_action_rationale,
        original_event_score, candidate_key.
    """
    if config is None:
        config = PipelineConfig()
    if ball_context is None:
        ball_context = {}
    if key_moment is None:
        key_moment = {}
    if attacking_phase is None:
        attacking_phase = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.decisive_action_inference_enabled:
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

    # ── FI-3 / FI-4 context ───────────────────────────────────────────
    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)
    km_breakdown = key_moment.get("score_breakdown", {})
    if not isinstance(km_breakdown, dict):
        km_breakdown = {}

    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)
    ap_label = str(attacking_phase.get("attacking_phase_label", "non_attacking_or_unclear"))

    # ── Compute 7 positive signals ────────────────────────────────────
    terminal_ball_speed_signal = _compute_terminal_ball_speed_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        event_duration=event_duration,
        config=config,
    )

    terminal_direction_change_signal = _compute_terminal_direction_change_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        config=config,
    )

    payoff_resolution_signal = _compute_payoff_resolution_signal(
        event_mid=event_mid,
        event_end=end_sec,
        payoff_events=payoff_events,
        km_breakdown=km_breakdown,
        config=config,
    )

    danger_peak_signal = _compute_danger_peak_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        event_duration=event_duration,
        config=config,
    )

    reaction_confirmation_signal = _compute_reaction_confirmation_signal(
        event_end=end_sec,
        audio_signal=audio_signal,
        audio_sample_rate=audio_sample_rate,
        event=event,
        km_breakdown=km_breakdown,
        config=config,
    )

    replay_confirmation_signal = _compute_replay_confirmation_signal(
        event_end=end_sec,
        replay_markers=replay_markers,
        config=config,
    )

    attack_resolution_signal = _compute_attack_resolution_signal(
        ap_score=ap_score,
        ap_label=ap_label,
        km_score=km_score,
        payoff_resolution_signal=payoff_resolution_signal,
        config=config,
    )

    ball_loss_after_resolution_signal = _compute_ball_loss_after_resolution_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        event_duration=event_duration,
        config=config,
    )

    # ── Combine + penalties ───────────────────────────────────────────
    decisive_action_score, breakdown = _compute_decisive_action_score(
        terminal_ball_speed_signal=terminal_ball_speed_signal,
        terminal_direction_change_signal=terminal_direction_change_signal,
        payoff_resolution_signal=payoff_resolution_signal,
        danger_peak_signal=danger_peak_signal,
        reaction_confirmation_signal=reaction_confirmation_signal,
        replay_confirmation_signal=replay_confirmation_signal,
        attack_resolution_signal=attack_resolution_signal,
        ball_loss_after_resolution_signal=ball_loss_after_resolution_signal,
        ball_context_label=ball_context_label,
        ap_score=ap_score,
        payoff_resolution_signal_raw=payoff_resolution_signal,
        replay_confirmation_signal_raw=replay_confirmation_signal,
        reaction_confirmation_signal_raw=reaction_confirmation_signal,
        event_type=event_type,
        config=config,
    )

    # ── Classify ──────────────────────────────────────────────────────
    decisive_action_label = _classify_decisive_action(
        score=decisive_action_score,
        config=config,
    )

    # ── Status impact ─────────────────────────────────────────────────
    status_impact = _compute_decisive_status_impact(
        decisive_action_score=decisive_action_score,
        decisive_action_label=decisive_action_label,
        original_event_score=original_event_score,
        config=config,
    )

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_decisive_action_rationale(
        event_id=event_id,
        event_type=event_type,
        decisive_action_score=decisive_action_score,
        decisive_action_label=decisive_action_label,
        breakdown=breakdown,
        ball_context_label=ball_context_label,
    )

    return {
        "event_id": event_id,
        "candidate_key": candidate_key,
        "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "decisive_action_score": round(decisive_action_score, 4),
        "decisive_action_label": decisive_action_label,
        "status_impact": status_impact,
        "decisive_action_breakdown": breakdown,
        "decisive_action_rationale": rationale,
    }


def infer_decisive_action_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Batch wrapper for decisive action inference.

    Parameters
    ----------
    events : list[dict]
    ball_context_summary : dict, optional
        FI-1 ball event context summary (event_contexts list).
    key_moment_summary : dict, optional
        FI-3 key moment summary (events list).
    attacking_phase_summary : dict, optional
        FI-4 attacking phase summary (events list).
    payoff_events : list, optional
    replay_markers : list, optional
    audio_signal : list, optional
    audio_sample_rate : float
    config : PipelineConfig, optional

    Returns
    -------
    dict
        events, summary, blockers.
    """
    if config is None:
        config = PipelineConfig()
    if ball_context_summary is None:
        ball_context_summary = {}
    if key_moment_summary is None:
        key_moment_summary = {}
    if attacking_phase_summary is None:
        attacking_phase_summary = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    if not config.decisive_action_inference_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}

        result = infer_decisive_action(
            event=event,
            ball_context=bc,
            key_moment=km,
            attacking_phase=ap,
            payoff_events=payoff_events,
            replay_markers=replay_markers,
            audio_signal=audio_signal,
            audio_sample_rate=audio_sample_rate,
            config=config,
        )
        results.append(result)

    # ── Aggregate stats ───────────────────────────────────────────────
    clear_count = sum(1 for r in results if r["decisive_action_label"] == "clear_decisive_action")
    likely_count = sum(1 for r in results if r["decisive_action_label"] == "likely_decisive_action")
    possible_count = sum(1 for r in results if r["decisive_action_label"] == "possible_decisive_action")
    attack_no_res_count = sum(1 for r in results if r["decisive_action_label"] == "attack_without_clear_resolution")
    non_count = sum(1 for r in results if r["decisive_action_label"] == "non_decisive_or_unclear")

    scores = [r["decisive_action_score"] for r in results]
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
            "clear_decisive_action_count": clear_count,
            "likely_decisive_action_count": likely_count,
            "possible_decisive_action_count": possible_count,
            "attack_without_clear_resolution_count": attack_no_res_count,
            "non_decisive_or_unclear_count": non_count,
            "avg_decisive_action_score": round(avg_score, 4),
            "max_decisive_action_score": round(max_score, 4),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "decisive_action_inference_enabled": config.decisive_action_inference_enabled,
            "clear_decisive_action_threshold": config.clear_decisive_action_threshold,
            "likely_decisive_action_threshold": config.likely_decisive_action_threshold,
            "possible_decisive_action_threshold": config.possible_decisive_action_threshold,
            "attack_without_clear_resolution_threshold": config.attack_without_clear_resolution_threshold,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Sub-signal computations
# ---------------------------------------------------------------------------


def _compute_terminal_ball_speed_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    event_duration: float,
    config: PipelineConfig,
) -> float:
    """Measures whether ball motion increases meaningfully near the end
    of the event window.

    Compares last 20-30% of tracked points to average of earlier points.
    Rewards burst, clamps to [0,1].

    Intent: shots, crosses, cut-backs, final passes often show stronger
    terminal speed than generic possession.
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
    if len(overlapping) < 4:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if len(overlapping) < 4:
        return 0.0

    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Split: last 30% vs earlier 70%
    split_idx = max(1, int(len(overlapping) * 0.7))
    early_points = overlapping[:split_idx]
    late_points = overlapping[split_idx:]

    # Compute speeds (step distances) for each segment
    def _avg_speed(points: list[dict]) -> float:
        if len(points) < 2:
            return 0.0
        speeds = []
        for i in range(1, len(points)):
            dx = float(points[i].get("x", 0.0)) - float(points[i - 1].get("x", 0.0))
            dy = float(points[i].get("y", 0.0)) - float(points[i - 1].get("y", 0.0))
            speeds.append(math.sqrt(dx * dx + dy * dy))
        return sum(speeds) / len(speeds) if speeds else 0.0

    early_speed = _avg_speed(early_points)
    late_speed = _avg_speed(late_points)

    if early_speed < 1.0:
        # Not enough baseline — use absolute late speed
        return _clamp(late_speed / 60.0)

    speed_ratio = late_speed / early_speed
    # ratio > 1 means acceleration; cap at 3x for normalization
    signal = min(1.0, (speed_ratio - 1.0) / 2.0)
    return _clamp(signal)


def _compute_terminal_direction_change_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    config: PipelineConfig,
) -> float:
    """Measures whether ball path changes in a way consistent with final
    action or directional resolution.

    Intent: meaningful resolution often shows a terminal directional
    commit (redirect, cut, strike, release). Penalizes pure erratic chaos.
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
    if len(overlapping) < 4:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if len(overlapping) < 4:
        return 0.0

    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Focus on last 40% of the window for terminal direction change
    split_idx = max(1, int(len(overlapping) * 0.6))
    terminal_points = overlapping[split_idx:]

    if len(terminal_points) < 3:
        return 0.0

    # Compute direction vectors in terminal segment
    vectors: list[tuple[float, float]] = []
    for i in range(1, len(terminal_points)):
        dx = float(terminal_points[i].get("x", 0.0)) - float(terminal_points[i - 1].get("x", 0.0))
        dy = float(terminal_points[i].get("y", 0.0)) - float(terminal_points[i - 1].get("y", 0.0))
        vectors.append((dx, dy))

    if len(vectors) < 2:
        return 0.0

    # Compute angular changes
    angle_changes: list[float] = []
    for i in range(1, len(vectors)):
        v0 = vectors[i - 1]
        v1 = vectors[i]
        mag0 = math.sqrt(v0[0] ** 2 + v0[1] ** 2)
        mag1 = math.sqrt(v1[0] ** 2 + v1[1] ** 2)
        if mag0 < 1.0 or mag1 < 1.0:
            continue
        dot = v0[0] * v1[0] + v0[1] * v1[1]
        cos_sim = dot / (mag0 * mag1)
        cos_sim = _clamp(cos_sim, -1.0, 1.0)
        angle = math.acos(cos_sim)
        angle_changes.append(angle / math.pi)

    if not angle_changes:
        return 0.0

    avg_angle = sum(angle_changes) / len(angle_changes)
    std_angle = math.sqrt(sum((a - avg_angle) ** 2 for a in angle_changes) / len(angle_changes)) if len(angle_changes) > 1 else 0.0

    # Reward controlled direction change (0.2-0.6 range), penalize erratic
    direction_score = avg_angle
    erratic_penalty = min(0.5, std_angle * 2.0)
    signal = max(0.0, direction_score - erratic_penalty)

    return _clamp(signal)


def _compute_payoff_resolution_signal(
    *,
    event_mid: float,
    event_end: float,
    payoff_events: list[dict[str, Any]],
    km_breakdown: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures proximity to known payoff proxies.

    One of the strongest signals. Uses FI-3 payoff_proximity_signal
    (if passed via km_breakdown), temporal proximity to payoff,
    and event structure escalation.
    """
    signals: list[float] = []

    # Signal 1: temporal proximity to payoff events
    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        pe_end = float(pe.get("end_sec", pe.get("window_end_sec", 0.0)))
        pe_mid = (pe_start + pe_end) / 2.0
        distance = abs(event_mid - pe_mid)

        if distance < 10.0:
            proximity = 1.0 - (distance / 10.0)
            signals.append(proximity)

    # Signal 2: FI-3 payoff proximity from breakdown
    km_payoff_prox = float(km_breakdown.get("payoff_proximity_signal", 0.0) or 0.0)
    if km_payoff_prox > 0.3:
        signals.append(km_payoff_prox)

    # Signal 3: event structure escalation near end
    # (e.g., reaction or shot-change signals in existing breakdowns)
    # Placeholder: check if event has reaction-like signals
    event_reaction = float(km_breakdown.get("reaction_signal", 0.0) or 0.0)
    if event_reaction > 0.3:
        signals.append(event_reaction * 0.6)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_danger_peak_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    event_duration: float,
    config: PipelineConfig,
) -> float:
    """Measures whether the ball reaches its most dangerous zone late in
    the event window.

    Intent: final action usually happens after danger rises, not before.
    Stronger if peak danger is near terminal frames.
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

    # Compute danger score per position (same proxy as FI-4)
    def _danger_score(p: dict[str, Any]) -> float:
        x = float(p.get("x", 0.0))
        y = float(p.get("y", 0.0))
        nx = x / 1920.0 if x > 1.0 else x
        ny = y / 1080.0 if y > 1.0 else y

        if x > 1.0 and y > 1.0:
            if 400 <= x <= 1500 and 350 <= y <= 800:
                if 700 <= x <= 1200 and 500 <= y <= 750:
                    return 0.9
                return 0.5
            elif 200 <= x <= 1700 and 300 <= y <= 900:
                return 0.25
            return 0.05
        else:
            if 0.20 <= nx <= 0.80 and 0.30 <= ny <= 0.75:
                if 0.35 <= nx <= 0.65 and 0.45 <= ny <= 0.70:
                    return 0.9
                return 0.5
            elif 0.10 <= nx <= 0.90 and 0.25 <= ny <= 0.85:
                return 0.25
            return 0.05

    # Split into early and late halves
    split_idx = max(1, len(overlapping) // 2)
    early = overlapping[:split_idx]
    late = overlapping[split_idx:]

    early_danger = max((_danger_score(p) for p in early), default=0.0)
    late_danger = max((_danger_score(p) for p in late), default=0.0)

    if late_danger <= 0.1:
        return 0.0

    # Bonus if danger peaks late
    if late_danger > early_danger:
        rise_bonus = min(0.3, (late_danger - early_danger) * 0.5)
        return _clamp(late_danger + rise_bonus)

    return _clamp(late_danger)


def _compute_reaction_confirmation_signal(
    *,
    event_end: float,
    audio_signal: list[float],
    audio_sample_rate: float,
    event: dict[str, Any],
    km_breakdown: dict[str, Any],
    config: PipelineConfig,
) -> float:
    """Measures whether audio/event/reaction structure supports that
    'something happened.'

    This is a confirmation signal, not primary truth.
    """
    signals: list[float] = []

    # Signal 1: FI-3 reaction signal from breakdown
    km_reaction = float(km_breakdown.get("reaction_signal", 0.0) or 0.0)
    if km_reaction > 0.3:
        signals.append(km_reaction * 0.7)

    # Signal 2: audio spike near/after event end
    if audio_signal:
        start_idx = int(event_end * audio_sample_rate)
        end_idx = int((event_end + 5.0) * audio_sample_rate)
        end_idx = min(end_idx, len(audio_signal))
        if start_idx < end_idx and start_idx >= 0:
            post = audio_signal[start_idx:end_idx]
            if post:
                peak = max(abs(s) for s in post)
                avg = sum(abs(s) for s in post) / len(post)
                combined = 0.6 * peak + 0.4 * avg
                signals.append(min(1.0, combined / 1.2) * 0.6)

    # Signal 3: event's own audio spike
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 1.5:
        signals.append(min(1.0, audio_spike / 4.0) * 0.5)

    # Signal 4: audio_reaction_signal from FI-3 breakdown
    km_audio = float(km_breakdown.get("audio_reaction_signal", 0.0) or 0.0)
    if km_audio > 0.3:
        signals.append(km_audio * 0.5)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_replay_confirmation_signal(
    *,
    event_end: float,
    replay_markers: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Measures whether replay or replay-like structure follows shortly
    after the event.

    Strong boost when present. Weak or zero if absent.
    """
    if not replay_markers:
        return 0.0

    best_proximity = 0.0
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 12.0:
            proximity = 1.0 - (gap / 12.0)
            best_proximity = max(best_proximity, proximity)

    return _clamp(best_proximity)


def _compute_attack_resolution_signal(
    *,
    ap_score: float,
    ap_label: str,
    km_score: float,
    payoff_resolution_signal: float,
    config: PipelineConfig,
) -> float:
    """Measures whether the event sits inside a real attack that appears
    to resolve.

    Prevents midfield junk from being treated as decisive.
    Uses FI-4 attacking phase label/score and FI-3 key moment support.
    """
    signals: list[float] = []

    # Signal 1: FI-4 attacking phase score
    if ap_score >= 0.55:
        signals.append(ap_score * 0.7)
    elif ap_score >= 0.30:
        signals.append(ap_score * 0.4)

    # Signal 2: FI-4 label bonus
    label_bonus = {
        "clear_attacking_phase": 0.3,
        "developing_attack": 0.2,
        "transition_attack": 0.25,
        "low_danger_possession": 0.05,
        "non_attacking_or_unclear": 0.0,
    }
    signals.append(label_bonus.get(ap_label, 0.0))

    # Signal 3: FI-3 key moment support
    if km_score >= 0.50:
        signals.append(km_score * 0.5)

    # Signal 4: payoff resolution contributes
    if payoff_resolution_signal >= 0.4:
        signals.append(payoff_resolution_signal * 0.4)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_ball_loss_after_resolution_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    event_duration: float,
    config: PipelineConfig,
) -> float:
    """Measures whether ball is lost/stops moving after a resolution moment.

    A decisive action (shot, cross, pass) often results in the ball
    leaving the tracked area, stopping, or changing ownership context.
    This is a proxy signal — not real possession analysis.

    Higher score = ball trajectory consistent with a final action
    (e.g., ball exits frame, slows dramatically, or disappears).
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
    if len(overlapping) < 3:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if len(overlapping) < 3:
        return 0.0

    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Check: does ball speed decrease or ball leaves dangerous area at end?
    split_idx = max(1, int(len(overlapping) * 0.7))
    late_points = overlapping[split_idx:]

    if len(late_points) < 2:
        return 0.0

    # Late segment speed
    late_speeds = []
    for i in range(1, len(late_points)):
        dx = float(late_points[i].get("x", 0.0)) - float(late_points[i - 1].get("x", 0.0))
        dy = float(late_points[i].get("y", 0.0)) - float(late_points[i - 1].get("y", 0.0))
        late_speeds.append(math.sqrt(dx * dx + dy * dy))

    if not late_speeds:
        return 0.0

    avg_late_speed = sum(late_speeds) / len(late_speeds)

    # Early segment speed
    early_points = overlapping[:split_idx]
    early_speeds = []
    for i in range(1, len(early_points)):
        dx = float(early_points[i].get("x", 0.0)) - float(early_points[i - 1].get("x", 0.0))
        dy = float(early_points[i].get("y", 0.0)) - float(early_points[i - 1].get("y", 0.0))
        early_speeds.append(math.sqrt(dx * dx + dy * dy))

    avg_early_speed = sum(early_speeds) / len(early_speeds) if early_speeds else 1.0

    # If ball slows down significantly at end, that can indicate
    # a shot/attempt has concluded (ball in net, ball out of play)
    if avg_early_speed > 5.0 and avg_late_speed < avg_early_speed * 0.3:
        return 0.6  # significant slowdown = possible resolution

    # If ball exits frame (position jumps to edge) — proxy for shot/cross out
    last_p = late_points[-1]
    x = float(last_p.get("x", 0.0))
    y = float(last_p.get("y", 0.0))
    nx = x / 1920.0 if x > 1.0 else x
    ny = y / 1080.0 if y > 1.0 else y
    if x > 1.0 and y > 1.0:
        # Near frame edges
        if x < 100 or x > 1820 or y < 50 or y > 1030:
            return 0.5
    elif (nx < 0.05 or nx > 0.95 or ny < 0.05 or ny > 0.95):
        return 0.5

    return 0.0


# ---------------------------------------------------------------------------
# Score combination
# ---------------------------------------------------------------------------


def _compute_decisive_action_score(
    *,
    terminal_ball_speed_signal: float,
    terminal_direction_change_signal: float,
    payoff_resolution_signal: float,
    danger_peak_signal: float,
    reaction_confirmation_signal: float,
    replay_confirmation_signal: float,
    attack_resolution_signal: float,
    ball_loss_after_resolution_signal: float,
    ball_context_label: str,
    ap_score: float,
    payoff_resolution_signal_raw: float,
    replay_confirmation_signal_raw: float,
    reaction_confirmation_signal_raw: float,
    event_type: str,
    config: PipelineConfig,
) -> tuple[float, dict[str, float]]:
    """Compute weighted decisive action score with penalties.

    Returns (score, breakdown_dict).
    """
    raw_positive = (
        config.terminal_ball_speed_weight * terminal_ball_speed_signal +
        config.terminal_direction_change_weight * terminal_direction_change_signal +
        config.payoff_resolution_weight * payoff_resolution_signal +
        config.danger_peak_weight * danger_peak_signal +
        config.reaction_confirmation_weight * reaction_confirmation_signal +
        config.replay_confirmation_weight * replay_confirmation_signal +
        config.attack_resolution_weight * attack_resolution_signal
    )

    # ── Penalties ─────────────────────────────────────────────────────

    # 1. Missing ball penalty
    missing_ball_penalty = 0.0
    if ball_context_label == "ball_missing_or_unclear":
        missing_ball_penalty = config.decisive_missing_ball_penalty_max

    # 2. Low attack context penalty
    low_attack_context_penalty = 0.0
    if ap_score < 0.30:
        deficit = 0.30 - ap_score
        low_attack_context_penalty = config.decisive_low_attack_context_penalty_max * (deficit / 0.30)

    # 3. Weak reaction penalty
    weak_reaction_penalty = 0.0
    has_any_confirmation = (
        payoff_resolution_signal_raw >= 0.3 or
        replay_confirmation_signal_raw >= 0.2 or
        reaction_confirmation_signal_raw >= 0.2
    )
    if not has_any_confirmation:
        weak_reaction_penalty = config.decisive_weak_reaction_penalty_max

    final = _clamp(
        raw_positive - missing_ball_penalty - low_attack_context_penalty - weak_reaction_penalty
    )

    breakdown = {
        "terminal_ball_speed_signal": round(terminal_ball_speed_signal, 4),
        "terminal_direction_change_signal": round(terminal_direction_change_signal, 4),
        "payoff_resolution_signal": round(payoff_resolution_signal, 4),
        "danger_peak_signal": round(danger_peak_signal, 4),
        "reaction_confirmation_signal": round(reaction_confirmation_signal, 4),
        "replay_confirmation_signal": round(replay_confirmation_signal, 4),
        "attack_resolution_signal": round(attack_resolution_signal, 4),
        "ball_loss_after_resolution_signal": round(ball_loss_after_resolution_signal, 4),
        "missing_ball_penalty": round(missing_ball_penalty, 4),
        "low_attack_context_penalty": round(low_attack_context_penalty, 4),
        "weak_reaction_penalty": round(weak_reaction_penalty, 4),
    }

    return final, breakdown


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _classify_decisive_action(*, score: float, config: PipelineConfig) -> str:
    """Map final score to exact label."""
    if score >= config.clear_decisive_action_threshold:
        return "clear_decisive_action"
    elif score >= config.likely_decisive_action_threshold:
        return "likely_decisive_action"
    elif score >= config.possible_decisive_action_threshold:
        return "possible_decisive_action"
    elif score >= config.attack_without_clear_resolution_threshold:
        return "attack_without_clear_resolution"
    else:
        return "non_decisive_or_unclear"


# ---------------------------------------------------------------------------
# Status impact
# ---------------------------------------------------------------------------


def _compute_decisive_status_impact(
    *,
    decisive_action_score: float,
    decisive_action_label: str,
    original_event_score: float,
    config: PipelineConfig,
) -> str:
    """Compute status_impact label."""
    if decisive_action_label == "clear_decisive_action":
        return "boosted"
    elif decisive_action_label == "likely_decisive_action":
        return "boosted"
    elif decisive_action_label == "possible_decisive_action":
        return "unchanged"
    elif decisive_action_label == "attack_without_clear_resolution":
        return "ranked_lower"
    else:
        if original_event_score < config.attack_without_clear_resolution_threshold:
            return "already_below"
        return "ranked_lower"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------


def _build_decisive_action_rationale(
    *,
    event_id: str,
    event_type: str,
    decisive_action_score: float,
    decisive_action_label: str,
    breakdown: dict[str, float],
    ball_context_label: str,
) -> str:
    """Build factual, non-hyped rationale."""
    parts: list[str] = []

    parts.append(
        f"Event {event_id} ({event_type}): "
        f"decisive_action_score={decisive_action_score:.3f}, "
        f"label={decisive_action_label}"
    )

    # Top positive signals
    positive_signals = {
        k: v for k, v in breakdown.items()
        if k.endswith("_signal") and v > 0.3
    }
    if positive_signals:
        top = sorted(positive_signals.items(), key=lambda x: -x[1])[:3]
        top_str = ", ".join(f"{k}={v:.3f}" for k, v in top)
        parts.append(f"Top signals: {top_str}")
    else:
        parts.append("No strong decisive-action signals detected")

    # Penalties
    penalties = {
        k: v for k, v in breakdown.items()
        if k.endswith("_penalty") and v > 0.01
    }
    if penalties:
        pen_str = ", ".join(f"{k}={v:.3f}" for k, v in penalties.items())
        parts.append(f"Penalties: {pen_str}")

    parts.append(f"Ball context: {ball_context_label}")

    # Honest limitation
    if decisive_action_label == "clear_decisive_action":
        parts.append(
            "Note: This is a heuristic final-action likelihood, "
            "not goal detection, xG, or semantic football understanding."
        )
    elif decisive_action_label == "non_decisive_or_unclear":
        parts.append(
            "Note: Low score does not prove the event is unimportant; "
            "available heuristic signals did not indicate decisive resolution."
        )

    return "; ".join(parts)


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
        "decisive_action_score": 0.0,
        "decisive_action_label": "non_decisive_or_unclear",
        "status_impact": "unchanged",
        "decisive_action_breakdown": {
            "terminal_ball_speed_signal": 0.0,
            "terminal_direction_change_signal": 0.0,
            "payoff_resolution_signal": 0.0,
            "danger_peak_signal": 0.0,
            "reaction_confirmation_signal": 0.0,
            "replay_confirmation_signal": 0.0,
            "attack_resolution_signal": 0.0,
            "ball_loss_after_resolution_signal": 0.0,
            "missing_ball_penalty": 0.0,
            "low_attack_context_penalty": 0.0,
            "weak_reaction_penalty": 0.0,
        },
        "decisive_action_rationale": (
            f"Event {event_id} ({event_type}): decisive action inference is "
            f"disabled (decisive_action_inference_enabled=False). "
            f"All signals set to 0.0."
        ),
    }


def _disabled_batch_result(events: list[dict[str, Any]]) -> dict[str, Any]:
    results = [_disabled_result(e) for e in events]
    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "clear_decisive_action_count": 0,
            "likely_decisive_action_count": 0,
            "possible_decisive_action_count": 0,
            "attack_without_clear_resolution_count": 0,
            "non_decisive_or_unclear_count": len(results),
            "avg_decisive_action_score": 0.0,
            "max_decisive_action_score": 0.0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "decisive_action_inference_enabled": False,
            "clear_decisive_action_threshold": 0.0,
            "likely_decisive_action_threshold": 0.0,
            "possible_decisive_action_threshold": 0.0,
            "attack_without_clear_resolution_threshold": 0.0,
        },
        "blockers": [{"reason": "decisive_action_inference_disabled"}],
    }


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))
