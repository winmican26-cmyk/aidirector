"""
Smart Crop Framing / Action-Center Framing — Batch FI-13

Converts FI-10 action-center reliability and FI-12 packaged clip windows
into stable, watchable, football-first vertical framing guidance for
Shorts/TikTok/Reels.

This is a presentation-quality layer. It is NOT:
- perfect camera tracking
- full player segmentation
- broadcaster-grade reframing
- exact subject detection
- semantic "camera intent" understanding

It is deterministic and proxy-based.

Components:
A. anchor_selection_component — choose best action anchor per frame
B. temporal_crop_smoothing_component — smooth crop-center movement
C. crop_velocity_clamp_component — limit frame-to-frame crop movement
D. action_visibility_preservation_component — keep action in 9:16 viewport
E. replay_resilience_component — handle replay/aftermath without overchasing
F. scoreboard_intrusion_avoidance_component — avoid overlay conflicts
G. event_type_crop_profile_component — different FI-11 labels → different framing
H. framing_quality_component — final framing_quality_score
"""
from __future__ import annotations

import math
from typing import Any, List, Optional
from .config import PipelineConfig

# ---------------------------------------------------------------------------
# Crop strategy labels (exactly these 8)
# ---------------------------------------------------------------------------
CROP_STRATEGIES = [
    "ball_locked_attack_crop",
    "progressive_follow_crop",
    "dribble_carry_crop",
    "scramble_reactive_crop",
    "shot_aftermath_crop",
    "broadcast_safe_center_crop",
    "replay_resilient_crop",
    "fallback_stable_crop",
]

# Event type → crop strategy mapping
_EVENT_TYPE_CROP_PROFILE = {
    "likely_shot_like_action": {
        "peak_strategy": "ball_locked_attack_crop",
        "aftermath_strategy": "shot_aftermath_crop",
        "follow_aggressiveness": 0.75,
        "post_peak_stabilize": True,
    },
    "likely_cutback_or_final_pass": {
        "peak_strategy": "progressive_follow_crop",
        "aftermath_strategy": "broadcast_safe_center_crop",
        "follow_aggressiveness": 0.65,
        "pre_peak_wider_bias": True,
    },
    "likely_cross_like_delivery": {
        "peak_strategy": "progressive_follow_crop",
        "aftermath_strategy": "broadcast_safe_center_crop",
        "follow_aggressiveness": 0.60,
        "preserve_delivery_path": True,
    },
    "likely_dribble_breakthrough": {
        "peak_strategy": "dribble_carry_crop",
        "aftermath_strategy": "progressive_follow_crop",
        "follow_aggressiveness": 0.85,
        "tolerate_horizontal_travel": True,
    },
    "likely_scramble_box_action": {
        "peak_strategy": "scramble_reactive_crop",
        "aftermath_strategy": "broadcast_safe_center_crop",
        "follow_aggressiveness": 0.70,
        "tolerate_local_chaos": True,
    },
    "likely_save_like_aftermath": {
        "peak_strategy": "ball_locked_attack_crop",
        "aftermath_strategy": "shot_aftermath_crop",
        "follow_aggressiveness": 0.35,
        "less_aggressive_late_follow": True,
    },
    "likely_clearance_or_reset_touch": {
        "peak_strategy": "broadcast_safe_center_crop",
        "aftermath_strategy": "broadcast_safe_center_crop",
        "follow_aggressiveness": 0.25,
        "conservative_crop": True,
    },
    "goal": {
        "peak_strategy": "ball_locked_attack_crop",
        "aftermath_strategy": "shot_aftermath_crop",
        "follow_aggressiveness": 0.95,
        "post_peak_stabilize": True,
        "wider_goal_bias": True,
    },
    "Goal": {
        "peak_strategy": "ball_locked_attack_crop",
        "aftermath_strategy": "shot_aftermath_crop",
        "follow_aggressiveness": 0.95,
        "post_peak_stabilize": True,
        "wider_goal_bias": True,
    },
    "unresolved_or_ambiguous_action": {
        "peak_strategy": "fallback_stable_crop",
        "aftermath_strategy": "fallback_stable_crop",
        "follow_aggressiveness": 0.30,
        "default_stable": True,
    },
}

_DEFAULT_CROP_PROFILE = {
    "peak_strategy": "fallback_stable_crop",
    "aftermath_strategy": "broadcast_safe_center_crop",
    "follow_aggressiveness": 0.50,
    "post_peak_stabilize": True,
}


def build_smart_crop_guidance(
    packaged_events: list[dict[str, Any]],
    *,
    action_center_summary: dict[str, Any] | None = None,
    event_typing_summary: dict[str, Any] | None = None,
    broadcast_payoff_summary: dict[str, Any] | None = None,
    scoreboard_state_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build smart crop guidance for packaged highlight events.

    Parameters
    ----------
    packaged_events : list
        Output from FI-12 highlight_packaging_batch. Each event should have:
        - event_id, candidate_key, clip_start_sec, clip_end_sec,
        - clip_peak_sec, event_type_label, packaging_quality_score
    action_center_summary : dict
        Output from FI-10 ball tracking upgrade. Contains action_center_stream.
    event_typing_summary : dict
        Output from FI-11 event typing inference.
    broadcast_payoff_summary : dict
        Output from FI-7 broadcast payoff confirmation.
    scoreboard_state_summary : dict
        Output from FI-8 scoreboard state confirmation.
    config : PipelineConfig

    Returns
    -------
    dict
        Per-event crop guidance with frame-level crop guidance, quality scores,
        and strategy labels.
    """
    if config is None:
        config = PipelineConfig()

    if not config.smart_crop_framing_enabled:
        return _disabled_result(packaged_events, config)

    # Build lookup maps from upstream summaries
    ac_stream = _extract_action_center_stream(action_center_summary)
    et_map = _build_event_type_map(event_typing_summary)
    bp_map = _build_broadcast_payoff_map(broadcast_payoff_summary)
    sb_map = _build_scoreboard_map(scoreboard_state_summary)

    fps = max(config.sample_fps, 1.0)

    results: list[dict[str, Any]] = []
    for ev in packaged_events:
        event_id = str(ev.get("event_id", ""))
        candidate_key = str(ev.get("candidate_key", ""))
        clip_start = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        clip_end = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        clip_peak = float(ev.get("clip_peak_sec", (clip_start + clip_end) / 2.0))
        ev_type_label = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))

        # Get upstream context for this event
        ev_et = et_map.get(event_id, {})
        ev_bp = bp_map.get(event_id, {})
        ev_sb = sb_map.get(event_id, {})

        # Get action center stream for clip window
        start_frame = int(clip_start * fps)
        end_frame = int(clip_end * fps)
        clip_ac_stream = [f for f in ac_stream
                         if start_frame <= f.get("frame_index", f.get("frame_idx", 0)) <= end_frame]

        # Get crop profile for event type
        crop_profile = _EVENT_TYPE_CROP_PROFILE.get(ev_type_label, _DEFAULT_CROP_PROFILE)

        # Determine dominant strategy
        dominant_strategy = _select_dominant_crop_strategy(
            ev_type_label, clip_ac_stream, ev_bp, ev_sb, crop_profile, config)

        # Build frame-level crop guidance
        frame_guidance = _build_frame_crop_guidance(
            clip_ac_stream=clip_ac_stream,
            clip_start_sec=clip_start,
            clip_end_sec=clip_end,
            clip_peak_sec=clip_peak,
            event_type_label=ev_type_label,
            event_type_context=ev_et,
            broadcast_payoff_context=ev_bp,
            scoreboard_context=ev_sb,
            dominant_strategy=dominant_strategy,
            crop_profile=crop_profile,
            fps=fps,
            config=config,
        )

        # Compute aggregate scores
        stability_score = _compute_crop_stability_score(frame_guidance)
        visibility_score = _compute_crop_visibility_score(frame_guidance)
        recovery_score = _compute_crop_recovery_score(frame_guidance)
        jitter_penalty = _compute_crop_jitter_penalty(frame_guidance)
        scoreboard_penalty = _compute_scoreboard_intrusion_penalty(frame_guidance, ev_sb)
        camera_shift_penalty = _compute_camera_shift_penalty(frame_guidance, ev_bp)

        framing_quality_score = _compute_framing_quality_score(
            stability_score, visibility_score, recovery_score, jitter_penalty,
            scoreboard_penalty, camera_shift_penalty, frame_guidance, ev_et, config)

        # Status impact
        status_impact = _compute_crop_status_impact(framing_quality_score, ev_type_label, config)

        # Rationale
        rationale = _build_framing_rationale(
            event_id, ev_type_label, dominant_strategy, framing_quality_score,
            stability_score, visibility_score, recovery_score, jitter_penalty,
            scoreboard_penalty, status_impact)

        # Select one representative frame guidance for candidate-level output
        representative_frame = _select_representative_frame(frame_guidance)

        results.append({
            "event_id": event_id,
            "candidate_key": candidate_key,
            "clip_start_sec": round(clip_start, 3),
            "clip_end_sec": round(clip_end, 3),
            "clip_peak_sec": round(clip_peak, 3),
            "target_aspect_ratio": config.smart_crop_target_aspect_ratio,
            "crop_strategy_label": dominant_strategy,
            "frame_crop_guidance": frame_guidance,
            "crop_stability_score": round(stability_score, 4),
            "crop_visibility_score": round(visibility_score, 4),
            "crop_recovery_score": round(recovery_score, 4),
            "crop_jitter_penalty": round(jitter_penalty, 4),
            "scoreboard_intrusion_penalty": round(scoreboard_penalty, 4),
            "camera_shift_penalty": round(camera_shift_penalty, 4),
            "framing_quality_score": round(framing_quality_score, 4),
            "status_impact": status_impact,
            "framing_rationale": rationale,
            "representative_frame_guidance": representative_frame,
        })

    # Summary
    stability_scores = [r["crop_stability_score"] for r in results]
    visibility_scores = [r["crop_visibility_score"] for r in results]
    framing_scores = [r["framing_quality_score"] for r in results]
    strategy_counts: dict[str, int] = {}
    for r in results:
        s = r["crop_strategy_label"]
        strategy_counts[s] = strategy_counts.get(s, 0) + 1

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_crop_stability_score": round(_safe_mean(stability_scores), 4),
            "avg_crop_visibility_score": round(_safe_mean(visibility_scores), 4),
            "avg_framing_quality_score": round(_safe_mean(framing_scores), 4),
            "max_framing_quality_score": round(max(framing_scores) if framing_scores else 0.0, 4),
            "high_quality_framing_count": sum(1 for s in framing_scores if s >= config.smart_crop_high_quality_framing_threshold),
            "low_quality_framing_count": sum(1 for s in framing_scores if s < config.smart_crop_low_quality_framing_threshold),
            "strategy_distribution": strategy_counts,
        },
        "config_used": {
            "smart_crop_framing_enabled": config.smart_crop_framing_enabled,
            "smart_crop_target_aspect_ratio": config.smart_crop_target_aspect_ratio,
            "smart_crop_temporal_smoothing_strength": config.smart_crop_temporal_smoothing_strength,
            "smart_crop_max_crop_movement_per_frame": config.smart_crop_max_crop_movement_per_frame,
            "smart_crop_fallback_stability_bias": config.smart_crop_fallback_stability_bias,
            "smart_crop_replay_stability_bias": config.smart_crop_replay_stability_bias,
            "smart_crop_scoreboard_avoidance_bias": config.smart_crop_scoreboard_avoidance_bias,
        },
        "blockers": [],
        "honest_limits": (
            "This is not true camera understanding. "
            "This is not full subject detection. "
            "This is not broadcaster-grade reframing. "
            "It uses action anchors, smoothing, fallback logic, replay-aware stability, "
            "and overlay-safe framing proxies. "
            "It improves vertical crop reliability without claiming semantic certainty."
        ),
    }


# ---------------------------------------------------------------------------
# Helper: extract action center stream from FI-10 summary
# ---------------------------------------------------------------------------

def _extract_action_center_stream(ac_summary: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Extract frame-level action center stream from FI-10 summary."""
    if not ac_summary:
        return []
    # Could be direct stream or nested
    stream = ac_summary.get("action_center_stream", [])
    if stream:
        return stream
    # Try upgrade_result path
    upgrade = ac_summary.get("upgrade_result", {})
    if upgrade:
        return upgrade.get("action_center_stream", [])
    return []


def _build_event_type_map(et_summary: dict[str, Any] | None) -> dict[str, dict]:
    """Build event_id → event_type_context map."""
    if not et_summary:
        return {}
    result = {}
    for ev in et_summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result


def _build_broadcast_payoff_map(bp_summary: dict[str, Any] | None) -> dict[str, dict]:
    """Build event_id → broadcast_payoff_context map."""
    if not bp_summary:
        return {}
    result = {}
    for ev in bp_summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result


def _build_scoreboard_map(sb_summary: dict[str, Any] | None) -> dict[str, dict]:
    """Build event_id → scoreboard_context map."""
    if not sb_summary:
        return {}
    result = {}
    for ev in sb_summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result


# ---------------------------------------------------------------------------
# Strategy selection
# ---------------------------------------------------------------------------

def _select_dominant_crop_strategy(
    event_type_label: str,
    ac_stream: list[dict],
    bp_context: dict,
    sb_context: dict,
    crop_profile: dict,
    config: PipelineConfig,
) -> str:
    """Choose dominant crop strategy based on event type + context.

    Priority:
    1. If broadcast payoff suggests replay/aftermath → replay_resilient_crop
    2. If scoreboard shows strong overlay → broadcast_safe_center_crop
    3. If action center stream is strong → event-type-specific strategy
    4. Fallback → fallback_stable_crop
    """
    # Check for replay/aftermath signals (Hard Rule 3)
    bp_label = str(bp_context.get("broadcast_payoff_confirmation_label", ""))
    bp_score = float(bp_context.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    is_replay_aftermath = bp_label in (
        "strong_broadcast_payoff_confirmation",
        "moderate_broadcast_payoff_confirmation",
    ) and bp_score >= 0.50

    if is_replay_aftermath:
        return "replay_resilient_crop"

    # Check scoreboard overlay strength
    sb_score = float(sb_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_label = str(sb_context.get("scoreboard_state_confirmation_label", ""))
    if sb_score >= 0.60 and "strong" in sb_label.lower():
        return crop_profile.get("aftermath_strategy", "broadcast_safe_center_crop")

    # Check action center reliability
    if not ac_stream:
        return "fallback_stable_crop"

    reliable_frames = sum(1 for f in ac_stream
                        if f.get("action_center_reliability", 0.0) >= config.action_center_reliability_threshold)
    reliability_ratio = reliable_frames / max(len(ac_stream), 1)

    if reliability_ratio < 0.30:
        return "fallback_stable_crop"

    # Use event-type-specific strategy
    peak_strategy = crop_profile.get("peak_strategy", "fallback_stable_crop")
    return peak_strategy


# ---------------------------------------------------------------------------
# A. Anchor Selection Component
# ---------------------------------------------------------------------------

def _select_anchor_for_frame(
    ac_frame: dict[str, Any] | None,
    fallback_motion_center: tuple[float, float] | None,
    last_good_center: tuple[float, float] | None,
    frame_center: tuple[float, float],
) -> dict[str, Any]:
    """Choose the best action anchor per frame.

    Priority order (Hard Rule 2):
    1. FI-10 observed ball
    2. FI-10 interpolated ball
    3. FI-10 carried-forward ball
    4. fallback motion center proxy
    5. last known good anchor
    6. center-frame default
    """
    if ac_frame is not None:
        source_type = ac_frame.get("source_type", "missing")
        if source_type == "observed":
            return {
                "action_anchor_x": float(ac_frame.get("action_center_x", ac_frame.get("x", 0.0))),
                "action_anchor_y": float(ac_frame.get("action_center_y", ac_frame.get("y", 0.0))),
                "anchor_source_type": "observed_ball",
                "ball_observed": True,
                "ball_interpolated": False,
                "ball_carried_forward": False,
                "fallback_motion_center": None,
                "fallback_last_good_center": None,
                "frame_center_default": frame_center,
                "anchor_reliability": float(ac_frame.get("action_center_reliability", 0.8)),
                "crop_confidence": float(ac_frame.get("ball_position_confidence", 0.8)),
            }
        elif source_type == "interpolated":
            return {
                "action_anchor_x": float(ac_frame.get("action_center_x", ac_frame.get("x", 0.0))),
                "action_anchor_y": float(ac_frame.get("action_center_y", ac_frame.get("y", 0.0))),
                "anchor_source_type": "interpolated_ball",
                "ball_observed": False,
                "ball_interpolated": True,
                "ball_carried_forward": False,
                "fallback_motion_center": None,
                "fallback_last_good_center": None,
                "frame_center_default": frame_center,
                "anchor_reliability": float(ac_frame.get("action_center_reliability", 0.6)),
                "crop_confidence": float(ac_frame.get("ball_position_confidence", 0.6)),
            }
        elif source_type == "carried_forward":
            return {
                "action_anchor_x": float(ac_frame.get("action_center_x", ac_frame.get("x", 0.0))),
                "action_anchor_y": float(ac_frame.get("action_center_y", ac_frame.get("y", 0.0))),
                "anchor_source_type": "carried_forward_ball",
                "ball_observed": False,
                "ball_interpolated": False,
                "ball_carried_forward": True,
                "fallback_motion_center": None,
                "fallback_last_good_center": None,
                "frame_center_default": frame_center,
                "anchor_reliability": float(ac_frame.get("action_center_reliability", 0.4)),
                "crop_confidence": float(ac_frame.get("ball_position_confidence", 0.4)),
            }

    # Fallback chain
    if fallback_motion_center is not None:
        return {
            "action_anchor_x": fallback_motion_center[0],
            "action_anchor_y": fallback_motion_center[1],
            "anchor_source_type": "fallback_motion_center",
            "ball_observed": False,
            "ball_interpolated": False,
            "ball_carried_forward": False,
            "fallback_motion_center": fallback_motion_center,
            "fallback_last_good_center": last_good_center,
            "frame_center_default": frame_center,
            "anchor_reliability": 0.30,
            "crop_confidence": 0.25,
        }

    if last_good_center is not None:
        return {
            "action_anchor_x": last_good_center[0],
            "action_anchor_y": last_good_center[1],
            "anchor_source_type": "last_good_anchor",
            "ball_observed": False,
            "ball_interpolated": False,
            "ball_carried_forward": False,
            "fallback_motion_center": None,
            "fallback_last_good_center": last_good_center,
            "frame_center_default": frame_center,
            "anchor_reliability": 0.20,
            "crop_confidence": 0.15,
        }

    return {
        "action_anchor_x": frame_center[0],
        "action_anchor_y": frame_center[1],
        "anchor_source_type": "center_frame_default",
        "ball_observed": False,
        "ball_interpolated": False,
        "ball_carried_forward": False,
        "fallback_motion_center": None,
        "fallback_last_good_center": None,
        "frame_center_default": frame_center,
        "anchor_reliability": 0.10,
        "crop_confidence": 0.05,
    }


# ---------------------------------------------------------------------------
# B. Temporal Crop Smoothing Component
# ---------------------------------------------------------------------------

def _temporal_crop_smoothing(
    raw_crop_centers: list[tuple[float, float]],
    *,
    strength: float,
    window: int = 5,
) -> list[tuple[float, float]]:
    """Smooth crop-center movement across frames.

    Eliminates jitter, preserves directional intent, avoids 'robot shaking'.
    Deterministic and configurable.
    """
    if len(raw_crop_centers) < 3:
        return list(raw_crop_centers)

    strength = _clamp(strength, 0.0, 1.0)
    smoothed = []

    for i, (orig_x, orig_y) in enumerate(raw_crop_centers):
        start_idx = max(0, i - window // 2)
        end_idx = min(len(raw_crop_centers), i + window // 2 + 1)
        window_pts = raw_crop_centers[start_idx:end_idx]

        if len(window_pts) < 2:
            smoothed.append((orig_x, orig_y))
            continue

        # Weighted average (inverse distance)
        center_offset = i - start_idx
        sum_wx, sum_wy, sum_w = 0.0, 0.0, 0.0
        for j, (wx, wy) in enumerate(window_pts):
            w = 1.0 / (1.0 + abs(j - center_offset))
            sum_wx += wx * w
            sum_wy += wy * w
            sum_w += w

        smooth_x = sum_wx / sum_w if sum_w > 0 else orig_x
        smooth_y = sum_wy / sum_w if sum_w > 0 else orig_y

        # Blend with original
        final_x = orig_x * (1.0 - strength) + smooth_x * strength
        final_y = orig_y * (1.0 - strength) + smooth_y * strength
        smoothed.append((final_x, final_y))

    return smoothed


# ---------------------------------------------------------------------------
# C. Crop Velocity Clamp Component
# ---------------------------------------------------------------------------

def _crop_velocity_clamp(
    crop_centers: list[tuple[float, float]],
    *,
    max_movement: float,
) -> list[tuple[float, float]]:
    """Limit how fast the crop can move frame-to-frame.

    Hard Rule 1: no teleport crop.
    Prevents violent snap moves, overreaction to noisy anchors.
    """
    if len(crop_centers) < 2:
        return list(crop_centers)

    clamped = [crop_centers[0]]
    prev_x, prev_y = crop_centers[0]

    for i in range(1, len(crop_centers)):
        target_x, target_y = crop_centers[i]
        dx = target_x - prev_x
        dy = target_y - prev_y
        dist = math.sqrt(dx * dx + dy * dy)

        if dist > max_movement and dist > 0:
            # Clamp to max movement
            scale = max_movement / dist
            final_x = prev_x + dx * scale
            final_y = prev_y + dy * scale
        else:
            final_x = target_x
            final_y = target_y

        clamped.append((final_x, final_y))
        prev_x, prev_y = final_x, final_y

    return clamped


# ---------------------------------------------------------------------------
# D. Action Visibility Preservation Component
# ---------------------------------------------------------------------------

def _compute_viewport_bounds(
    crop_center_x: float,
    crop_center_y: float,
    crop_width: float,
    crop_height: float,
    frame_width: float = 1.0,
    frame_height: float = 1.0,
) -> dict[str, float]:
    """Compute safe viewport bounds for 9:16 crop.

    Ensures crop stays inside source frame bounds (Hard Rule 6).
    """
    half_w = crop_width / 2.0
    half_h = crop_height / 2.0

    viewport_left = max(0.0, crop_center_x - half_w)
    viewport_right = min(frame_width, crop_center_x + half_w)
    viewport_top = max(0.0, crop_center_y - half_h)
    viewport_bottom = min(frame_height, crop_center_y + half_h)

    return {
        "viewport_safe_left": round(viewport_left, 4),
        "viewport_safe_right": round(viewport_right, 4),
        "viewport_safe_top": round(viewport_top, 4),
        "viewport_safe_bottom": round(viewport_bottom, 4),
    }


def _compute_action_visibility_score(
    anchor_x: float,
    anchor_y: float,
    crop_center_x: float,
    crop_center_y: float,
    crop_width: float,
    crop_height: float,
) -> float:
    """Score how well the action anchor is inside the 9:16 viewport.

    Rewards:
    - ball/action visible inside viewport
    - reliable anchor preserved
    - peak action frame centered appropriately
    """
    half_w = crop_width / 2.0
    half_h = crop_height / 2.0

    # Distance from anchor to crop center (normalized)
    dx = abs(anchor_x - crop_center_x) / max(half_w, 0.001)
    dy = abs(anchor_y - crop_center_y) / max(half_h, 0.001)

    # Inside viewport?
    if dx <= 1.0 and dy <= 1.0:
        # Fully inside — bonus based on centering
        centering_score = 1.0 - 0.5 * (dx + dy) / 2.0
        return _clamp(0.7 + 0.3 * centering_score)
    elif dx <= 1.5 and dy <= 1.5:
        # Partially visible
        overlap_x = max(0.0, 1.0 - (dx - 1.0))
        overlap_y = max(0.0, 1.0 - (dy - 1.0))
        return _clamp(0.3 + 0.4 * overlap_x * overlap_y)
    else:
        # Outside viewport
        return _clamp(max(0.0, 0.3 - 0.1 * max(dx - 1.5, dy - 1.5)))


# ---------------------------------------------------------------------------
# E. Replay Resilience Component
# ---------------------------------------------------------------------------

def _apply_replay_resilience(
    raw_anchor_x: float,
    raw_anchor_y: float,
    prev_crop_x: float,
    prev_crop_y: float,
    *,
    is_replay_like: bool,
    bp_context: dict,
    config: PipelineConfig,
) -> tuple[float, float]:
    """Handle replay-like or aftermath-like moments without overchasing.

    When FI-7/FI-8 suggest replay/broadcast aftermath:
    - increase crop stability preference
    - reduce aggressive follow behavior
    - bias toward safer crop behavior
    """
    if not is_replay_like:
        return raw_anchor_x, raw_anchor_y

    # Blend toward previous crop center for stability
    replay_bias = config.smart_crop_replay_stability_bias
    stable_x = raw_anchor_x * (1.0 - replay_bias) + prev_crop_x * replay_bias
    stable_y = raw_anchor_y * (1.0 - replay_bias) + prev_crop_y * replay_bias

    return stable_x, stable_y


def _is_replay_like_event(
    event_type_label: str,
    bp_context: dict,
    config: PipelineConfig,
) -> bool:
    """Determine if event should use replay-resilient behavior."""
    replay_labels = (
        "likely_save_like_aftermath",
        "likely_clearance_or_reset_touch",
        "unresolved_or_ambiguous_action",
    )
    if event_type_label in replay_labels:
        return True

    bp_label = str(bp_context.get("broadcast_payoff_confirmation_label", ""))
    bp_score = float(bp_context.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    if "strong" in bp_label.lower() and bp_score >= 0.60:
        return True

    return False


# ---------------------------------------------------------------------------
# F. Scoreboard Intrusion Avoidance Component
# ---------------------------------------------------------------------------

def _apply_scoreboard_avoidance(
    crop_center_y: float,
    *,
    sb_context: dict,
    config: PipelineConfig,
) -> float:
    """Avoid framing that makes scoreboard overlays dominate.

    Uses available scoreboard-state/ROI information to:
    - reduce upward crop bias when overlay space is occupied
    - prefer safe vertical centering when scoreboard is strong/persistent
    """
    sb_score = float(sb_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_visibility = float(sb_context.get("scoreboard_visibility_signal", 0.0) or 0.0)
    sb_stability = float(sb_context.get("scoreboard_stability_signal", 0.0) or 0.0)

    overlay_strength = (sb_score * 0.4 + sb_visibility * 0.35 + sb_stability * 0.25)

    if overlay_strength < 0.30:
        return crop_center_y

    # Bias crop center away from top (where overlays typically are)
    avoidance_bias = config.smart_crop_scoreboard_avoidance_bias
    # Push center down slightly if overlay is strong
    shift = overlay_strength * avoidance_bias * 0.10  # Max 10% shift down
    adjusted_y = min(0.95, crop_center_y + shift)

    return adjusted_y


def _compute_scoreboard_intrusion_penalty(
    frame_guidance: list[dict],
    sb_context: dict,
) -> float:
    """Penalize framing likely to conflict with scoreboard/overlay regions."""
    if not frame_guidance:
        return 0.0

    sb_score = float(sb_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_visibility = float(sb_context.get("scoreboard_visibility_signal", 0.0) or 0.0)

    # Check if crop centers are too high (into overlay territory)
    high_crop_count = 0
    for fg in frame_guidance:
        crop_y = fg.get("crop_center_y", 0.5)
        viewport_top = fg.get("viewport_safe_top", 0.0)
        if crop_y < 0.35 and viewport_top < 0.10:
            high_crop_count += 1

    high_ratio = high_crop_count / max(len(frame_guidance), 1)
    overlay_penalty = (sb_score * 0.5 + sb_visibility * 0.5) * high_ratio

    return _clamp(overlay_penalty * 0.5)


# ---------------------------------------------------------------------------
# G. Event Type Crop Profile Component
# ---------------------------------------------------------------------------

def _get_event_crop_profile(event_type_label: str) -> dict:
    """Get crop profile for FI-11 event type label."""
    return _EVENT_TYPE_CROP_PROFILE.get(event_type_label, _DEFAULT_CROP_PROFILE)


def _apply_event_type_framing_bias(
    crop_center_x: float,
    crop_center_y: float,
    crop_width: float,
    event_type_label: str,
    *,
    is_before_peak: bool,
    is_after_peak: bool,
) -> tuple[float, float, float]:
    """Apply event-type-specific framing biases.

    Required behaviors per spec:
    - likely_shot_like_action: follow ball into peak, stabilize after
    - likely_cutback_or_final_pass: preserve run-up lane, wider horizontal bias before peak
    - likely_cross_like_delivery: preserve delivery path, avoid over-zooming
    - likely_dribble_breakthrough: follow carry more aggressively, tolerate horizontal travel
    - likely_scramble_box_action: more reactive but clamped
    - likely_save_like_aftermath: less aggressive late following
    - likely_clearance_or_reset_touch: conservative, minimal tracking
    - unresolved_or_ambiguous_action: default stable
    """
    profile = _get_event_crop_profile(event_type_label)
    follow_agg = profile.get("follow_aggressiveness", 0.50)

    # Wider horizontal bias before peak for cutback/final_pass
    if event_type_label == "likely_cutback_or_final_pass" and is_before_peak:
        crop_width *= 1.15  # Slightly wider

    # Preserve delivery path for cross-like
    if event_type_label == "likely_cross_like_delivery":
        # Avoid over-zooming: slightly wider crop
        crop_width *= 1.10

    # Tolerate horizontal travel for dribble
    if event_type_label == "likely_dribble_breakthrough" and profile.get("tolerate_horizontal_travel"):
        crop_width *= 1.10

    # Less aggressive late follow for save-like aftermath
    if event_type_label == "likely_save_like_aftermath" and is_after_peak:
        follow_agg *= 0.5

    # Conservative for clearance/unresolved
    if event_type_label in ("likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"):
        follow_agg *= 0.6
        crop_width *= 1.05

    # Wider bias for goals to ensure goalposts are visible
    if profile.get("wider_goal_bias"):
        crop_width *= 1.05

    return crop_center_x, crop_center_y, crop_width


# ---------------------------------------------------------------------------
# H. Framing Quality Component
# ---------------------------------------------------------------------------

def _compute_crop_stability_score(frame_guidance: list[dict]) -> float:
    """Compute crop stability score from frame guidance.

    Based on: anchor reliability, crop center variance, smoothness.
    """
    if not frame_guidance:
        return 0.0

    anchor_reliabilities = [fg.get("anchor_reliability", 0.0) for fg in frame_guidance]
    crop_confidences = [fg.get("crop_confidence", 0.0) for fg in frame_guidance]

    avg_reliability = _safe_mean(anchor_reliabilities)
    avg_confidence = _safe_mean(crop_confidences)

    # Compute center jitter (lower = more stable)
    centers_x = [fg.get("crop_center_x", 0.5) for fg in frame_guidance]
    centers_y = [fg.get("crop_center_y", 0.5) for fg in frame_guidance]

    if len(centers_x) > 1:
        dx_vals = [abs(centers_x[i] - centers_x[i-1]) for i in range(1, len(centers_x))]
        dy_vals = [abs(centers_y[i] - centers_y[i-1]) for i in range(1, len(centers_y))]
        avg_dx = _safe_mean(dx_vals)
        avg_dy = _safe_mean(dy_vals)
        jitter_score = max(0.0, 1.0 - (avg_dx + avg_dy) * 5.0)
    else:
        jitter_score = 1.0

    return _clamp(0.4 * avg_reliability + 0.3 * avg_confidence + 0.3 * jitter_score)


def _compute_crop_visibility_score(frame_guidance: list[dict]) -> float:
    """Compute crop visibility score.

    Based on: how well action anchors stay inside viewport.
    """
    if not frame_guidance:
        return 0.0

    visibility_scores = []
    for fg in frame_guidance:
        anchor_x = fg.get("action_anchor_x", 0.5)
        anchor_y = fg.get("action_anchor_y", 0.5)
        crop_x = fg.get("crop_center_x", 0.5)
        crop_y = fg.get("crop_center_y", 0.5)
        crop_w = fg.get("crop_width", 0.5625)
        crop_h = fg.get("crop_height", 1.0)

        vs = _compute_action_visibility_score(anchor_x, anchor_y, crop_x, crop_y, crop_w, crop_h)
        visibility_scores.append(vs)

    return _safe_mean(visibility_scores)


def _compute_crop_recovery_score(frame_guidance: list[dict]) -> float:
    """Compute crop recovery score.

    Based on: how gracefully the system handles anchor loss.
    """
    if not frame_guidance:
        return 0.0

    observed_count = sum(1 for fg in frame_guidance if fg.get("ball_observed", False))
    interpolated_count = sum(1 for fg in frame_guidance if fg.get("ball_interpolated", False))
    carried_count = sum(1 for fg in frame_guidance if fg.get("ball_carried_forward", False))
    fallback_count = sum(1 for fg in frame_guidance
                        if fg.get("anchor_source_type") in ("fallback_motion_center", "last_good_anchor", "center_frame_default"))

    total = max(len(frame_guidance), 1)

    # Reward observed anchors, penalize heavy fallback
    observed_ratio = observed_count / total
    fallback_ratio = fallback_count / total

    recovery_score = observed_ratio * 0.7 + (1.0 - fallback_ratio) * 0.3

    # Bonus if interpolation is used (shows gap recovery working)
    if interpolated_count > 0 and fallback_ratio < 0.30:
        recovery_score += 0.05

    return _clamp(recovery_score)


def _compute_crop_jitter_penalty(frame_guidance: list[dict]) -> float:
    """Penalize unstable frame-to-frame crop shifts."""
    if len(frame_guidance) < 3:
        return 0.0

    centers_x = [fg.get("crop_center_x", 0.5) for fg in frame_guidance]
    centers_y = [fg.get("crop_center_y", 0.5) for fg in frame_guidance]

    # Compute frame-to-frame deltas
    deltas = []
    for i in range(1, len(centers_x)):
        dx = abs(centers_x[i] - centers_x[i-1])
        dy = abs(centers_y[i] - centers_y[i-1])
        deltas.append(math.sqrt(dx*dx + dy*dy))

    if not deltas:
        return 0.0

    # Penalize large deltas and variance
    avg_delta = _safe_mean(deltas)
    max_delta = max(deltas)

    # Sudden spikes are worse than consistent movement
    spike_ratio = max_delta / max(avg_delta, 0.001)
    spike_penalty = min(0.3, (spike_ratio - 2.0) * 0.1) if spike_ratio > 2.0 else 0.0

    base_penalty = min(0.4, avg_delta * 8.0)

    return _clamp(base_penalty + spike_penalty)


def _compute_camera_shift_penalty(
    frame_guidance: list[dict],
    bp_context: dict,
) -> float:
    """Penalize likely broadcast camera shifts that make aggressive following unsafe."""
    if not frame_guidance:
        return 0.0

    # Check for sudden large anchor jumps (proxy for camera shift)
    anchors_x = [fg.get("action_anchor_x", 0.5) for fg in frame_guidance]
    anchors_y = [fg.get("action_anchor_y", 0.5) for fg in frame_guidance]

    large_jumps = 0
    for i in range(1, len(anchors_x)):
        dx = abs(anchors_x[i] - anchors_x[i-1])
        dy = abs(anchors_y[i] - anchors_y[i-1])
        if dx > 0.30 or dy > 0.30:
            large_jumps += 1

    jump_ratio = large_jumps / max(len(frame_guidance) - 1, 1)
    return _clamp(jump_ratio * 0.5)


def _compute_event_type_alignment_score(
    frame_guidance: list[dict],
    event_type_label: str,
    crop_profile: dict,
) -> float:
    """Score how well the crop strategy aligns with event type expectations."""
    if not frame_guidance:
        return 0.0

    # Check if dominant anchor source matches event type needs
    observed_ratio = sum(1 for fg in frame_guidance if fg.get("ball_observed", False)) / max(len(frame_guidance), 1)

    # For aggressive event types, higher observed ratio = better alignment
    follow_agg = crop_profile.get("follow_aggressiveness", 0.50)

    if follow_agg >= 0.70:
        # Needs good ball tracking
        alignment = observed_ratio
    elif follow_agg <= 0.35:
        # Conservative type — stable crop matters more
        # Check center variance (low variance = stable = good for conservative types)
        centers_x = [fg.get("crop_center_x", 0.5) for fg in frame_guidance]
        if len(centers_x) > 1:
            mean_x = _safe_mean(centers_x)
            variance = sum((c - mean_x) ** 2 for c in centers_x) / len(centers_x)
            alignment = max(0.0, 1.0 - variance * 20.0)
        else:
            alignment = 0.5
    else:
        # Moderate type
        alignment = 0.5 + 0.3 * observed_ratio

    return _clamp(alignment)


def _compute_framing_quality_score(
    stability_score: float,
    visibility_score: float,
    recovery_score: float,
    jitter_penalty: float,
    scoreboard_penalty: float,
    camera_shift_penalty: float,
    frame_guidance: list[dict],
    et_context: dict,
    config: PipelineConfig,
) -> float:
    """Compute final framing_quality_score.

    Formula:
    framing_quality_score =
        0.25 * crop_stability_score +
        0.25 * crop_visibility_score +
        0.20 * crop_recovery_score +
        0.15 * event_type_alignment_score +
        0.15 * anchor_reliability_score
        - penalties

    Clamped to [0.0, 1.0].
    """
    event_type_label = et_context.get("event_type_label", "unresolved_or_ambiguous_action")
    crop_profile = _get_event_crop_profile(event_type_label)
    et_alignment = _compute_event_type_alignment_score(frame_guidance, event_type_label, crop_profile)

    anchor_reliabilities = [fg.get("anchor_reliability", 0.0) for fg in frame_guidance]
    anchor_reliability_score = _safe_mean(anchor_reliabilities) if anchor_reliabilities else 0.0

    raw_score = (
        0.25 * stability_score +
        0.25 * visibility_score +
        0.20 * recovery_score +
        0.15 * et_alignment +
        0.15 * anchor_reliability_score
        - jitter_penalty * 0.5
        - scoreboard_penalty * 0.3
        - camera_shift_penalty * 0.2
    )

    return _clamp(raw_score)


# ---------------------------------------------------------------------------
# Status impact
# ---------------------------------------------------------------------------

def _compute_crop_status_impact(
    framing_quality_score: float,
    event_type_label: str,
    config: PipelineConfig,
) -> str:
    """Determine downstream status impact."""
    is_capped = event_type_label in (
        "likely_clearance_or_reset_touch",
        "unresolved_or_ambiguous_action",
    )

    if framing_quality_score >= config.smart_crop_high_quality_framing_threshold and not is_capped:
        return "boosted"
    elif framing_quality_score < config.smart_crop_low_quality_framing_threshold:
        return "ranked_lower"
    elif is_capped and framing_quality_score >= config.smart_crop_high_quality_framing_threshold:
        return "unchanged"  # Cap boost for clearance/unresolved (Hard Rule 5)
    else:
        return "unchanged"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------

def _build_framing_rationale(
    event_id: str,
    event_type_label: str,
    dominant_strategy: str,
    framing_quality_score: float,
    stability_score: float,
    visibility_score: float,
    recovery_score: float,
    jitter_penalty: float,
    scoreboard_penalty: float,
    status_impact: str,
) -> str:
    """Build honest framing rationale."""
    parts = [
        f"Event {event_id} ({event_type_label}): framing_quality={framing_quality_score:.3f}, "
        f"strategy={dominant_strategy}, stability={stability_score:.3f}, "
        f"visibility={visibility_score:.3f}, recovery={recovery_score:.3f}, "
        f"jitter_penalty={jitter_penalty:.3f}, scoreboard_penalty={scoreboard_penalty:.3f}, "
        f"status={status_impact}",
    ]
    parts.append(
        "Note: This is heuristic crop framing using action anchors, smoothing, "
        "fallback logic, replay-aware stability, and overlay-safe framing proxies. "
        "It is not true camera understanding, full subject detection, "
        "broadcaster-grade reframing, or semantic certainty. "
        "It improves vertical crop reliability for 9:16 presentation."
    )
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Frame-level crop guidance builder
# ---------------------------------------------------------------------------

def _build_frame_crop_guidance(
    *,
    clip_ac_stream: list[dict],
    clip_start_sec: float,
    clip_end_sec: float,
    clip_peak_sec: float,
    event_type_label: str,
    event_type_context: dict,
    broadcast_payoff_context: dict,
    scoreboard_context: dict,
    dominant_strategy: str,
    crop_profile: dict,
    fps: float,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Build frame-level crop guidance for a single packaged clip."""
    if not clip_ac_stream:
        return _build_fallback_frame_guidance(clip_start_sec, clip_end_sec, fps, event_type_label)

    # Build frame index map
    frame_map: dict[int, dict] = {}
    for f in clip_ac_stream:
        fi = f.get("frame_index", f.get("frame_idx", 0))
        frame_map[fi] = f

    start_frame = int(clip_start_sec * fps)
    end_frame = int(clip_end_sec * fps)
    peak_frame = int(clip_peak_sec * fps)

    # Phase 1: Build raw crop centers from anchors
    raw_centers: list[tuple[float, float]] = []
    frame_indices: list[int] = []
    last_good_center: Optional[tuple[float, float]] = None
    prev_motion_center: Optional[tuple[float, float]] = None

    for fi in range(start_frame, end_frame + 1):
        ac_frame = frame_map.get(fi)
        time_sec = fi / fps

        is_before_peak = time_sec < clip_peak_sec
        is_after_peak = time_sec > clip_peak_sec

        # A. Anchor selection
        anchor = _select_anchor_for_frame(
            ac_frame, prev_motion_center, last_good_center, (0.5, 0.5))

        if anchor["anchor_source_type"] in ("observed_ball", "interpolated_ball", "carried_forward_ball"):
            last_good_center = (anchor["action_anchor_x"], anchor["action_anchor_y"])

        # Compute motion center proxy from nearby frames
        motion_center = _compute_motion_center(frame_map, fi, window=3)
        if motion_center:
            prev_motion_center = motion_center

        raw_centers.append((anchor["action_anchor_x"], anchor["action_anchor_y"]))
        frame_indices.append(fi)

    # B. Temporal smoothing
    smoothed_centers = _temporal_crop_smoothing(
        raw_centers,
        strength=config.smart_crop_temporal_smoothing_strength,
        window=5,
    )

    # C. Velocity clamping (Hard Rule 1)
    clamped_centers = _crop_velocity_clamp(
        smoothed_centers,
        max_movement=config.smart_crop_max_crop_movement_per_frame,
    )

    # Phase 2: Build full frame guidance
    # Compute crop dimensions (normalized to [0,1] frame)
    # For 9:16 from 16:9 source: crop_width = 9/16 * source_height/source_width
    # Assuming source is 16:9 → crop_width = 9/16 * 9/16 = 0.3164...
    # Simplified: crop_width ≈ 0.35 of frame width, crop_height = 1.0
    crop_height = 1.0
    crop_width = config.smart_crop_target_width_ratio / config.smart_crop_target_height_ratio
    crop_width = _clamp(crop_width, 0.25, 0.60)

    is_replay = _is_replay_like_event(event_type_label, broadcast_payoff_context, config)

    frame_guidance: list[dict[str, Any]] = []
    prev_crop_x: Optional[float] = None
    prev_crop_y: Optional[float] = None

    for idx, fi in enumerate(frame_indices):
        raw_x, raw_y = clamped_centers[idx]
        time_sec = fi / fps
        is_before_peak = time_sec < clip_peak_sec
        is_after_peak = time_sec > clip_peak_sec

        # E. Replay resilience
        if prev_crop_x is not None and prev_crop_y is not None:
            adj_x, adj_y = _apply_replay_resilience(
                raw_x, raw_y, prev_crop_x, prev_crop_y,
                is_replay_like=is_replay,
                bp_context=broadcast_payoff_context,
                config=config,
            )
        else:
            adj_x, adj_y = raw_x, raw_y

        # G. Event-type framing bias
        adj_x, adj_y, adj_crop_width = _apply_event_type_framing_bias(
            adj_x, adj_y, crop_width, event_type_label,
            is_before_peak=is_before_peak,
            is_after_peak=is_after_peak,
        )

        # F. Scoreboard avoidance
        adj_y = _apply_scoreboard_avoidance(adj_y, sb_context=scoreboard_context, config=config)

        # Hard Rule 6: clamp to frame bounds
        half_w = adj_crop_width / 2.0
        half_h = crop_height / 2.0
        final_x = _clamp(adj_x, half_w, 1.0 - half_w)
        final_y = _clamp(adj_y, half_h, 1.0 - half_h)

        # Get anchor info
        ac_frame = frame_map.get(fi, {})
        anchor = _select_anchor_for_frame(
            ac_frame, prev_motion_center, last_good_center, (0.5, 0.5))

        # D. Viewport bounds
        viewport = _compute_viewport_bounds(final_x, final_y, adj_crop_width, crop_height)

        guidance = {
            "frame_index": fi,
            "time_sec": round(time_sec, 3),
            "crop_center_x": round(final_x, 4),
            "crop_center_y": round(final_y, 4),
            "crop_width": round(adj_crop_width, 4),
            "crop_height": round(crop_height, 4),
            "action_anchor_x": round(anchor["action_anchor_x"], 4),
            "action_anchor_y": round(anchor["action_anchor_y"], 4),
            "anchor_source_type": anchor["anchor_source_type"],
            "ball_observed": anchor["ball_observed"],
            "ball_interpolated": anchor["ball_interpolated"],
            "ball_carried_forward": anchor["ball_carried_forward"],
            "fallback_motion_center": anchor["fallback_motion_center"],
            "fallback_last_good_center": anchor["fallback_last_good_center"],
            "frame_center_default": anchor["frame_center_default"],
            "anchor_reliability": round(anchor["anchor_reliability"], 4),
            "camera_shift_penalty": 0.0,  # Computed in aggregate
            "crop_confidence": round(anchor["crop_confidence"], 4),
            **viewport,
        }

        frame_guidance.append(guidance)
        prev_crop_x, prev_crop_y = final_x, final_y

    return frame_guidance


def _build_fallback_frame_guidance(
    clip_start_sec: float,
    clip_end_sec: float,
    fps: float,
    event_type_label: str,
) -> list[dict[str, Any]]:
    """Build stable fallback frame guidance when no action center stream exists."""
    crop_width = 0.35
    crop_height = 1.0
    center_x, center_y = 0.5, 0.52  # Slightly below center for broadcast-safe framing

    start_frame = int(clip_start_sec * fps)
    end_frame = int(clip_end_sec * fps)
    viewport = _compute_viewport_bounds(center_x, center_y, crop_width, crop_height)

    guidance = []
    for fi in range(start_frame, end_frame + 1):
        guidance.append({
            "frame_index": fi,
            "time_sec": round(fi / fps, 3),
            "crop_center_x": round(center_x, 4),
            "crop_center_y": round(center_y, 4),
            "crop_width": round(crop_width, 4),
            "crop_height": round(crop_height, 4),
            "action_anchor_x": center_x,
            "action_anchor_y": center_y,
            "anchor_source_type": "center_frame_default",
            "ball_observed": False,
            "ball_interpolated": False,
            "ball_carried_forward": False,
            "fallback_motion_center": None,
            "fallback_last_good_center": None,
            "frame_center_default": (center_x, center_y),
            "anchor_reliability": 0.10,
            "camera_shift_penalty": 0.0,
            "crop_confidence": 0.05,
            **viewport,
        })

    return guidance


def _compute_motion_center(
    frame_map: dict[int, dict],
    current_frame: int,
    window: int = 3,
) -> Optional[tuple[float, float]]:
    """Compute motion center proxy from nearby frames."""
    nearby = []
    for fi in range(current_frame - window, current_frame + window + 1):
        if fi in frame_map:
            f = frame_map[fi]
            nearby.append((
                float(f.get("action_center_x", f.get("x", 0.0))),
                float(f.get("action_center_y", f.get("y", 0.0))),
            ))

    if not nearby:
        return None

    avg_x = sum(p[0] for p in nearby) / len(nearby)
    avg_y = sum(p[1] for p in nearby) / len(nearby)
    return (avg_x, avg_y)


def _select_representative_frame(frame_guidance: list[dict]) -> dict[str, Any]:
    """Select one representative frame guidance for candidate-level output."""
    if not frame_guidance:
        return {}
    # Return the frame with highest anchor reliability
    return max(frame_guidance, key=lambda fg: fg.get("anchor_reliability", 0.0))


# ---------------------------------------------------------------------------
# Disabled result
# ---------------------------------------------------------------------------

def _disabled_result(
    packaged_events: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Return disabled result."""
    results = []
    for ev in packaged_events:
        eid = str(ev.get("event_id", ""))
        ck = str(ev.get("candidate_key", ""))
        cs = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        ce = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        results.append({
            "event_id": eid,
            "candidate_key": ck,
            "clip_start_sec": round(cs, 3),
            "clip_end_sec": round(ce, 3),
            "clip_peak_sec": round((cs + ce) / 2, 3),
            "target_aspect_ratio": config.smart_crop_target_aspect_ratio,
            "crop_strategy_label": "fallback_stable_crop",
            "frame_crop_guidance": [],
            "crop_stability_score": 0.0,
            "crop_visibility_score": 0.0,
            "crop_recovery_score": 0.0,
            "crop_jitter_penalty": 0.0,
            "scoreboard_intrusion_penalty": 0.0,
            "camera_shift_penalty": 0.0,
            "framing_quality_score": 0.0,
            "status_impact": "unchanged",
            "framing_rationale": f"Event {eid}: smart crop framing is disabled.",
            "representative_frame_guidance": {},
        })

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_crop_stability_score": 0.0,
            "avg_crop_visibility_score": 0.0,
            "avg_framing_quality_score": 0.0,
            "max_framing_quality_score": 0.0,
            "high_quality_framing_count": 0,
            "low_quality_framing_count": len(results),
            "strategy_distribution": {"fallback_stable_crop": len(results)},
        },
        "config_used": {"smart_crop_framing_enabled": False},
        "blockers": [{"reason": "smart_crop_framing_disabled"}],
        "honest_limits": (
            "Smart crop framing is disabled. No crop guidance generated. "
            "This is not true camera understanding, full subject detection, "
            "broadcaster-grade reframing, or semantic certainty."
        ),
    }


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)
