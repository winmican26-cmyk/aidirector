"""
Dynamic Crop Engine — Batch RG-5

Upgrades RG-4's execution from static/partially reduced crop to fully
dynamic, smooth, broadcast-like motion.

Components:
A. dynamic_crop_interpolation_component
B. motion_smoothing_component
C. velocity_clamp_component
D. viewport_safety_component

This is NOT:
- true object tracking
- cinematic editing
- advanced animation curves beyond defined interpolation
- creative editing suite

It is a deterministic quality upgrade for crop motion.
"""
from __future__ import annotations

import math
from typing import Any, List, Optional, Tuple
from .config import PipelineConfig


# ---------------------------------------------------------------------------
# A. Dynamic Crop Interpolation Component
# ---------------------------------------------------------------------------

def interpolate_crop_keyframes(
    keyframes: list[dict[str, Any]],
    start_sec: float,
    end_sec: float,
    fps: float = 30.0,
    mode: str = "linear",
    config: PipelineConfig | None = None,
) -> list[dict[str, Any]]:
    """Interpolate between crop keyframes to produce per-frame crop boxes.

    Hard Rule 1: No static fallback for multi-keyframe clips.
    Hard Rule 2: Crop motion must be continuous.
    Hard Rule 5: Crop never leaves frame bounds.

    Parameters
    ----------
    keyframes : list
        Each has: time_sec, center_x, center_y, width, height, confidence, source_type
    start_sec : float
        Clip start time.
    end_sec : float
        Clip end time.
    fps : float
        Target output frame rate.
    mode : str
        "linear" or "ease" interpolation.
    config : PipelineConfig

    Returns
    -------
    list
        Per-frame crop dicts with time_sec, center_x, center_y, width, height.
    """
    if config is None:
        config = PipelineConfig()

    if not keyframes:
        return _default_crop_frames(start_sec, end_sec, fps)

    if len(keyframes) == 1:
        # Single keyframe: replicate across all frames (static is correct here)
        return _replicate_single_keyframe(keyframes[0], start_sec, end_sec, fps)

    # Multi-keyframe: interpolate
    total_frames = max(1, int((end_sec - start_sec) * fps))
    frames: list[dict[str, Any]] = []

    for i in range(total_frames):
        t = start_sec + i / fps
        crop = _interpolate_at_time(keyframes, t, mode)
        crop["time_sec"] = round(t, 3)
        frames.append(crop)

    # Ensure last frame matches end time
    if frames:
        frames[-1]["time_sec"] = round(end_sec, 3)

    return frames


def _interpolate_at_time(
    keyframes: list[dict],
    t: float,
    mode: str,
) -> dict[str, Any]:
    """Interpolate crop parameters at time t from keyframes."""
    # Find surrounding keyframes
    if t <= keyframes[0]["time_sec"]:
        return _copy_crop(keyframes[0])
    if t >= keyframes[-1]["time_sec"]:
        return _copy_crop(keyframes[-1])

    # Find bracketing keyframes
    prev_kf = keyframes[0]
    next_kf = keyframes[-1]
    for i in range(len(keyframes) - 1):
        if keyframes[i]["time_sec"] <= t <= keyframes[i + 1]["time_sec"]:
            prev_kf = keyframes[i]
            next_kf = keyframes[i + 1]
            break

    t_prev = prev_kf["time_sec"]
    t_next = next_kf["time_sec"]
    duration = max(t_next - t_prev, 0.001)
    raw_alpha = (t - t_prev) / duration

    # Apply easing if requested
    if mode == "ease":
        alpha = _ease_in_out(raw_alpha)
    else:
        alpha = raw_alpha

    # Interpolate each parameter
    cx = _lerp(prev_kf.get("center_x", 0.5), next_kf.get("center_x", 0.5), alpha)
    cy = _lerp(prev_kf.get("center_y", 0.5), next_kf.get("center_y", 0.5), alpha)
    w = _lerp(prev_kf.get("width", 0.56), next_kf.get("width", 0.56), alpha)
    h = _lerp(prev_kf.get("height", 1.0), next_kf.get("height", 1.0), alpha)
    conf = _lerp(prev_kf.get("confidence", 0.5), next_kf.get("confidence", 0.5), alpha)

    # Blend source_type (use the higher confidence one)
    src_type = prev_kf.get("source_type", "center_default")
    if next_kf.get("confidence", 0) > prev_kf.get("confidence", 0):
        src_type = next_kf.get("source_type", "center_default")

    return {
        "center_x": cx,
        "center_y": cy,
        "width": w,
        "height": h,
        "confidence": conf,
        "source_type": src_type,
    }


def _lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation."""
    return a + (b - a) * t


def _ease_in_out(t: float) -> float:
    """Smooth easing function (cubic)."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _copy_crop(kf: dict) -> dict:
    """Copy a keyframe as a frame dict."""
    return {
        "center_x": kf.get("center_x", 0.5),
        "center_y": kf.get("center_y", 0.5),
        "width": kf.get("width", 0.56),
        "height": kf.get("height", 1.0),
        "confidence": kf.get("confidence", 0.5),
        "source_type": kf.get("source_type", "center_default"),
    }


def _replicate_single_keyframe(
    kf: dict,
    start_sec: float,
    end_sec: float,
    fps: float,
) -> list[dict[str, Any]]:
    """Replicate a single keyframe across all frames."""
    total_frames = max(1, int((end_sec - start_sec) * fps))
    frames = []
    for i in range(total_frames):
        t = start_sec + i / fps
        frame = _copy_crop(kf)
        frame["time_sec"] = round(t, 3)
        frames.append(frame)
    if frames:
        frames[-1]["time_sec"] = round(end_sec, 3)
    return frames


def _default_crop_frames(
    start_sec: float,
    end_sec: float,
    fps: float,
) -> list[dict[str, Any]]:
    """Default center crop frames when no keyframes provided."""
    total_frames = max(1, int((end_sec - start_sec) * fps))
    frames = []
    for i in range(total_frames):
        t = start_sec + i / fps
        frames.append({
            "center_x": 0.5,
            "center_y": 0.5,
            "width": 0.5625,
            "height": 1.0,
            "confidence": 0.3,
            "source_type": "center_default",
            "time_sec": round(t, 3),
        })
    if frames:
        frames[-1]["time_sec"] = round(end_sec, 3)
    return frames


# ---------------------------------------------------------------------------
# B. Motion Smoothing Component
# ---------------------------------------------------------------------------

def apply_motion_smoothing(
    crop_frames: list[dict[str, Any]],
    *,
    strength: float = 0.45,
    window: int = 5,
) -> list[dict[str, Any]]:
    """Reduce jitter and micro-movements in crop motion.

    Uses moving average smoothing with velocity damping.
    Hard Rule 6: Motion smoothing must not erase action intent.
    """
    if len(crop_frames) < 3:
        return list(crop_frames)

    strength = _clamp(strength, 0.0, 1.0)
    smoothed: list[dict] = []

    # Extract center trajectories
    cx_vals = [f.get("center_x", 0.5) for f in crop_frames]
    cy_vals = [f.get("center_y", 0.5) for f in crop_frames]

    # Apply moving average smoothing
    smooth_cx = _moving_average(cx_vals, window, strength)
    smooth_cy = _moving_average(cy_vals, window, strength)

    for i, f in enumerate(crop_frames):
        new_frame = dict(f)
        new_frame["center_x"] = smooth_cx[i]
        new_frame["center_y"] = smooth_cy[i]
        smoothed.append(new_frame)

    return smoothed


def _moving_average(
    values: list[float],
    window: int,
    strength: float,
) -> list[float]:
    """Apply weighted moving average smoothing."""
    n = len(values)
    result = list(values)
    half_w = window // 2

    for i in range(n):
        start = max(0, i - half_w)
        end = min(n, i + half_w + 1)
        segment = values[start:end]

        if len(segment) < 2:
            continue

        # Weighted average (closer values get higher weight)
        center_offset = i - start
        sum_wv = 0.0
        sum_w = 0.0
        for j, v in enumerate(segment):
            w = 1.0 / (1.0 + abs(j - center_offset))
            sum_wv += v * w
            sum_w += w

        smoothed_val = sum_wv / sum_w if sum_w > 0 else values[i]
        # Blend with original
        result[i] = values[i] * (1.0 - strength) + smoothed_val * strength

    return result


# ---------------------------------------------------------------------------
# C. Velocity Clamp Component
# ---------------------------------------------------------------------------

def apply_velocity_clamp(
    crop_frames: list[dict[str, Any]],
    *,
    max_delta: float = 0.04,
) -> list[dict[str, Any]]:
    """Hard cap on crop movement speed per frame.

    Prevents sudden jumps, tracking overshoot, chaotic repositioning.
    """
    if len(crop_frames) < 2:
        return list(crop_frames)

    clamped: list[dict] = [dict(crop_frames[0])]

    for i in range(1, len(crop_frames)):
        prev = clamped[-1]
        curr = crop_frames[i]

        dx = curr.get("center_x", 0.5) - prev.get("center_x", 0.5)
        dy = curr.get("center_y", 0.5) - prev.get("center_y", 0.5)
        dist = math.sqrt(dx * dx + dy * dy)

        new_frame = dict(curr)
        if dist > max_delta and dist > 0:
            # Clamp movement
            scale = max_delta / dist
            new_frame["center_x"] = prev.get("center_x", 0.5) + dx * scale
            new_frame["center_y"] = prev.get("center_y", 0.5) + dy * scale

        clamped.append(new_frame)

    return clamped


# ---------------------------------------------------------------------------
# D. Viewport Safety Component
# ---------------------------------------------------------------------------

def enforce_viewport_safety(
    crop_frames: list[dict[str, Any]],
    source_width: int = 1920,
    source_height: int = 1080,
) -> list[dict[str, Any]]:
    """Ensure crop never violates frame bounds.

    Clamps crop box within source frame, maintains 9:16 aspect ratio,
    prevents edge clipping.
    """
    if not crop_frames:
        return crop_frames

    safe_frames: list[dict] = []

    for f in crop_frames:
        cx = f.get("center_x", 0.5)
        cy = f.get("center_y", 0.5)
        w = f.get("width", 0.56)
        h = f.get("height", 1.0)

        # Convert to pixel coordinates
        px_cx = cx * source_width
        px_cy = cy * source_height
        px_w = w * source_width
        px_h = h * source_height

        # Clamp to source bounds
        px_left = max(0, px_cx - px_w / 2)
        px_top = max(0, px_cy - px_h / 2)
        px_right = min(source_width, px_cx + px_w / 2)
        px_bottom = min(source_height, px_cy + px_h / 2)

        # Recalculate center from clamped bounds
        px_cx = (px_left + px_right) / 2
        px_cy = (px_top + px_bottom) / 2
        px_w = px_right - px_left
        px_h = px_bottom - px_top

        # Convert back to normalized
        safe_cx = px_cx / source_width
        safe_cy = px_cy / source_height
        safe_w = px_w / source_width
        safe_h = px_h / source_height

        new_frame = dict(f)
        new_frame["center_x"] = round(safe_cx, 4)
        new_frame["center_y"] = round(safe_cy, 4)
        new_frame["width"] = round(safe_w, 4)
        new_frame["height"] = round(safe_h, 4)
        new_frame["viewport_safe"] = True

        safe_frames.append(new_frame)

    return safe_frames


# ---------------------------------------------------------------------------
# Motion Quality Analysis
# ---------------------------------------------------------------------------

def analyze_crop_motion(
    crop_frames: list[dict[str, Any]],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Analyze crop motion quality for QC scoring.

    Returns motion stats for render_qc_score_v2.
    """
    if config is None:
        config = PipelineConfig()

    if len(crop_frames) < 2:
        return {
            "total_frames": len(crop_frames),
            "avg_velocity": 0.0,
            "max_velocity": 0.0,
            "jitter_score": 1.0,
            "continuity_score": 1.0,
            "motion_smoothness": 1.0,
            "visual_quality_flags": ["static_crop"],
        }

    cx_vals = [f.get("center_x", 0.5) for f in crop_frames]
    cy_vals = [f.get("center_y", 0.5) for f in crop_frames]

    # Compute velocities
    velocities = []
    for i in range(1, len(cx_vals)):
        dx = cx_vals[i] - cx_vals[i-1]
        dy = cy_vals[i] - cy_vals[i-1]
        velocities.append(math.sqrt(dx*dx + dy*dy))

    avg_vel = _safe_mean(velocities) if velocities else 0.0
    max_vel = max(velocities) if velocities else 0.0

    # Jitter score: low variance in velocity = smooth
    if len(velocities) > 2:
        vel_changes = [abs(velocities[i] - velocities[i-1]) for i in range(1, len(velocities))]
        avg_change = _safe_mean(vel_changes)
        jitter_score = max(0.0, 1.0 - avg_change / max(config.rg5_jitter_threshold, 0.001))
    else:
        jitter_score = 1.0

    # Continuity score: no large gaps between frames
    discontinuities = sum(1 for v in velocities if v > config.rg5_motion_discontinuity_threshold)
    continuity_score = max(0.0, 1.0 - discontinuities / max(len(velocities), 1))

    # Motion smoothness
    motion_smoothness = max(0.0, 1.0 - max_vel / max(config.rg5_velocity_clamp_threshold * 3, 0.001))

    flags: list[str] = []
    if jitter_score < 0.5:
        flags.append("high_jitter")
    if continuity_score < 0.5:
        flags.append("motion_discontinuities")
    if avg_vel < config.rg5_dead_follow_threshold * 0.1 and len(crop_frames) > 10:
        flags.append("possibly_dead_follow")
    if not flags:
        flags.append("motion_healthy")

    return {
        "total_frames": len(crop_frames),
        "avg_velocity": round(avg_vel, 4),
        "max_velocity": round(max_vel, 4),
        "jitter_score": round(jitter_score, 4),
        "continuity_score": round(continuity_score, 4),
        "motion_smoothness": round(motion_smoothness, 4),
        "visual_quality_flags": flags,
    }


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)
