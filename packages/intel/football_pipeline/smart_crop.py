from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from .config import PipelineConfig


def _target_aspect_ratio(config: PipelineConfig) -> float:
    return float(config.smart_crop_target_width) / float(config.smart_crop_target_height)


def _crop_dimensions(frame_w: int, frame_h: int, config: PipelineConfig) -> tuple[int, int]:
    crop_h = frame_h
    crop_w = min(frame_w, max(1, int(round(crop_h * _target_aspect_ratio(config)))))
    return crop_w, crop_h


def _column_motion_centroid(delta_gray: np.ndarray) -> tuple[Optional[float], float]:
    column_energy = delta_gray.sum(axis=0).astype(np.float64)
    total_energy = float(column_energy.sum())
    if total_energy <= 0:
        return None, 0.0
    indices = np.arange(column_energy.shape[0], dtype=np.float64)
    centroid = float((indices * column_energy).sum() / total_energy)
    mean_motion = float(delta_gray.mean())
    return centroid, mean_motion


def _clamp_center_x(center_x: float, frame_w: int, config: PipelineConfig) -> float:
    frame_center = frame_w / 2.0
    max_shift = float(config.smart_crop_max_horizontal_shift_ratio) * frame_w
    return max(frame_center - max_shift, min(frame_center + max_shift, center_x))


def _resolve_crop_smoothing(config: PipelineConfig) -> float:
    default_cfg = PipelineConfig()
    if config.crop_smoothing_factor != default_cfg.crop_smoothing_factor:
        return float(config.crop_smoothing_factor)
    return float(config.crop_smoothing)


def _resolve_motion_weight(config: PipelineConfig) -> float:
    default_cfg = PipelineConfig()
    if config.crop_motion_weight != default_cfg.crop_motion_weight:
        return float(config.crop_motion_weight)
    return float(config.smart_crop_motion_focus_weight)


def _resolve_center_bias(config: PipelineConfig) -> float:
    default_cfg = PipelineConfig()
    if config.crop_center_bias != default_cfg.crop_center_bias:
        return float(config.crop_center_bias)
    return max(0.0, min(1.0, 1.0 - float(config.smart_crop_motion_focus_weight)))


def _normalize_focus_window(
    focus_window: Optional[dict[str, Any]],
    *,
    duration_seconds: float,
) -> dict[str, float]:
    if not focus_window:
        start_time = max(0.0, duration_seconds * 0.2)
        end_time = min(duration_seconds, duration_seconds * 0.8)
    else:
        start_time = max(0.0, float(focus_window.get("start_time", 0.0)))
        end_time = min(duration_seconds, float(focus_window.get("end_time", duration_seconds)))
    if end_time < start_time:
        end_time = start_time
    return {
        "start_time": round(start_time, 3),
        "end_time": round(end_time, 3),
    }


def _scaled_centroid_to_frame_x(centroid: float, scaled_width: int, frame_w: int) -> float:
    if scaled_width <= 1:
        return frame_w / 2.0
    return (centroid / float(scaled_width - 1)) * float(max(1, frame_w - 1))


def analyze_smart_crop_path(
    clip_path: str | Path,
    *,
    config: PipelineConfig,
    focus_window: Optional[dict[str, Any]] = None,
    action_center_x: Optional[float] = None,
) -> dict[str, Any]:
    clip_path = str(clip_path)
    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open clip for smart crop analysis: {clip_path}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration_seconds = (frame_count / fps) if frame_count > 0 and fps > 0 else 0.0
    crop_w, crop_h = _crop_dimensions(frame_w, frame_h, config)
    scaled_width = min(160, max(2, frame_w))
    scaled_height = min(90, max(2, frame_h))
    smoothing = _resolve_crop_smoothing(config)
    motion_weight = _resolve_motion_weight(config)
    center_bias = _resolve_center_bias(config)
    frame_center = frame_w / 2.0
    focus_window_used = _normalize_focus_window(focus_window, duration_seconds=duration_seconds)
    action_center = frame_center if action_center_x is None else _clamp_center_x(float(action_center_x), frame_w, config)

    frame_stats: list[dict[str, Any]] = []
    prev_small_gray = None
    frame_index = 0
    motion_threshold = float(config.smart_crop_motion_threshold)

    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (scaled_width, scaled_height), interpolation=cv2.INTER_AREA)
        raw_motion_center_x = None
        motion_score = 0.0

        if prev_small_gray is not None:
            delta = cv2.absdiff(small, prev_small_gray)
            centroid, mean_motion = _column_motion_centroid(delta)
            motion_score = round(mean_motion, 4)
            if centroid is not None:
                raw_motion_center_x = _scaled_centroid_to_frame_x(centroid, scaled_width, frame_w)

        timestamp = round(frame_index / fps, 3) if fps > 0 else 0.0
        frame_stats.append(
            {
                "frame_index": frame_index,
                "timestamp": timestamp,
                "motion_score": motion_score,
                "raw_motion_center_x": None if raw_motion_center_x is None else round(raw_motion_center_x, 3),
                "in_focus_window": focus_window_used["start_time"] <= timestamp <= focus_window_used["end_time"],
            }
        )
        prev_small_gray = small
        frame_index += 1

    cap.release()

    if not frame_stats:
        raise RuntimeError(f"No frames were available for smart crop analysis: {clip_path}")

    weighted_motion_centers = []
    for item in frame_stats:
        raw_motion_center_x = item["raw_motion_center_x"]
        motion_score = float(item["motion_score"])
        if raw_motion_center_x is None or motion_score < motion_threshold:
            continue
        weight = motion_score * (1.5 if item["in_focus_window"] else 1.0)
        weighted_motion_centers.append((float(raw_motion_center_x), weight))

    if weighted_motion_centers:
        weight_sum = sum(weight for _center, weight in weighted_motion_centers)
        activity_anchor_x = sum(center * weight for center, weight in weighted_motion_centers) / max(1e-6, weight_sum)
        anchor_strategy = "motion_anchor"
    else:
        activity_anchor_x = action_center
        anchor_strategy = "center_anchor"
    activity_anchor_x = _clamp_center_x(activity_anchor_x, frame_w, config)

    focus_path = []
    prev_center_x = action_center
    fallback_frames = 0
    motion_frames = 0

    for item in frame_stats:
        raw_motion_center_x = item["raw_motion_center_x"]
        motion_score = float(item["motion_score"])
        motion_available = raw_motion_center_x is not None and motion_score >= motion_threshold
        focus_target_x = ((activity_anchor_x * 0.65) + (action_center * 0.35)) if item["in_focus_window"] else activity_anchor_x

        if motion_available:
            motion_frames += 1
            motion_strength = min(1.0, motion_score / max(1.0, motion_threshold * 3.0))
            effective_motion_weight = min(1.0, motion_weight * (0.5 + (0.5 * motion_strength)))
            raw_center_x = (
                effective_motion_weight * float(raw_motion_center_x)
                + (1.0 - effective_motion_weight) * focus_target_x
            )
            strategy = "motion_guided"
        else:
            fallback_frames += 1
            raw_center_x = focus_target_x
            strategy = "focus_anchor"

        raw_center_x = ((1.0 - center_bias) * raw_center_x) + (center_bias * frame_center)
        smoothed_center_x = (smoothing * prev_center_x) + ((1.0 - smoothing) * raw_center_x)
        smoothed_center_x = _clamp_center_x(smoothed_center_x, frame_w, config)
        x1 = int(round(smoothed_center_x - crop_w / 2.0))
        x1 = max(0, min(frame_w - crop_w, x1))
        x2 = x1 + crop_w

        focus_path.append(
            {
                "frame_index": item["frame_index"],
                "timestamp": item["timestamp"],
                "motion_score": round(motion_score, 4),
                "raw_motion_center_x": raw_motion_center_x,
                "activity_anchor_x": round(activity_anchor_x, 3),
                "focus_target_x": round(focus_target_x, 3),
                "raw_center_x": round(raw_center_x, 3),
                "smoothed_center_x": round(smoothed_center_x, 3),
                "crop_box": [int(x1), 0, int(x2), int(crop_h)],
                "fallback_used": not motion_available,
                "tracking_strategy": strategy,
            }
        )
        prev_center_x = smoothed_center_x

    centers = [float(item["smoothed_center_x"]) for item in focus_path]
    min_center = min(centers)
    max_center = max(centers)
    summary = {
        "frame_count": len(focus_path),
        "motion_guided_frames": motion_frames,
        "fallback_frames": fallback_frames,
        "average_center_x": round(sum(centers) / len(centers), 3),
        "min_center_x": round(min_center, 3),
        "max_center_x": round(max_center, 3),
        "dynamic_range_pixels": round(max_center - min_center, 3),
        "crop_width": crop_w,
        "crop_height": crop_h,
        "frame_width": frame_w,
        "frame_height": frame_h,
        "activity_anchor_x": round(activity_anchor_x, 3),
        "anchor_strategy": anchor_strategy,
    }
    return {
        "clip_path": clip_path,
        "crop_mode_used": "motion_guided" if motion_frames > 0 else "fallback_center",
        "output_dimensions": [config.smart_crop_target_width, config.smart_crop_target_height],
        "focus_window_used": focus_window_used,
        "action_center_x": round(action_center, 3),
        "focus_path": focus_path,
        "crop_path_summary": summary,
        "fallback_used": fallback_frames > 0,
        "config_used": {
            "enable_smart_crop": bool(config.enable_smart_crop),
            "crop_smoothing_factor": round(smoothing, 3),
            "crop_motion_weight": round(motion_weight, 3),
            "crop_center_bias": round(center_bias, 3),
            "smart_crop_motion_threshold": motion_threshold,
            "smart_crop_max_horizontal_shift_ratio": float(config.smart_crop_max_horizontal_shift_ratio),
        },
    }


def _crop_frame_to_vertical(
    frame: np.ndarray,
    *,
    crop_box: list[int],
    config: PipelineConfig,
) -> np.ndarray:
    x1, y1, x2, y2 = crop_box
    crop = frame[y1:y2, x1:x2]
    return cv2.resize(
        crop,
        (int(config.smart_crop_target_width), int(config.smart_crop_target_height)),
        interpolation=cv2.INTER_LINEAR,
    )


def export_smart_cropped_clip(
    clip_path: str | Path,
    output_path: str | Path,
    *,
    crop_analysis: dict[str, Any],
    config: PipelineConfig,
) -> str:
    clip_path = str(clip_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open clip for smart crop export: {clip_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    silent_video_path = output_path.with_name(f"{output_path.stem}.silent_tmp.mp4")
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(
        str(silent_video_path),
        fourcc,
        fps,
        (int(config.smart_crop_target_width), int(config.smart_crop_target_height)),
    )

    focus_path = crop_analysis.get("focus_path", [])
    frame_index = 0
    while True:
        ok, frame = cap.read()
        if not ok or frame is None:
            break
        crop_box = focus_path[min(frame_index, len(focus_path) - 1)]["crop_box"]
        vertical_frame = _crop_frame_to_vertical(frame, crop_box=crop_box, config=config)
        writer.write(vertical_frame)
        frame_index += 1

    writer.release()
    cap.release()

    muxed = False
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(silent_video_path),
            "-i",
            clip_path,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        muxed = True
    except Exception:
        silent_video_path.replace(output_path)
    finally:
        try:
            if silent_video_path.exists():
                silent_video_path.unlink()
        except OSError:
            pass

    if not output_path.exists():
        raise RuntimeError(f"Smart-cropped output was not created: {output_path}")
    return "audio_muxed" if muxed else "video_only_fallback"


def build_smart_crop_report(
    *,
    file_used: str,
    crop_results: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "file_used": file_used,
        "cropped_products": crop_results,
    }
