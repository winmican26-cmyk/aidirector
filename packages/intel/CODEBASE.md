# OmegaClips — Complete Codebase Reference

> **Generated:** 2026-04-12
> **Total Pipeline Modules:** 145 Python files
> **Intelligence Stack:** FI-1 through FI-8 (272 tests, all passing)

---

## Table of Contents

1. [Football Intelligence Stack](#football-intelligence-stack)
2. [Core Pipeline](#core-pipeline)
3. [Event Detection](#event-detection)
4. [Clip Production](#clip-production)
5. [Candidate System](#candidate-system)
6. [Review System](#review-system)
7. [Export System](#export-system)
8. [UI/API Contracts](#uiapi-contracts)
9. [Utilities](#utilities)

---

## Football Intelligence Stack

### FI-1: Ball Tracking Foundation
- `ball_tracking.py` — Ball candidate detection, tracking, context attachment
- `ball_tracking_summary.py` — Summary generation
- `ball_aware_event_quality.py` — Ball-aware event quality adjustment
- `ball_aware_candidate_confidence.py` — Ball-aware candidate confidence

### FI-2: Ball-Aware Trust Layer
- Integrated into FI-1 modules above

### FI-3: Key Moment Detection
- `key_moment_detection.py` — 8-signal key moment scoring
- `key_moment_summary.py` — Event summary + candidate aggregation

### FI-4: Attacking Phase Inference
- `attacking_phase_inference.py` — 7-signal attacking phase classification
- `attacking_phase_summary.py` — Event summary + candidate aggregation

### FI-5: Decisive Action Inference
- `decisive_action_inference.py` — 7-signal final-action likelihood
- `decisive_action_summary.py` — Event summary + candidate aggregation

### FI-6: Terminal Outcome Typing
- `terminal_outcome_typing.py` — 7-signal + 6-label outcome classification
- `terminal_outcome_summary.py` — Event summary + candidate aggregation with hard rules

### FI-7: Broadcast Payoff Confirmation
- `broadcast_payoff_confirmation.py` — 7-signal broadcast-state confirmation
- `broadcast_payoff_summary.py` — Event summary + candidate aggregation with 4 hard rules

### FI-8: Scoreboard / Broadcast State Confirmation
- `scoreboard_state_confirmation.py` — 7-signal scoreboard/broadcast-state confirmation
- `scoreboard_state_summary.py` — Event summary + candidate aggregation with 4 hard rules

---

## Full Source: FI Modules

### `key_moment_detection.py`

```python
"""
Key Moment Detection — Batch FI-3

Answers: "Was the ball doing something important enough to look like
a real key football moment?"

This layer scores event windows using only signals already available or
derivable from:
- FI-1 ball tracking
- FI-1 ball event context
- FI-2 ball-aware event quality
- existing dribble/build-up/payoff windows
- existing audio / motion / structure / replay / payoff-adjacency signals

Produces per-event:
  - key_moment_score: float [0.0, 1.0]
  - key_moment_label: strong_key_moment | moderate_key_moment | weak_key_moment | not_key_moment
  - score_breakdown with explicit components
  - rationale string
  - downstream_effect field
  - status_impact field
"""
from __future__ import annotations

import math
from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def detect_key_moment_for_event(
    event: dict[str, Any],
    *,
    ball_context: dict[str, Any] | None = None,
    ball_aware_event_quality: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Detect key-moment score for a single event."""
    if config is None:
        config = PipelineConfig()
    if ball_context is None:
        ball_context = {}
    if ball_aware_event_quality is None:
        ball_aware_event_quality = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    if not config.key_moment_detection_enabled:
        return _disabled_result(event)

    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    event_duration = max(end_sec - start_sec, 0.001)
    event_mid = (start_sec + end_sec) / 2.0
    original_event_score = float(event.get("final_score", 0.0) or 0.0)
    ball_support_score = float(ball_aware_event_quality.get("ball_support_score", 0.0) or 0.0)

    ball_positions = ball_context.get("ball_positions", [])
    ball_context_label = str(
        ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear")
    )

    ball_velocity_signal = _compute_ball_velocity_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec, config=config)
    direction_change_signal = _compute_ball_direction_change_signal(
        ball_positions=ball_positions, event_start=start_sec, event_end=end_sec, config=config)
    payoff_proximity_signal = _compute_payoff_proximity_signal(
        event_mid=event_mid, event_duration=event_duration, payoff_events=payoff_events, config=config)
    reaction_signal = _compute_reaction_signal(
        event=event, event_mid=event_mid, event_end=end_sec, payoff_events=payoff_events,
        replay_markers=replay_markers, config=config)
    replay_proximity_signal = _compute_replay_proximity_signal(
        event_mid=event_mid, event_end=end_sec, replay_markers=replay_markers, config=config)
    buildup_shape_signal = _compute_buildup_shape_signal(
        event=event, event_mid=event_mid, payoff_events=payoff_events, config=config)
    box_proximity_proxy_signal = _compute_box_proximity_proxy_signal(
        event=event, ball_positions=ball_positions, event_start=start_sec, event_end=end_sec, config=config)
    audio_reaction_signal = _compute_audio_reaction_signal(
        event_mid=event_mid, event_end=end_sec, audio_signal=audio_signal,
        audio_sample_rate=audio_sample_rate, event_audio_spike=float(event.get("audio_spike", 0.0) or 0.0), config=config)

    raw_positive, score_breakdown = _compute_key_moment_score(
        ball_velocity_signal=ball_velocity_signal, direction_change_signal=direction_change_signal,
        payoff_proximity_signal=payoff_proximity_signal, reaction_signal=reaction_signal,
        replay_proximity_signal=replay_proximity_signal, buildup_shape_signal=buildup_shape_signal,
        box_proximity_proxy_signal=box_proximity_proxy_signal, audio_reaction_signal=audio_reaction_signal,
        ball_context_label=ball_context_label, ball_support_score=ball_support_score,
        event_type=event_type, event=event, config=config)

    key_moment_label = _classify_key_moment(score=raw_positive, config=config)
    rationale = _build_key_moment_rationale(
        event_id=event_id, event_type=event_type, key_moment_label=key_moment_label,
        key_moment_score=raw_positive, score_breakdown=score_breakdown,
        ball_context_label=ball_context_label, ball_support_score=ball_support_score)
    status_impact, downstream_effect = _compute_downstream_effects(
        key_moment_score=raw_positive, original_event_score=original_event_score,
        key_moment_label=key_moment_label, config=config)

    return {
        "event_id": event_id, "event_type": event_type,
        "original_event_score": round(original_event_score, 4), "ball_support_score": round(ball_support_score, 4),
        "key_moment_score": round(raw_positive, 4), "key_moment_label": key_moment_label,
        "score_breakdown": score_breakdown, "status_impact": status_impact,
        "downstream_effect": downstream_effect, "rationale": rationale,
    }


def detect_key_moment_batch(
    events: list[dict[str, Any]],
    *,
    ball_event_context_summary: dict[str, Any] | None = None,
    ball_aware_event_quality_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Batch wrapper for key moment detection."""
    if config is None: config = PipelineConfig()
    if ball_event_context_summary is None: ball_event_context_summary = {}
    if ball_aware_event_quality_summary is None: ball_aware_event_quality_summary = {}
    if payoff_events is None: payoff_events = []
    if replay_markers is None: replay_markers = []
    if audio_signal is None: audio_signal = []

    if not config.key_moment_detection_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_event_context_summary.get("event_contexts", [])
    ball_aware_events = ball_aware_event_quality_summary.get("events", [])
    results = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        baq = ball_aware_events[idx] if idx < len(ball_aware_events) else {}
        result = detect_key_moment_for_event(
            event=event, ball_context=bc, ball_aware_event_quality=baq, config=config,
            payoff_events=payoff_events, replay_markers=replay_markers,
            audio_signal=audio_signal, audio_sample_rate=audio_sample_rate)
        results.append(result)

    strong_count = sum(1 for r in results if r["key_moment_label"] == "strong_key_moment")
    moderate_count = sum(1 for r in results if r["key_moment_label"] == "moderate_key_moment")
    weak_count = sum(1 for r in results if r["key_moment_label"] == "weak_key_moment")
    not_count = sum(1 for r in results if r["key_moment_label"] == "not_key_moment")
    scores = [r["key_moment_score"] for r in results]
    avg_score = sum(scores) / len(scores) if scores else 0.0
    max_score = max(scores) if scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {"total_events": len(results), "strong_key_moment_count": strong_count,
            "moderate_key_moment_count": moderate_count, "weak_key_moment_count": weak_count,
            "not_key_moment_count": not_count, "avg_key_moment_score": round(avg_score, 4),
            "max_key_moment_score": round(max_score, 4), "boosted": boosted, "unchanged": unchanged,
            "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"key_moment_detection_enabled": config.key_moment_detection_enabled,
            "strong_key_moment_threshold": config.strong_key_moment_threshold,
            "moderate_key_moment_threshold": config.moderate_key_moment_threshold,
            "minimum_key_moment_score": config.minimum_key_moment_score},
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Sub-signal computations
# ---------------------------------------------------------------------------

def _compute_ball_velocity_signal(*, ball_positions, event_start, event_end, config):
    if not ball_positions: return 0.0
    overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", p.get("frame_idx", 0) / max(config.sample_fps, 1.0)) <= event_end]
    if len(overlapping) < 2:
        fps = max(config.sample_fps, 1.0)
        start_frame, end_frame = event_start * fps, event_end * fps
        overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
    if len(overlapping) < 2: return 0.0
    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))
    step_distances = []
    for i in range(1, len(overlapping)):
        x0, y0 = float(overlapping[i-1].get("x", 0.0)), float(overlapping[i-1].get("y", 0.0))
        x1, y1 = float(overlapping[i].get("x", 0.0)), float(overlapping[i].get("y", 0.0))
        step_distances.append(math.sqrt((x1-x0)**2 + (y1-y0)**2))
    if not step_distances: return 0.0
    avg_step = sum(step_distances) / len(step_distances)
    max_step = max(step_distances)
    velocity_cap = 50.0
    return _clamp(0.6 * min(1.0, avg_step/velocity_cap) + 0.4 * min(1.0, max_step/velocity_cap))


def _compute_ball_direction_change_signal(*, ball_positions, event_start, event_end, config):
    if not ball_positions: return 0.0
    fps = max(config.sample_fps, 1.0)
    start_frame, end_frame = event_start * fps, event_end * fps
    overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
    if len(overlapping) < 3:
        overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]
    if len(overlapping) < 3: return 0.0
    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))
    vectors = []
    for i in range(1, len(overlapping)):
        dx = float(overlapping[i].get("x", 0.0)) - float(overlapping[i-1].get("x", 0.0))
        dy = float(overlapping[i].get("y", 0.0)) - float(overlapping[i-1].get("y", 0.0))
        vectors.append((dx, dy))
    if len(vectors) < 2: return 0.0
    angle_changes = []
    for i in range(1, len(vectors)):
        v0, v1 = vectors[i-1], vectors[i]
        mag0, mag1 = math.sqrt(v0[0]**2+v0[1]**2), math.sqrt(v1[0]**2+v1[1]**2)
        if mag0 < 1.0 or mag1 < 1.0: continue
        cos_sim = _clamp((v0[0]*v1[0]+v0[1]*v1[1]) / (mag0*mag1), -1.0, 1.0)
        angle_changes.append(math.acos(cos_sim) / math.pi)
    if not angle_changes: return 0.0
    avg_angle = sum(angle_changes) / len(angle_changes)
    std_angle = math.sqrt(sum((a-avg_angle)**2 for a in angle_changes) / len(angle_changes)) if len(angle_changes) > 1 else 0.0
    return _clamp(max(0.0, avg_angle - min(0.5, std_angle * 2.0)))


def _compute_payoff_proximity_signal(*, event_mid, event_duration, payoff_events, config):
    if not payoff_events: return 0.0
    min_distance = float("inf")
    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        pe_end = float(pe.get("end_sec", pe.get("window_end_sec", 0.0)))
        pe_mid = (pe_start + pe_end) / 2.0
        min_distance = min(min_distance, abs(event_mid - pe_mid))
    if min_distance == float("inf") or min_distance < 0: return 0.0
    return _clamp(math.exp(-min_distance / 5.0))


def _compute_reaction_signal(*, event, event_mid, event_end, payoff_events, replay_markers, config):
    signals = []
    event_structure = event.get("event_structure", event.get("score_breakdown", {}))
    if isinstance(event_structure, dict):
        reaction_val = float(event_structure.get("reaction", 0.0) or 0.0)
        signals.append(reaction_val)
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 8.0: signals.append((1.0 - gap/8.0))
    event_type = str(event.get("event_type", "")).lower()
    if event_type in ("build_up_candidate", "build_up_sequence", "dribble_sequence_candidate", "dribble_candidate"):
        for pe in payoff_events:
            pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
            if event_end <= pe_start <= event_end + 15.0:
                signals.append((1.0 - (pe_start - event_end)/15.0) * 0.8)
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 0: signals.append(min(1.0, audio_spike / 3.0))
    return _clamp(max(signals)) if signals else 0.0


def _compute_replay_proximity_signal(*, event_mid, event_end, replay_markers, config):
    if not replay_markers: return 0.0
    min_distance = float("inf")
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        rm_end = float(rm.get("end_sec", rm.get("window_end_sec", 0.0)))
        rm_mid = (rm_start + rm_end) / 2.0
        min_distance = min(min_distance, abs(event_mid - rm_mid))
    if min_distance == float("inf") or min_distance < 0: return 0.0
    return _clamp(math.exp(-min_distance / 8.0))


def _compute_buildup_shape_signal(*, event, event_mid, payoff_events, config):
    signals = []
    event_type = str(event.get("event_type") or "").lower()
    score_breakdown = event.get("score_breakdown", event.get("event_structure", {}))
    if not isinstance(score_breakdown, dict): score_breakdown = {}
    if event_type in ("build_up_candidate", "build_up_sequence"): signals.append(0.7)
    pre_payoff = float(score_breakdown.get("pre_payoff_coherence", 0.0) or 0.0)
    if pre_payoff > 0: signals.append(pre_payoff * 0.8)
    motion = float(score_breakdown.get("motion", score_breakdown.get("motion_intensity", 0.0)) or 0.0)
    audio = float(score_breakdown.get("audio", score_breakdown.get("audio_spike", 0.0)) or 0.0)
    if motion > 0.3 and audio > 0.2: signals.append(min(1.0, (motion+audio)/2.0) * 0.5)
    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        gap = pe_start - event_mid
        if 2.0 <= gap <= 12.0: signals.append((1.0 - (gap-2.0)/10.0) * 0.6)
    return _clamp(max(signals)) if signals else 0.0


def _compute_box_proximity_proxy_signal(*, event, ball_positions, event_start, event_end, config):
    if not ball_positions: return 0.0
    fps = max(config.sample_fps, 1.0)
    start_frame, end_frame = event_start * fps, event_end * fps
    overlapping = [p for p in ball_positions if start_frame <= p.get("frame_idx", 0) <= end_frame]
    if not overlapping:
        overlapping = [p for p in ball_positions if event_start <= p.get("time_sec", 0.0) <= event_end]
    if not overlapping: return 0.0
    danger_count = 0
    for p in overlapping:
        x, y = float(p.get("x", 0.0)), float(p.get("y", 0.0))
        if x > 1.0 and y > 1.0:
            in_danger = (300 <= x <= 1600) and (200 <= y <= 700)
        else:
            in_danger = (0.15 <= x <= 0.85) and (0.15 <= y <= 0.65)
        if in_danger: danger_count += 1
    return _clamp(danger_count / len(overlapping)) if overlapping else 0.0


def _compute_audio_reaction_signal(*, event_mid, event_end, audio_signal, audio_sample_rate, event_audio_spike, config):
    signals = []
    if event_audio_spike > 0: signals.append(min(1.0, event_audio_spike / 4.0))
    if audio_signal:
        start_idx = int(event_end * audio_sample_rate)
        end_idx = int((event_end + 5.0) * audio_sample_rate)
        end_idx = min(end_idx, len(audio_signal))
        if start_idx < end_idx and start_idx >= 0:
            post = audio_signal[start_idx:end_idx]
            if post:
                avg_intensity = sum(abs(s) for s in post) / len(post)
                peak_intensity = max(abs(s) for s in post)
                signals.append(min(1.0, (0.4*avg_intensity + 0.6*peak_intensity) / 1.0))
    return _clamp(max(signals)) if signals else 0.0


def _compute_key_moment_score(*, ball_velocity_signal, direction_change_signal, payoff_proximity_signal,
        reaction_signal, replay_proximity_signal, buildup_shape_signal, box_proximity_proxy_signal,
        audio_reaction_signal, ball_context_label, ball_support_score, event_type, event, config):
    raw_positive = (
        config.key_moment_ball_velocity_weight * ball_velocity_signal +
        config.key_moment_direction_change_weight * direction_change_signal +
        config.key_moment_payoff_proximity_weight * payoff_proximity_signal +
        config.key_moment_reaction_weight * reaction_signal +
        config.key_moment_replay_proximity_weight * replay_proximity_signal +
        config.key_moment_buildup_shape_weight * buildup_shape_signal +
        config.key_moment_box_proximity_proxy_weight * box_proximity_proxy_signal +
        config.key_moment_audio_reaction_weight * audio_reaction_signal)
    missing_ball_penalty = 0.0
    if ball_context_label == "ball_missing_or_unclear":
        missing_ball_penalty = config.key_moment_missing_ball_penalty_max
        event_type_lower = event_type.lower()
        if event_type_lower in ("dribble_sequence_candidate", "dribble_candidate", "build_up_candidate", "build_up_sequence"):
            missing_ball_penalty = min(config.key_moment_missing_ball_penalty_max, missing_ball_penalty * 1.3)
    low_support_penalty = 0.0
    if ball_support_score < 0.40:
        support_deficit = 0.40 - ball_support_score
        low_support_penalty = config.key_moment_low_support_penalty_max * (support_deficit / 0.40)
    final_score = _clamp(raw_positive - missing_ball_penalty - low_support_penalty)
    score_breakdown = {
        "ball_velocity_signal": round(ball_velocity_signal, 4), "direction_change_signal": round(direction_change_signal, 4),
        "payoff_proximity_signal": round(payoff_proximity_signal, 4), "reaction_signal": round(reaction_signal, 4),
        "replay_proximity_signal": round(replay_proximity_signal, 4), "buildup_shape_signal": round(buildup_shape_signal, 4),
        "box_proximity_proxy_signal": round(box_proximity_proxy_signal, 4), "audio_reaction_signal": round(audio_reaction_signal, 4),
        "missing_ball_penalty": round(missing_ball_penalty, 4), "low_support_penalty": round(low_support_penalty, 4)}
    return final_score, score_breakdown


def _classify_key_moment(*, score, config):
    if score >= config.strong_key_moment_threshold: return "strong_key_moment"
    elif score >= config.moderate_key_moment_threshold: return "moderate_key_moment"
    elif score >= config.minimum_key_moment_score: return "weak_key_moment"
    else: return "not_key_moment"


def _build_key_moment_rationale(*, event_id, event_type, key_moment_label, key_moment_score, score_breakdown, ball_context_label, ball_support_score):
    parts = [f"Event {event_id} ({event_type}): key_moment_score={key_moment_score:.3f}, label={key_moment_label}"]
    positive_signals = {k: v for k, v in score_breakdown.items() if not k.endswith("_penalty") and v > 0.3}
    if positive_signals:
        top_signals = sorted(positive_signals.items(), key=lambda x: -x[1])[:3]
        parts.append("Positive signals: " + ", ".join(f"{k}={v:.3f}" for k, v in top_signals))
    else:
        parts.append("No strong positive signals detected")
    penalties = {k: v for k, v in score_breakdown.items() if k.endswith("_penalty") and v > 0.01}
    if penalties:
        parts.append("Penalties applied: " + ", ".join(f"{k}={v:.3f}" for k, v in penalties.items()))
    parts.append(f"Ball evidence: label={ball_context_label}, support={ball_support_score:.3f}")
    if key_moment_label == "strong_key_moment":
        parts.append("Note: This is a heuristic proxy for key football moments, not semantic understanding of goals/assists/shot quality.")
    elif key_moment_label == "not_key_moment":
        parts.append("Note: Low score does not prove the event is unimportant; available heuristic signals did not converge.")
    return "; ".join(parts)


def _compute_downstream_effects(*, key_moment_score, original_event_score, key_moment_label, config):
    if key_moment_label == "strong_key_moment": return "boosted", "event_priority_increased"
    elif key_moment_label == "moderate_key_moment": return "unchanged", "event_priority_increased"
    elif key_moment_label == "weak_key_moment": return "unchanged", "none"
    else:
        if original_event_score < config.minimum_key_moment_score:
            return "already_below", "excluded_from_key_moment_shortlist"
        return "ranked_lower", "event_priority_lowered"


def _disabled_result(event):
    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("event_type") or "")
    original = float(event.get("final_score", 0.0) or 0.0)
    return {"event_id": event_id, "event_type": event_type, "original_event_score": round(original, 4),
        "ball_support_score": 0.0, "key_moment_score": 0.0, "key_moment_label": "not_key_moment",
        "score_breakdown": {"ball_velocity_signal": 0.0, "direction_change_signal": 0.0, "payoff_proximity_signal": 0.0,
            "reaction_signal": 0.0, "replay_proximity_signal": 0.0, "buildup_shape_signal": 0.0,
            "box_proximity_proxy_signal": 0.0, "audio_reaction_signal": 0.0, "missing_ball_penalty": 0.0, "low_support_penalty": 0.0},
        "status_impact": "unchanged", "downstream_effect": "none",
        "rationale": f"Event {event_id} ({event_type}): key moment detection is disabled (key_moment_detection_enabled=False). All signals set to 0.0."}


def _disabled_batch_result(events):
    results = [_disabled_result(e) for e in events]
    return {"events": results, "summary": {"total_events": len(results), "strong_key_moment_count": 0,
        "moderate_key_moment_count": 0, "weak_key_moment_count": 0, "not_key_moment_count": len(results),
        "avg_key_moment_score": 0.0, "max_key_moment_score": 0.0, "boosted": 0, "unchanged": len(results),
        "ranked_lower": 0, "suppressed": 0},
        "config_used": {"key_moment_detection_enabled": False, "strong_key_moment_threshold": 0.0,
            "moderate_key_moment_threshold": 0.0, "minimum_key_moment_score": 0.0},
        "blockers": [{"reason": "key_moment_detection_disabled"}]}


def _clamp(value, lo=0.0, hi=1.0):
    return max(lo, min(hi, value))
```

### `key_moment_summary.py`

```python
"""
Key Moment Summary — Batch FI-3

Aggregates per-event key moment detection results into:
1. Event-level summary stats
2. Candidate-level key moment support (aggregation across events)
3. Candidate confidence adjustment based on key moment support
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_key_moment_detection(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("key_moment_score", 0.0), reverse=True)
    top_events = [{"event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
                    "key_moment_score": ev.get("key_moment_score", 0.0),
                    "key_moment_label": ev.get("key_moment_label", ""),
                    "status_impact": ev.get("status_impact", "")} for ev in sorted_events[:10]]
    return {"total_events": summary.get("total_events", len(events)),
        "strong_key_moment_count": summary.get("strong_key_moment_count", 0),
        "moderate_key_moment_count": summary.get("moderate_key_moment_count", 0),
        "weak_key_moment_count": summary.get("weak_key_moment_count", 0),
        "not_key_moment_count": summary.get("not_key_moment_count", 0),
        "avg_key_moment_score": summary.get("avg_key_moment_score", 0.0),
        "max_key_moment_score": summary.get("max_key_moment_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", [])}


def summarize_candidate_key_moment_support(
    candidates: list[dict[str, Any]],
    key_moment_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.candidate_key_moment_support_enabled:
        return _disabled_candidate_result(candidates)
    key_moment_events = key_moment_summary.get("events", [])
    if not key_moment_events:
        return _no_evidence_candidate_result(candidates)

    has_any_linking = any(str(e.get("candidate_key", "")) for e in key_moment_events)
    results = []
    for candidate in candidates:
        cand_key = str(candidate.get("representative_candidate_key", ""))
        if has_any_linking:
            candidate_events = [evt for evt in key_moment_events if str(evt.get("candidate_key", "")) == cand_key]
        else:
            candidate_events = list(key_moment_events)
        result = _compute_candidate_key_moment_support(candidate=candidate, candidate_events=candidate_events, config=config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support_count = sum(1 for r in results if r.get("strong_key_moment_event_count", 0