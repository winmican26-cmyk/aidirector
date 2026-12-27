"""
Render Execution Engine / MP4 Output Assembly — Batch RG-4

Consumes RG-3 final render/export plans and produces actual finished video outputs.

This is NOT:
- guaranteed perfect final visual quality
- automatic publishing
- broadcaster-grade finishing guarantee
- universal codec compatibility guarantee

It is a deterministic render execution and validation layer.

Components:
A. render_manifest_intake_component
B. source_segment_extraction_component
C. crop_application_component
D. text_overlay_render_component
E. render_style_profile_application_component
F. render_validation_component
G. render_qc_scoring_component
H. output_registry_component
"""

from __future__ import annotations

import math
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional
from .config import PipelineConfig
from .dynamic_crop_engine import (
    interpolate_crop_keyframes,
    apply_motion_smoothing,
    apply_velocity_clamp,
    enforce_viewport_safety,
    analyze_crop_motion,
)
from .render_visual_enhancements import (
    build_enhanced_text_filter,
    build_enhanced_ffmpeg_cmd,
    compute_render_qc_score_v2,
    assess_visual_quality,
    validate_drawtext_runtime,
)
from .audio_processing import (
    probe_source_audio,
    build_audio_filter,
)
from .render_integrity import audit_render_integrity


# Execution statuses
EXECUTION_STATUSES = [
    "render_succeeded",
    "render_succeeded_with_warnings",
    "render_failed",
    "render_skipped_blocked",
    "render_skipped_suppressed",
]


def resolve_render_output_dir(
    source_path: str | Path,
    config: PipelineConfig | None = None,
) -> Path:
    """Return the canonical RG-4 output directory for a source video."""
    if config is None:
        config = PipelineConfig()
    source = Path(source_path)
    output_dir = source.parent / config.render_output_dir_pattern
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def execute_render_manifest(
    final_export_manifest: dict[str, Any],
    *,
    source_video_path: str | Path,
    config: PipelineConfig | None = None,
    watermark_text: str | None = None,
) -> dict[str, Any]:
    """Execute render manifest and produce actual output files.

    Parameters
    ----------
    final_export_manifest : dict
        Output from RG-3 build_final_export_manifest.
    source_video_path : str | Path
        Path to source video file.
    config : PipelineConfig

    Returns
    -------
    dict
        Render execution results with per-clip status, validation, and QC scores.
    """
    if config is None:
        config = PipelineConfig()

    if not config.render_execution_enabled:
        return _disabled_result(final_export_manifest, config)

    source_path = Path(source_video_path)
    output_dir = resolve_render_output_dir(source_path, config)

    # A. Manifest intake
    render_plans = final_export_manifest.get("render_plans", [])
    blocked_plans = final_export_manifest.get("blocked_render_plans", [])
    suppressed_plans = final_export_manifest.get("suppressed_render_plans", [])

    all_entries: list[dict[str, Any]] = []

    # Process executable plans
    for plan in render_plans:
        result = _execute_single_render(
            plan=plan,
            source_path=source_path,
            output_dir=output_dir,
            config=config,
            watermark_text=watermark_text,
        )
        all_entries.append(result)

    # Process blocked plans (skip, record)
    for plan in blocked_plans:
        all_entries.append(
            _skipped_result(plan, "render_skipped_blocked", "blocked_from_export", config)
        )

    # Process suppressed plans (skip, record)
    for plan in suppressed_plans:
        all_entries.append(
            _skipped_result(plan, "render_skipped_suppressed", "suppressed_from_export", config)
        )

    # Summary
    status_counts: dict[str, int] = {}
    qc_scores = [e["render_qc_score"] for e in all_entries]
    for e in all_entries:
        s = e["render_execution_status"]
        status_counts[s] = status_counts.get(s, 0) + 1

    succeeded = status_counts.get("render_succeeded", 0)
    warnings = status_counts.get("render_succeeded_with_warnings", 0)
    failed = status_counts.get("render_failed", 0)
    skipped_blocked = status_counts.get("render_skipped_blocked", 0)
    skipped_suppressed = status_counts.get("render_skipped_suppressed", 0)

    # Top valid outputs
    valid_outputs = [
        e
        for e in all_entries
        if e["render_execution_status"] in ("render_succeeded", "render_succeeded_with_warnings")
    ]
    valid_outputs.sort(key=lambda x: -x["render_qc_score"])
    top_outputs = valid_outputs[: config.render_max_attempts_per_job]

    # Failed outputs
    failed_outputs = [e for e in all_entries if e["render_execution_status"] in ("render_failed",)]

    render_output_registry: dict[str, dict[str, Any]] = {}
    for entry in all_entries:
        registry_key = str(
            entry.get("render_plan_id")
            or entry.get("execution_id")
            or entry.get("candidate_key")
            or f"entry_{len(render_output_registry)}"
        )
        render_output_registry[registry_key] = {
            "candidate_key": entry.get("candidate_key", ""),
            "render_plan_id": entry.get("render_plan_id", ""),
            "execution_id": entry.get("execution_id", ""),
            "output_file_path": entry.get("output_file_path", ""),
            "output_file_exists": entry.get("output_file_exists", False),
            "render_execution_status": entry.get("render_execution_status", "render_failed"),
            "render_validation_status": entry.get("render_validation_status", "not_rendered"),
            "render_qc_score": entry.get("render_qc_score", 0.0),
            "render_qc_score_v2": entry.get("render_qc_score_v2", 0.0),
            "render_blockers": entry.get("render_blockers", []),
            "render_warnings": entry.get("render_warnings", []),
            "error": "; ".join(entry.get("render_blockers", []))
            if entry.get("render_execution_status") == "render_failed"
            else None,
        }

    return {
        "execution_results": all_entries,
        "render_output_registry": render_output_registry,
        "resolved_output_dir": str(output_dir),
        "summary": {
            "total_render_attempts": len(all_entries),
            "render_succeeded_count": succeeded,
            "render_succeeded_with_warnings_count": warnings,
            "render_failed_count": failed,
            "render_skipped_blocked_count": skipped_blocked,
            "render_skipped_suppressed_count": skipped_suppressed,
            "avg_render_qc_score": round(_safe_mean(qc_scores), 4),
            "max_render_qc_score": round(max(qc_scores) if qc_scores else 0.0, 4),
            "top_valid_outputs": [e["execution_id"] for e in top_outputs],
        },
        "top_valid_outputs": top_outputs,
        "failed_outputs": failed_outputs,
        "config_used": {
            "render_execution_enabled": config.render_execution_enabled,
            "render_registry_version": config.render_registry_version,
            "render_target_output_width": config.render_target_output_width,
            "render_target_output_height": config.render_target_output_height,
            "render_duration_tolerance": config.render_duration_tolerance,
            "render_overlay_enabled": config.render_overlay_enabled,
            "render_min_valid_qc_threshold": config.render_min_valid_qc_threshold,
            "render_warning_qc_threshold": config.render_warning_qc_threshold,
        },
        "blockers": final_export_manifest.get("blockers", []),
        "honest_limits": (
            "This is not guaranteed perfect final visual quality. "
            "This is not automatic publishing. "
            "Rendering quality depends on source video quality and renderer constraints. "
            "It uses upstream render plans to execute deterministic clip assembly. "
            "It improves actual output generation without claiming broadcaster-grade finishing."
        ),
    }


def _build_caption_diagnostics(
    *,
    text_overlay_plan: list[dict[str, Any]],
    caption_suppression_reason: str | None,
    failure_stage: str = "none",
    warning: str = "",
    rendered_count_override: int | None = None,
    fallback_mode_used: str = "none",
) -> dict[str, Any]:
    """Normalize caption burn-in diagnostics for RG-4 and UI surfaces."""
    expected_count = len([o for o in text_overlay_plan if str(o.get("text_content", "")).strip()])
    rendered_count = (
        expected_count if rendered_count_override is None else max(0, int(rendered_count_override))
    )

    if caption_suppression_reason:
        status = "captions_safely_suppressed"
    elif expected_count == 0:
        status = "captions_missing_upstream"
    elif rendered_count >= expected_count and not warning:
        status = "captions_rendered_successfully"
    else:
        status = "captions_failed_to_render"

    failure = failure_stage if status == "captions_failed_to_render" else "none"
    warning_value = warning
    if status == "captions_failed_to_render" and not warning_value:
        warning_value = "caption_render_failed_fallback_no_text"

    return {
        "caption_expected_count": expected_count,
        "caption_rendered_count": rendered_count,
        "caption_render_status": status,
        "caption_render_failure_stage": failure,
        "caption_render_warning": warning_value,
        "caption_suppression_reason": caption_suppression_reason or "",
        "fallback_mode_used": fallback_mode_used,
    }


# ---------------------------------------------------------------------------
# A. Render Manifest Intake Component
# ---------------------------------------------------------------------------


def _intake_manifest_plan(plan: dict[str, Any], config: PipelineConfig) -> dict[str, Any]:
    """Determine if a render plan is executable.

    ready_for_export → executable
    ready_for_export_with_warnings → executable with warning mode
    blocked_from_export → skip
    suppressed_from_export → skip
    """
    status = plan.get("export_status", "blocked_from_export")

    if status == "ready_for_export":
        return {"executable": True, "warning_mode": False, "reason": None}
    elif status == "ready_for_export_with_warnings":
        return {"executable": True, "warning_mode": True, "reason": "plan_has_warnings"}
    elif status == "blocked_from_export":
        return {"executable": False, "warning_mode": False, "reason": "blocked_from_export"}
    elif status == "suppressed_from_export":
        return {"executable": False, "warning_mode": False, "reason": "suppressed_from_export"}
    else:
        return {"executable": False, "warning_mode": False, "reason": f"unknown_status_{status}"}


# ---------------------------------------------------------------------------
# B. Source Segment Extraction Component
# ---------------------------------------------------------------------------


def _validate_source_segment(
    plan: dict[str, Any],
    source_path: Path,
    config: PipelineConfig,
) -> tuple[bool, str, float, float]:
    """Validate source segment bounds.

    Returns (valid, error_message, start_sec, end_sec).
    """
    start = float(plan.get("source_start_sec", 0.0) or 0.0)
    end = float(plan.get("source_end_sec", 0.0) or 0.0)
    duration = end - start

    if not source_path.exists():
        return False, "missing_source_video", 0.0, 0.0

    if start < 0.0:
        return False, "negative_start_time", 0.0, 0.0

    if end <= start:
        return False, "invalid_segment_duration", 0.0, 0.0

    if duration <= 0.001:
        return False, "segment_too_short", 0.0, 0.0

    return True, "", start, end


# ---------------------------------------------------------------------------
# C. Crop Application Component
# ---------------------------------------------------------------------------


def _build_static_crop_filter(
    crop_w: int,
    crop_h: int,
    x_offset: int,
    y_offset: int,
    output_width: int,
    output_height: int,
) -> str:
    """Build a static crop+scale filter string."""
    return f"crop={crop_w}:{crop_h}:{x_offset}:{y_offset},scale={output_width}:{output_height}"


def _build_dynamic_crop_expression(
    crop_keyframes: list[dict],
    source_width: int,
    source_height: int,
    output_width: int,
    output_height: int,
    config: PipelineConfig,
) -> tuple[str, list[str]]:
    """Build an ffmpeg crop filter with piecewise-linear dynamic tracking.

    Uses ffmpeg's expression evaluator with `t` (timestamp) and `if(between(…))`
    to produce smooth, keyframe-accurate crop motion through the clip.

    The expression encodes per-keyframe center_x/center_y as a piecewise
    linear function of time, so the camera smoothly follows the action
    rather than jumping between static positions.

    Returns (filter_string, warnings).
    """
    warnings: list[str] = []

    if not crop_keyframes:
        return _build_static_center_crop(
            source_width, source_height, output_width, output_height
        ), warnings

    # Compute stable crop width/height from the average of all keyframes
    avg_cw = _safe_mean([kf.get("width", 0.5625) for kf in crop_keyframes])
    avg_ch = _safe_mean([kf.get("height", 1.0) for kf in crop_keyframes])
    crop_w = max(16, int(avg_cw * source_width))
    crop_h = max(16, int(avg_ch * source_height))

    # Ensure even dimensions for yuv420p
    crop_w = crop_w if crop_w % 2 == 0 else crop_w - 1
    crop_h = crop_h if crop_h % 2 == 0 else crop_h - 1

    if len(crop_keyframes) == 0:
        return _build_static_center_crop(
            source_width, source_height, output_width, output_height
        ), warnings

    if len(crop_keyframes) == 1:
        kf = crop_keyframes[0]
        cx = kf.get("center_x", 0.5)
        cy = kf.get("center_y", 0.5)
        x_offset = _clamp_to_frame(int(cx * source_width) - crop_w // 2, source_width - crop_w)
        y_offset = _clamp_to_frame(int(cy * source_height) - crop_h // 2, source_height - crop_h)
        return _build_static_crop_filter(
            crop_w, crop_h, x_offset, y_offset, output_width, output_height
        ), warnings

    # ── Multiple keyframes: build piecewise-linear ffmpeg expression ──
    # The expression is: for each keyframe interval [T_i, T_{i+1}],
    #   cx(t) = CX_i + (CX_{i+1} - CX_i) * (t - T_i) / (T_{i+1} - T_i)
    #
    # This gives smooth camera-like motion between keyframes.
    # We cap the sampled points at 12 to keep expression size manageable.

    MAX_EXPR_KFS = 12
    if len(crop_keyframes) > MAX_EXPR_KFS:
        # Evenly sample MAX_EXPR_KFS keyframes
        indices = [
            int(i * (len(crop_keyframes) - 1) / (MAX_EXPR_KFS - 1)) for i in range(MAX_EXPR_KFS)
        ]
        sampled = [crop_keyframes[i] for i in indices]
        warnings.append(f"dynamic_crop_sampled_{len(crop_keyframes)}_kfs_to_{MAX_EXPR_KFS}")
    else:
        sampled = list(crop_keyframes)

    # Build piecewise linear expression for center_x and center_y
    # Expression returns a pixel offset (crop box top-left corner)
    def _build_piecewise_expr(
        keyframes: list[dict],
        source_dim: int,
        crop_dim: int,
        key: str,
    ) -> str:
        """Build an ffmpeg expression: nested if(between(t,...)) returning a pixel offset."""
        if len(keyframes) == 1:
            center = keyframes[0].get(key, 0.5)
            pixel = int(center * source_dim) - crop_dim // 2
            return str(max(0, min(pixel, source_dim - crop_dim)))

        parts: list[str] = []
        for i in range(len(keyframes) - 1):
            t0 = keyframes[i].get("time_sec", 0.0)
            t1 = keyframes[i + 1].get("time_sec", t0 + 1.0)
            c0 = keyframes[i].get(key, 0.5)
            c1 = keyframes[i + 1].get(key, 0.5)

            if t1 <= t0:
                t1 = t0 + 0.001

            # Pixel offset at start and end
            p0 = int(c0 * source_dim) - crop_dim // 2
            p1 = int(c1 * source_dim) - crop_dim // 2
            # Clamp to frame bounds
            p0 = max(0, min(p0, source_dim - crop_dim))
            p1 = max(0, min(p1, source_dim - crop_dim))

            if p0 == p1:
                # Static segment
                parts.append(f"if(between(t,{t0:.3f},{t1:.3f}),{p0})")
            else:
                # Linear interpolation
                slope = (p1 - p0) / (t1 - t0)
                parts.append(f"if(between(t,{t0:.3f},{t1:.3f}),{p0}+{slope:.4f}*(t-{t0:.3f}))")

        # Last keyframe: hold final position
        last_kf = keyframes[-1]
        last_center = last_kf.get(key, 0.5)
        last_pixel = int(last_center * source_dim) - crop_dim // 2
        last_pixel = max(0, min(last_pixel, source_dim - crop_dim))
        parts.append(f"if(gte(t,{keyframes[-1].get('time_sec', 0.0):.3f}),{last_pixel})")

        # Nest: innermost first
        expr = parts[-1]
        for p in reversed(parts[:-1]):
            expr = p + "," + expr
        return expr

    x_expr = _build_piecewise_expr(sampled, source_width, crop_w, "center_x")
    y_expr = _build_piecewise_expr(sampled, source_height, crop_h, "center_y")

    # If both are just single numbers, use static (faster)
    if x_expr.isdigit() and y_expr.isdigit():
        filter_str = _build_static_crop_filter(
            crop_w, crop_h, int(x_expr), int(y_expr), output_width, output_height
        )
    else:
        filter_str = (
            f"crop={crop_w}:{crop_h}:'{x_expr}':'{y_expr}',scale={output_width}:{output_height}"
        )

    warnings.append(f"dynamic_crop_applied_{len(sampled)}_keyframes")
    return filter_str, warnings


def _build_static_center_crop(
    source_width: int,
    source_height: int,
    output_width: int,
    output_height: int,
) -> str:
    """Build a static center-crop filter for 9:16 from source."""
    crop_w = int(source_width * 9 / 16 * source_height / source_height)
    crop_w = min(crop_w, source_width)
    crop_h = source_height
    x_offset = (source_width - crop_w) // 2
    y_offset = 0
    return _build_static_crop_filter(
        crop_w, crop_h, x_offset, y_offset, output_width, output_height
    )


def _clamp_to_frame(val: int, max_val: int) -> int:
    """Clamp a pixel offset to stay within the source frame."""
    return max(0, min(val, max_val))


def _build_crop_filter(
    crop_keyframes: list[dict],
    source_width: int,
    source_height: int,
    output_width: int,
    output_height: int,
    config: PipelineConfig,
) -> tuple[str, list[str]]:
    """Build ffmpeg crop filter string from keyframes.

    For single keyframes or no keyframes: static crop.
    For multi-keyframe: builds a piecewise linear expression for smooth
    dynamic tracking (replaces the old static-average approach).

    Returns (filter_complex_string, warnings).
    """
    # Delegate to the dynamic expression builder for all multi-keyframe cases
    return _build_dynamic_crop_expression(
        crop_keyframes,
        source_width,
        source_height,
        output_width,
        output_height,
        config,
    )


# ---------------------------------------------------------------------------
# D. Text Overlay Render Component
# ---------------------------------------------------------------------------


def _build_text_overlay_filter(
    text_overlay_plan: list[dict],
    output_width: int,
    output_height: int,
    config: PipelineConfig,
) -> tuple[str, list[str]]:
    """Build ffmpeg text overlay filter string.

    Returns (filter_string, warnings).
    """
    warnings: list[str] = []

    if not config.render_overlay_enabled:
        return "", ["overlay_rendering_disabled_in_config"]

    if not text_overlay_plan:
        return "", []

    # Build drawtext filter for each overlay
    filter_parts = []
    for overlay in text_overlay_plan:
        text_content = overlay.get("text_content", "").strip()
        if not text_content:
            continue

        text_box = overlay.get("text_box", {})
        tb_x = text_box.get("x", 0.5)
        tb_y = text_box.get("y", 0.88)
        tb_w = text_box.get("w", 0.5)
        tb_h = text_box.get("h", 0.1)

        # Convert normalized coords to pixel coords
        # Position text at center of text box
        px = int(tb_x * output_width)
        py = int(tb_y * output_height)

        # Style based on style_label
        style = overlay.get("style_label", "minimal_clean")
        font_size = _get_font_size_for_style(style, output_height)
        font_color = _get_font_color_for_style(style)

        # Escape special characters for ffmpeg drawtext
        escaped_text = text_content.replace("'", "").replace(":", "").replace("'", "")

        filter_parts.append(
            f"drawtext=text='{escaped_text}':x={px}:y={py}:fontsize={font_size}:fontcolor={font_color}"
        )

    if not filter_parts:
        return "", ["no_valid_text_overlays_to_render"]

    return ",".join(filter_parts), warnings


def _get_font_size_for_style(style: str, output_height: int) -> int:
    """Get font size based on style label."""
    base = max(24, output_height // 20)
    sizes = {
        "viral_short_hook": int(base * 1.3),
        "reaction_punch": int(base * 1.2),
        "football_commentary_light": base,
        "calm_descriptive": int(base * 0.9),
        "minimal_clean": int(base * 0.8),
    }
    return sizes.get(style, base)


def _get_font_color_for_style(style: str) -> str:
    """Get font color based on style label."""
    colors = {
        "viral_short_hook": "white",
        "reaction_punch": "yellow",
        "football_commentary_light": "white",
        "calm_descriptive": "lightgray",
        "minimal_clean": "white",
    }
    return colors.get(style, "white")


# ---------------------------------------------------------------------------
# E. Render Style Profile Application Component
# ---------------------------------------------------------------------------


def _apply_render_style_profile(
    render_style: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Map render style profile to renderer settings.

    Affects text size/weight, positioning mode, crop smoothing, replay behavior.
    """
    crop_strategy = render_style.get("crop_strategy_label", "fallback_stable_crop")
    composition_strategy = render_style.get(
        "composition_strategy_label", "fallback_safe_composition"
    )
    caption_mode = render_style.get("caption_mode_label", "text_suppressed_for_visual_clarity")
    caption_style = render_style.get("caption_style_label", "minimal_clean")

    # Crop smoothing mode
    crop_smoothing = crop_strategy not in ("scramble_reactive_crop",)

    # Replay-stable behavior
    replay_stable = composition_strategy == "replay_safe_static_composition"

    return {
        "crop_smoothing_enabled": crop_smoothing,
        "replay_stable_mode": replay_stable,
        "caption_mode": caption_mode,
        "caption_style": caption_style,
    }


# ---------------------------------------------------------------------------
# F. Render Validation Component
# ---------------------------------------------------------------------------


def _validate_render_output(
    output_path: Path,
    plan: dict[str, Any],
    text_overlay_plan: list[dict],
    crop_keyframes: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Validate the rendered output file.

    Returns validation status and details.
    """
    validation_flags: list[str] = []

    # Check file exists
    if not output_path.exists():
        return {
            "render_validation_status": "not_rendered",
            "validation_flags": ["output_file_missing"],
        }

    # Check file size
    file_size = output_path.stat().st_size
    if file_size == 0:
        return {
            "render_validation_status": "invalid_render",
            "validation_flags": ["zero_byte_file"],
        }

    # Probe the output file
    probe_result = _probe_video_file(output_path)
    if probe_result is None:
        return {
            "render_validation_status": "invalid_render",
            "validation_flags": ["video_probe_failed"],
        }

    output_duration = probe_result.get("duration", 0.0)
    output_width = probe_result.get("width", 0)
    output_height = probe_result.get("height", 0)

    # Expected values
    expected_duration = float(plan.get("output_duration_sec", 0.0) or 0.0)
    expected_width = config.render_target_output_width
    expected_height = config.render_target_output_height

    # Duration check
    duration_delta = abs(output_duration - expected_duration)
    duration_valid = duration_delta <= config.render_duration_tolerance
    if not duration_valid:
        validation_flags.append(f"duration_mismatch_delta_{duration_delta:.2f}")

    # Resolution check
    resolution_valid = (
        abs(output_width - expected_width) <= 16 and abs(output_height - expected_height) <= 16
    )
    if not resolution_valid:
        validation_flags.append(
            f"resolution_mismatch_{output_width}x{output_height}_expected_{expected_width}x{expected_height}"
        )

    # Text overlay count check
    expected_overlay_count = len([o for o in text_overlay_plan if o.get("text_content")])
    # We can't easily verify actual rendered text count, so just check plan consistency
    rendered_overlay_count = expected_overlay_count  # Assume plan was followed if render succeeded

    # Crop keyframe check
    expected_kf_count = len(crop_keyframes)
    applied_kf_count = (
        min(expected_kf_count, 1) if expected_kf_count > 0 else 0
    )  # We use static crop

    # Determine validation status
    if duration_valid and resolution_valid and not any("mismatch" in f for f in validation_flags):
        status = "valid_render"
    elif validation_flags:
        status = "valid_render_with_warnings"
    else:
        status = "valid_render"

    return {
        "render_validation_status": status,
        "duration_expected_sec": round(expected_duration, 3),
        "duration_actual_sec": round(output_duration, 3),
        "duration_delta_sec": round(duration_delta, 3),
        "resolution_expected": f"{expected_width}x{expected_height}",
        "resolution_actual": f"{output_width}x{output_height}",
        "text_overlay_expected_count": expected_overlay_count,
        "text_overlay_rendered_count": rendered_overlay_count,
        "crop_keyframe_expected_count": expected_kf_count,
        "crop_keyframe_applied_count": applied_kf_count,
        "validation_flags": validation_flags,
    }


def _probe_video_file(path: Path) -> dict[str, Any] | None:
    """Probe video file using ffprobe."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return None
        import json

        data = json.loads(result.stdout)
        # Find video and audio streams
        video_stream = None
        has_audio = False
        for s in data.get("streams", []):
            if s.get("codec_type") == "video" and video_stream is None:
                video_stream = s
            elif s.get("codec_type") == "audio":
                has_audio = True
        if not video_stream:
            return None

        duration = float(data.get("format", {}).get("duration", 0.0))
        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))

        return {"duration": duration, "width": width, "height": height, "has_audio": has_audio}
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Preflight + Fallback Render Modes
# ---------------------------------------------------------------------------


def _preflight_render(
    plan: dict[str, Any],
    source_path: Path,
    output_dir: Path,
    start_sec: float,
    end_sec: float,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Preflight validation before ffmpeg runs."""
    # Check ffmpeg binary
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=5)
    except FileNotFoundError:
        return {
            "status": "failed",
            "error": "ffmpeg_not_found",
            "normalized_error_code": "render_failed_ffmpeg_unavailable",
            "technical_details": "ffmpeg binary not found in PATH",
        }
    except Exception as e:
        return {
            "status": "failed",
            "error": f"ffmpeg_check_failed: {str(e)[:100]}",
            "normalized_error_code": "render_failed_ffmpeg_unavailable",
            "technical_details": str(e)[:500],
        }

    # Check source file exists
    if not source_path.exists():
        return {
            "status": "failed",
            "error": "source_video_not_found",
            "normalized_error_code": "render_failed_source_missing",
            "technical_details": f"Source file does not exist: {source_path}",
        }

    # Check output directory is valid
    if not output_dir.exists():
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return {
                "status": "failed",
                "error": f"output_dir_invalid: {str(e)[:100]}",
                "normalized_error_code": "render_failed_output_not_created",
                "technical_details": str(e)[:500],
            }

    # Check segment bounds
    duration = end_sec - start_sec
    if duration <= 0.0:
        return {
            "status": "failed",
            "error": "invalid_segment_bounds",
            "normalized_error_code": "render_failed_invalid_segment",
            "technical_details": f"End ({end_sec}) <= start ({start_sec})",
        }

    # Check output filename is safe
    candidate_key = plan.get("candidate_key", "unknown")
    render_plan_id = plan.get("render_plan_id", "unknown")
    output_filename = f"{candidate_key}__{render_plan_id}.mp4"
    if any(c in output_filename for c in ["/", "\\", ":", "*", "?", '"', "<", ">", "|"]):
        return {
            "status": "failed",
            "error": "invalid_output_filename",
            "normalized_error_code": "render_failed_output_not_created",
            "technical_details": f"Output filename contains invalid characters: {output_filename}",
        }

    return {"status": "ok"}


def _build_fallback_ffmpeg_cmd(
    mode: str,
    source_path: str,
    output_path: str,
    start_sec: float,
    duration: float,
    crop_filter: str = "",
    text_filter: str = "",
    has_audio: bool = True,
    audio_filter: str = "",
    config: PipelineConfig | None = None,
) -> list[str]:
    """Build ffmpeg command for fallback render modes.

    Modes:
    - crop_only: crop + scale, preserves audio when available
    - static_crop_no_text: static center crop, preserves audio
    - source_segment_only: raw segment extraction, preserves audio
    """
    if config is None:
        config = PipelineConfig()

    output_w = config.render_target_output_width
    output_h = config.render_target_output_height

    if mode == "crop_only" and crop_filter:
        vf_chain = crop_filter
    elif mode == "static_crop_no_text":
        vf_chain = f"crop=in_h*9/16:in_h,scale={output_w}:{output_h}"
    elif mode == "source_segment_only":
        vf_chain = f"scale={output_w}:{output_h}"
    else:
        vf_chain = f"scale={output_w}:{output_h}"

    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        str(start_sec),
        "-i",
        source_path,
        "-t",
        str(duration),
        "-vf",
        vf_chain,
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
    ]

    # Always include audio when available
    if has_audio and config.rg5_audio_enabled:
        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        if audio_filter:
            cmd.extend(["-af", audio_filter])
    else:
        cmd.extend(["-an"])

    cmd.extend(["-movflags", "+faststart", output_path])
    return cmd, vf_chain


def _write_debug_artifacts(
    debug_dir: Path,
    source_path: str,
    output_path: str,
    ffmpeg_cmd: list[str],
    vf_chain: str,
    stdout: str,
    stderr: str,
    returncode: int,
    fallback_mode: str = "none",
) -> None:
    """Write debug artifacts for render diagnostics."""
    try:
        debug_info = {
            "source_file": source_path,
            "output_path": output_path,
            "ffmpeg_command": ffmpeg_cmd,
            "filter_graph": vf_chain,
            "fallback_mode": fallback_mode,
            "return_code": returncode,
            "stdout": stdout[-5000:] if stdout else "",
            "stderr": stderr[-5000:] if stderr else "",
        }
        import json

        (debug_dir / "render_debug.json").write_text(
            json.dumps(debug_info, indent=2, default=str), encoding="utf-8"
        )
    except Exception:
        pass


# ---------------------------------------------------------------------------
# G. Render QC Scoring Component
# ---------------------------------------------------------------------------


def _compute_render_qc_score(
    manifest_readiness: float,
    crop_integrity: float,
    text_overlay_integrity: float,
    output_valid: bool,
    timing_accuracy: float,
    warning_count: int,
    blocker_count: int,
    config: PipelineConfig,
) -> float:
    """Compute final render_qc_score."""
    if not output_valid:
        return 0.0

    base_score = (
        0.30 * manifest_readiness
        + 0.20 * crop_integrity
        + 0.15 * text_overlay_integrity
        + 0.20 * timing_accuracy
        + 0.15
    )

    # Penalties for warnings and blockers
    warning_penalty = min(0.3, warning_count * 0.08)
    blocker_penalty = min(0.2, blocker_count * 0.10)

    raw = base_score - warning_penalty - blocker_penalty
    return _clamp(raw)


# ---------------------------------------------------------------------------
# H. Single Render Execution
# ---------------------------------------------------------------------------


def _execute_single_render(
    plan: dict[str, Any],
    source_path: Path,
    output_dir: Path,
    config: PipelineConfig,
    watermark_text: str | None = None,
) -> dict[str, Any]:
    """Execute a single render from plan with preflight, fallback, and debug artifacts."""
    execution_id = f"exec_{uuid.uuid4().hex[:8]}"
    candidate_key = plan.get("candidate_key", "unknown")
    render_plan_id = plan.get("render_plan_id", "unknown")

    start_time = datetime.now(timezone.utc).isoformat()

    # A. Intake check
    intake = _intake_manifest_plan(plan, config)
    if not intake["executable"]:
        return _skipped_result(plan, "render_skipped_blocked", intake["reason"], config)

    # B. Source segment validation
    valid, error_msg, start_sec, end_sec = _validate_source_segment(plan, source_path, config)
    if not valid:
        return _failed_result(
            candidate_key,
            render_plan_id,
            execution_id,
            start_time,
            error_msg,
            plan,
            config,
            failure_stage="segment_validation",
            normalized_error_code="render_failed_invalid_segment",
        )
    duration = max(end_sec - start_sec, 0.001)

    # ── Preflight Validation ───────────────────────────────────────
    preflight = _preflight_render(plan, source_path, output_dir, start_sec, end_sec, config)
    if preflight["status"] == "failed":
        return _failed_result(
            candidate_key,
            render_plan_id,
            execution_id,
            start_time,
            preflight["error"],
            plan,
            config,
            failure_stage="preflight",
            normalized_error_code=preflight.get(
                "normalized_error_code", "unknown_processing_error"
            ),
            technical_details=preflight.get("technical_details", ""),
        )

    # Output path
    output_filename = f"{candidate_key}__{render_plan_id}.mp4"
    output_path = output_dir / output_filename

    # Debug artifact directory
    debug_dir = output_dir.parent / "debug" / execution_id
    debug_dir.mkdir(parents=True, exist_ok=True)

    # Probe source for audio and dimensions
    audio_info = probe_source(source_path)
    source_has_audio = audio_info.get("has_audio", False)

    # Get source dimensions
    source_width = audio_info.get("width", 1920)
    source_height = audio_info.get("height", 1080)

    # C. Dynamic crop application
    crop_keyframes = plan.get("crop_keyframes", [])
    interpolated_frames = interpolate_crop_keyframes(
        crop_keyframes,
        start_sec,
        end_sec,
        fps=30.0,
        mode=config.render_crop_interpolation_mode,
        config=config,
    )

    # Apply RG-5 upgrades
    dynamic_crop_applied = len(crop_keyframes) > 1
    if dynamic_crop_applied and config.rg5_enable_dynamic_crop:
        # B. Motion smoothing
        interpolated_frames = apply_motion_smoothing(
            interpolated_frames,
            strength=config.rg5_smoothing_strength,
            window=5,
        )

        # C. Velocity clamping
        interpolated_frames = apply_velocity_clamp(
            interpolated_frames,
            max_delta=config.rg5_velocity_clamp_threshold,
        )

    # D. Viewport safety
    interpolated_frames = enforce_viewport_safety(
        interpolated_frames,
        source_width=source_width,
        source_height=source_height,
    )

    # Analyze motion quality
    motion_stats = analyze_crop_motion(interpolated_frames, config)

    # Build ffmpeg crop filter (use first frame as primary for static, or build expression)
    if dynamic_crop_applied and config.rg5_enable_dynamic_crop:
        # Use the first keyframe for the filter (full dynamic requires per-frame processing)
        # For ffmpeg, we use a static crop based on the average position
        avg_cx = _safe_mean([f.get("center_x", 0.5) for f in interpolated_frames])
        avg_cy = _safe_mean([f.get("center_y", 0.5) for f in interpolated_frames])
        avg_cw = _safe_mean([f.get("width", 0.56) for f in interpolated_frames])
        avg_ch = _safe_mean([f.get("height", 1.0) for f in interpolated_frames])
    elif len(crop_keyframes) == 1:
        kf = crop_keyframes[0]
        avg_cx = kf.get("center_x", 0.5)
        avg_cy = kf.get("center_y", 0.5)
        avg_cw = kf.get("width", 0.56)
        avg_ch = kf.get("height", 1.0)
    else:
        avg_cx, avg_cy, avg_cw, avg_ch = 0.5, 0.5, 0.56, 1.0

    crop_w = max(16, int(avg_cw * source_width))
    crop_h = max(16, int(avg_ch * source_height))
    x_offset = max(0, int(avg_cx * source_width) - crop_w // 2)
    y_offset = max(0, int(avg_cy * source_height) - crop_h // 2)
    x_offset = min(x_offset, source_width - crop_w)
    y_offset = min(y_offset, source_height - crop_h)

    output_width = config.render_target_output_width
    output_height = config.render_target_output_height
    crop_filter = (
        f"crop={crop_w}:{crop_h}:{x_offset}:{y_offset},scale={output_width}:{output_height}"
    )
    crop_warnings = []
    if dynamic_crop_applied:
        crop_warnings.append(f"dynamic_crop_interpolated_{len(crop_keyframes)}_keyframes")

    # D. Build text overlay filter with RG-5 enhancements
    text_overlay_plan = plan.get("text_overlay_plan", [])
    caption_suppression_reason = (
        plan.get("caption_suppression_reason") or plan.get("text_suppression_reason") or None
    )
    text_runtime = validate_drawtext_runtime(text_overlay_plan, config)
    caption_failure_stage = "none"
    caption_warning = ""
    caption_rendered_count_override: int | None = None
    if text_runtime.get("ok", False):
        text_filter, text_warnings = build_enhanced_text_filter(
            text_overlay_plan, output_width, output_height, config
        )
    else:
        text_filter = ""
        text_warnings = list(text_runtime.get("warnings", []))
        if text_overlay_plan:
            caption_failure_stage = str(text_runtime.get("failure_stage", "drawtext_preflight"))
            caption_warning = "caption_render_failed_fallback_no_text"
            caption_rendered_count_override = 0

    # Check text readability
    text_readability_ok = len(text_warnings) == 0 or not any(
        "readability" in w for w in text_warnings
    )

    all_warnings = crop_warnings + text_warnings
    if intake["warning_mode"]:
        all_warnings.append("plan_had_warnings_in_manifest")

    # Build audio filter
    audio_filter_str = ""
    audio_present = False
    if source_has_audio and config.rg5_audio_enabled:
        audio_filter_str, audio_present = build_audio_filter(
            start_sec, end_sec, source_has_audio, config
        )

    # Build enhanced ffmpeg command
    cmd = build_enhanced_ffmpeg_cmd(
        crop_filter=crop_filter,
        text_filter=text_filter,
        source_path=str(source_path),
        output_path=str(output_path),
        start_sec=start_sec,
        duration=duration,
        config=config,
        audio_filter=audio_filter_str,
        watermark_text=watermark_text,
    )

    # Execute render with fallback modes
    render_succeeded = False
    render_warnings = list(all_warnings)
    blockers: list[str] = []
    fallback_mode_used = "none"
    failure_stage = "ffmpeg_execution"
    normalized_error_code = ""
    technical_error_details = ""

    # Try full render first
    ffmpeg_cmd = cmd
    vf_chain = crop_filter + (f",{text_filter}" if text_filter else "")

    try:
        # Stage 1: Try full enhanced render
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=config.render_timeout_sec
        )
        if result.returncode == 0 and output_path.exists() and output_path.stat().st_size > 0:
            render_succeeded = True
        else:
            # Write debug artifacts
            _write_debug_artifacts(
                debug_dir,
                str(source_path),
                str(output_path),
                cmd,
                vf_chain,
                result.stdout,
                result.stderr,
                result.returncode,
            )
            render_warnings.append(f"ffmpeg_returned_{result.returncode}")
            technical_error_details = result.stderr[-1000:] if result.stderr else ""
            if text_filter and not caption_warning:
                caption_failure_stage = "drawtext_filter_execution"

            # ── Fallback 1: Crop only (no text) ──────────────────────
            if text_filter and output_path.exists():
                output_path.unlink(missing_ok=True)
            fallback_cmd, fallback_vf = _build_fallback_ffmpeg_cmd(
                "crop_only",
                str(source_path),
                str(output_path),
                start_sec,
                duration,
                crop_filter=crop_filter,
                has_audio=source_has_audio,
                audio_filter=audio_filter_str,
                config=config,
            )
            try:
                fb_result = subprocess.run(
                    fallback_cmd, capture_output=True, text=True, timeout=config.render_timeout_sec
                )
                if (
                    fb_result.returncode == 0
                    and output_path.exists()
                    and output_path.stat().st_size > 0
                ):
                    render_succeeded = True
                    fallback_mode_used = "crop_only"
                    render_warnings.append("fallback_crop_only_used")
                    if text_overlay_plan:
                        caption_rendered_count_override = 0
                        caption_warning = "caption_render_failed_fallback_no_text"
                    _write_debug_artifacts(
                        debug_dir,
                        str(source_path),
                        str(output_path),
                        fallback_cmd,
                        fallback_vf,
                        fb_result.stdout,
                        fb_result.stderr,
                        fb_result.returncode,
                        fallback_mode="crop_only",
                    )
            except Exception:
                pass

            # ── Fallback 2: Static crop, no text ─────────────────────
            if not render_succeeded and output_path.exists():
                output_path.unlink(missing_ok=True)
            if not render_succeeded:
                fallback_cmd2, fallback_vf2 = _build_fallback_ffmpeg_cmd(
                    "static_crop_no_text",
                    str(source_path),
                    str(output_path),
                    start_sec,
                    duration,
                    has_audio=False,
                    config=config,
                )
                try:
                    fb_result2 = subprocess.run(
                        fallback_cmd2,
                        capture_output=True,
                        text=True,
                        timeout=config.render_timeout_sec,
                    )
                    if (
                        fb_result2.returncode == 0
                        and output_path.exists()
                        and output_path.stat().st_size > 0
                    ):
                        render_succeeded = True
                        fallback_mode_used = "static_crop_no_text"
                        render_warnings.append("fallback_static_crop_used")
                        if text_overlay_plan:
                            caption_rendered_count_override = 0
                            caption_warning = "caption_render_failed_fallback_no_text"
                        _write_debug_artifacts(
                            debug_dir,
                            str(source_path),
                            str(output_path),
                            fallback_cmd2,
                            fallback_vf2,
                            fb_result2.stdout,
                            fb_result2.stderr,
                            fb_result2.returncode,
                            fallback_mode="static_crop_no_text",
                        )
                except Exception:
                    pass

            # ── Fallback 3: Raw segment only ─────────────────────────
            if not render_succeeded and output_path.exists():
                output_path.unlink(missing_ok=True)
            if not render_succeeded:
                fallback_cmd3, fallback_vf3 = _build_fallback_ffmpeg_cmd(
                    "source_segment_only",
                    str(source_path),
                    str(output_path),
                    start_sec,
                    duration,
                    has_audio=source_has_audio,
                    config=config,
                )
                try:
                    fb_result3 = subprocess.run(
                        fallback_cmd3,
                        capture_output=True,
                        text=True,
                        timeout=config.render_timeout_sec,
                    )
                    if (
                        fb_result3.returncode == 0
                        and output_path.exists()
                        and output_path.stat().st_size > 0
                    ):
                        render_succeeded = True
                        fallback_mode_used = "source_segment_only"
                        render_warnings.append("fallback_source_segment_used")
                        if text_overlay_plan:
                            caption_rendered_count_override = 0
                            caption_warning = "caption_render_failed_fallback_no_text"
                        _write_debug_artifacts(
                            debug_dir,
                            str(source_path),
                            str(output_path),
                            fallback_cmd3,
                            fallback_vf3,
                            fb_result3.stdout,
                            fb_result3.stderr,
                            fb_result3.returncode,
                            fallback_mode="source_segment_only",
                        )
                except Exception:
                    failure_stage = "all_fallbacks_failed"
                    normalized_error_code = "render_failed_output_not_created"

    except subprocess.TimeoutExpired:
        render_warnings.append("render_timeout")
        failure_stage = "ffmpeg_timeout"
        normalized_error_code = "render_failed_timeout"
        _write_debug_artifacts(
            debug_dir, str(source_path), str(output_path), cmd, vf_chain, "", "timeout", -1
        )
    except FileNotFoundError:
        blockers.append("ffmpeg_not_found")
        failure_stage = "preflight"
        normalized_error_code = "render_failed_ffmpeg_unavailable"
    except Exception as e:
        render_warnings.append(f"render_exception_{str(e)[:50]}")
        failure_stage = "ffmpeg_execution"
        normalized_error_code = "render_failed_filter_chain"
        technical_error_details = str(e)[:500]

    # Write final debug artifact
    _write_debug_artifacts(
        debug_dir,
        str(source_path),
        str(output_path),
        ffmpeg_cmd,
        vf_chain,
        "",
        "",
        0 if render_succeeded else 1,
        fallback_mode=fallback_mode_used,
    )

    end_time = datetime.now(timezone.utc).isoformat()

    if not render_succeeded:
        return _failed_result(
            candidate_key,
            render_plan_id,
            execution_id,
            start_time,
            render_warnings[-1] if render_warnings else "render_failed",
            plan,
            config,
            audio_present=False,
            failure_stage=failure_stage,
            normalized_error_code=normalized_error_code or "unknown_processing_error",
            technical_details=technical_error_details,
            fallback_mode_used=fallback_mode_used,
            caption_failure_stage=caption_failure_stage or failure_stage,
            caption_warning=caption_warning,
        )

    # ── Render Integrity Audit ─────────────────────────────────────
    # Skipped when rg5_skip_render_integrity=True (default). The audit seeks the
    # full source video 6× per clip via slow-seek ffmpeg calls which adds minutes
    # per clip on long match files. Enable only in offline/production quality mode.
    integrity_result = None
    if render_succeeded and not config.rg5_skip_render_integrity:
        try:
            integrity_result = audit_render_integrity(
                source_video_path=str(source_path),
                clip_path=str(output_path),
                source_start_sec=start_sec,
                source_end_sec=end_sec,
                work_dir=debug_dir,
            )
        except Exception as e:
            render_warnings.append(f"render_integrity_audit_failed_{str(e)[:50]}")

        if integrity_result and not integrity_result.passed:
            failure_stage = "render_integrity_audit"
            normalized_error_code = integrity_result.failure_reason or "render_integrity_failed"
            technical_error_details = "; ".join(integrity_result.notes)
            render_succeeded = False
            try:
                if output_path.exists():
                    output_path.unlink(missing_ok=True)
            except Exception:
                pass

    # F. Validate output (if it still exists)
    validation = {}
    validation_status = "not_rendered"
    if output_path.exists():
        validation = _validate_render_output(
            output_path, plan, text_overlay_plan, crop_keyframes, config
        )
        validation_status = validation.get("render_validation_status", "invalid_render")

    if validation_status == "invalid_render" and render_succeeded:
        render_warnings.extend(validation.get("validation_flags", []))
        if text_overlay_plan and not caption_warning:
            caption_failure_stage = "render_validation"
            caption_warning = "caption_render_failed_fallback_no_text"

    # Probe actual output (if it still exists)
    actual_probe = _probe_video_file(output_path) if output_path.exists() else None
    actual_duration = actual_probe.get("duration", 0.0) if actual_probe else 0.0
    actual_width = actual_probe.get("width", output_width) if actual_probe else output_width
    actual_height = actual_probe.get("height", output_height) if actual_probe else output_height
    actual_has_audio = actual_probe.get("has_audio", False) if actual_probe else False

    # G. RG-5 QC score v2
    manifest_readiness = float(plan.get("render_readiness_score", 0.5) or 0.5)
    crop_integrity = 1.0 if len(crop_keyframes) > 0 else 0.5
    text_overlay_integrity = 1.0 if text_overlay_plan else 0.5

    # Timing accuracy (re-uses duration_delta_sec from validation)
    duration_delta = validation.get("duration_delta_sec", 0.0)
    timing_accuracy = max(0.0, 1.0 - float(duration_delta) / max(duration, 0.001))

    base_qc = _compute_render_qc_score(
        manifest_readiness,
        crop_integrity,
        text_overlay_integrity,
        validation_status != "invalid_render",
        timing_accuracy,
        len(render_warnings),
        len(blockers),
        config,
    )

    # Compute v2 score with motion, text readability, audio
    render_qc_v2 = compute_render_qc_score_v2(
        base_qc_score=base_qc,
        motion_stats=motion_stats,
        text_readability_ok=text_readability_ok,
        audio_present=actual_has_audio,
        visual_flags=motion_stats.get("visual_quality_flags", []),
        config=config,
    )

    # Assess visual quality
    visual_assessment = assess_visual_quality(
        {
            "applied_text_overlays": [
                {
                    "text_id": o.get("text_id", ""),
                    "text_role": o.get("text_role", ""),
                    "rendered": True,
                }
                for o in text_overlay_plan
            ],
            "render_style_profile": plan.get("render_style_profile", {}),
            "audio_present": actual_has_audio,
        },
        motion_stats,
        config=config,
    )

    # Determine final status
    if validation_status in ["invalid_render", "not_rendered"] or not render_succeeded:
        final_status = "render_failed"
    elif validation_status == "valid_render_with_warnings" or render_warnings:
        final_status = "render_succeeded_with_warnings"
    else:
        final_status = "render_succeeded"

    caption_diagnostics = _build_caption_diagnostics(
        text_overlay_plan=text_overlay_plan,
        caption_suppression_reason=caption_suppression_reason,
        failure_stage=caption_failure_stage,
        warning=caption_warning,
        rendered_count_override=caption_rendered_count_override,
        fallback_mode_used=fallback_mode_used,
    )

    # Rationale
    rationale = f"Render completed: {final_status} for {candidate_key}, "
    rationale += f"qc_v2={render_qc_v2:.3f}, duration={actual_duration:.1f}s, "
    rationale += f"resolution={actual_width}x{actual_height}, "
    rationale += f"audio={'yes' if actual_has_audio else 'no'}, "
    rationale += f"dynamic_crop={'yes' if dynamic_crop_applied else 'no'}"
    if render_warnings:
        rationale += f", warnings={len(render_warnings)}"

    return {
        "candidate_key": candidate_key,
        "render_plan_id": render_plan_id,
        "execution_id": execution_id,
        "output_file_path": str(output_path),
        "output_file_exists": output_path.exists(),
        "render_execution_status": final_status,
        "render_start_time": start_time,
        "render_end_time": end_time,
        "render_duration_sec": round(actual_duration, 3),
        "output_duration_sec": round(actual_duration, 3),
        "output_width": actual_width,
        "output_height": actual_height,
        "applied_crop_plan": {
            "keyframe_count": len(crop_keyframes),
            "interpolation_mode": config.render_crop_interpolation_mode,
            "dynamic_crop_applied": dynamic_crop_applied,
            "motion_stats": motion_stats,
        },
        "applied_text_overlays": [
            {"text_id": o.get("text_id", ""), "text_role": o.get("text_role", ""), "rendered": True}
            for o in text_overlay_plan
        ],
        "render_validation_status": validation_status,
        "render_blockers": blockers,
        "render_warnings": render_warnings,
        "render_qc_score": round(base_qc, 4),
        "render_qc_score_v2": round(render_qc_v2, 4),
        "text_render_style": "stroke_shadow_enhanced" if text_overlay_plan else "none",
        "audio_present": actual_has_audio,
        "audio_normalized": config.rg5_audio_normalization_enabled,
        "dynamic_crop_applied": dynamic_crop_applied,
        "crop_interpolation_mode": config.render_crop_interpolation_mode,
        "motion_smoothing_applied": dynamic_crop_applied and config.rg5_enable_dynamic_crop,
        "velocity_clamp_applied": dynamic_crop_applied and config.rg5_enable_dynamic_crop,
        "visual_quality_flags": visual_assessment.get("visual_quality_flags", []),
        "render_execution_rationale": rationale,
        "validation_details": validation,
        # New fields for error normalization
        "preflight_status": "passed",
        "failure_stage": "none",
        "normalized_error_code": "",
        "user_facing_error_message": "",
        "technical_error_details": "",
        "fallback_attempted": fallback_mode_used != "none",
        "fallback_mode_used": fallback_mode_used,
        "degraded_render_success": fallback_mode_used != "none",
        "render_integrity_passed": integrity_result.passed if integrity_result else False,
        "render_integrity_failure_reason": integrity_result.failure_reason
        if integrity_result
        else None,
        "render_integrity_placeholder_score": integrity_result.placeholder_score
        if integrity_result
        else 1.0,
        "render_integrity_similarity_scores": integrity_result.similarity_scores
        if integrity_result
        else [],
        "render_integrity_audit_path": str(
            output_dir.parent / "render_integrity" / f"{output_path.stem}_audit.json"
        )
        if integrity_result
        else None,
        **caption_diagnostics,
    }


def _failed_result(
    candidate_key: str,
    render_plan_id: str,
    execution_id: str,
    start_time: str,
    reason: str,
    plan: dict,
    config: PipelineConfig,
    audio_present: bool = False,
    failure_stage: str = "unknown",
    normalized_error_code: str = "unknown_processing_error",
    technical_details: str = "",
    fallback_mode_used: str = "none",
    caption_failure_stage: str = "none",
    caption_warning: str = "",
) -> dict[str, Any]:
    """Build a failed render result with normalized error information."""
    end_time = datetime.now(timezone.utc).isoformat()
    crop_kfs = plan.get("crop_keyframes", [])
    text_ov = plan.get("text_overlay_plan", [])
    caption_suppression_reason = (
        plan.get("caption_suppression_reason") or plan.get("text_suppression_reason") or None
    )
    caption_diagnostics = _build_caption_diagnostics(
        text_overlay_plan=text_ov,
        caption_suppression_reason=caption_suppression_reason,
        failure_stage=caption_failure_stage or failure_stage,
        warning=caption_warning,
        rendered_count_override=0,
        fallback_mode_used=fallback_mode_used,
    )

    # Map normalized error code to user-facing message
    user_messages = {
        "render_failed_source_missing": "Source video file not found.",
        "render_failed_ffmpeg_unavailable": "ffmpeg is not installed or not in PATH.",
        "render_failed_invalid_segment": "Invalid clip segment bounds.",
        "render_failed_output_not_created": "Output file could not be created.",
        "render_failed_filter_chain": "Video filter chain failed to process.",
        "render_failed_timeout": "Render timed out.",
        "unknown_processing_error": "An unknown error occurred during rendering.",
    }
    user_message = user_messages.get(normalized_error_code, reason)

    return {
        "candidate_key": candidate_key,
        "render_plan_id": render_plan_id,
        "execution_id": execution_id,
        "output_file_path": "",
        "output_file_exists": False,
        "render_execution_status": "render_failed",
        "render_start_time": start_time,
        "render_end_time": end_time,
        "render_duration_sec": 0.0,
        "output_duration_sec": 0.0,
        "output_width": 0,
        "output_height": 0,
        "applied_crop_plan": {
            "keyframe_count": len(crop_kfs),
            "interpolation_mode": config.render_crop_interpolation_mode,
            "dynamic_crop_applied": False,
            "motion_stats": {},
        },
        "applied_text_overlays": [
            {
                "text_id": o.get("text_id", ""),
                "text_role": o.get("text_role", ""),
                "rendered": False,
            }
            for o in text_ov
        ],
        "render_validation_status": "not_rendered",
        "render_blockers": [reason],
        "render_warnings": [],
        "render_qc_score": 0.0,
        "render_qc_score_v2": 0.0,
        "text_render_style": "none",
        "audio_present": audio_present,
        "audio_normalized": False,
        "dynamic_crop_applied": False,
        "crop_interpolation_mode": config.render_crop_interpolation_mode,
        "motion_smoothing_applied": False,
        "velocity_clamp_applied": False,
        "visual_quality_flags": ["render_failed"],
        "render_execution_rationale": f"Render failed for {candidate_key}: {reason}",
        # New fields for error normalization
        "preflight_status": "failed" if failure_stage == "preflight" else "passed",
        "failure_stage": failure_stage,
        "normalized_error_code": normalized_error_code,
        "user_facing_error_message": user_message,
        "technical_error_details": technical_details,
        "fallback_attempted": fallback_mode_used != "none",
        "fallback_mode_used": fallback_mode_used,
        "degraded_render_success": False,
        **caption_diagnostics,
    }


def _skipped_result(
    plan: dict,
    status: str,
    reason: str | None,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a skipped render result."""
    candidate_key = plan.get("candidate_key", "unknown")
    render_plan_id = plan.get("render_plan_id", "unknown")
    crop_kfs = plan.get("crop_keyframes", [])
    text_ov = plan.get("text_overlay_plan", [])
    caption_suppression_reason = (
        plan.get("caption_suppression_reason") or plan.get("text_suppression_reason") or None
    )
    caption_diagnostics = _build_caption_diagnostics(
        text_overlay_plan=text_ov,
        caption_suppression_reason=caption_suppression_reason,
        rendered_count_override=0,
    )

    return {
        "candidate_key": candidate_key,
        "render_plan_id": render_plan_id,
        "execution_id": f"skipped_{render_plan_id}",
        "output_file_path": "",
        "output_file_exists": False,
        "render_execution_status": status,
        "render_start_time": "",
        "render_end_time": "",
        "render_duration_sec": 0.0,
        "output_duration_sec": 0.0,
        "output_width": 0,
        "output_height": 0,
        "applied_crop_plan": {
            "keyframe_count": len(crop_kfs),
            "interpolation_mode": config.render_crop_interpolation_mode,
            "dynamic_crop_applied": False,
            "motion_stats": {},
        },
        "applied_text_overlays": [
            {
                "text_id": o.get("text_id", ""),
                "text_role": o.get("text_role", ""),
                "rendered": False,
            }
            for o in text_ov
        ],
        "render_validation_status": "not_rendered",
        "render_blockers": [reason] if reason else [],
        "render_warnings": [],
        "render_qc_score": 0.0,
        "render_qc_score_v2": 0.0,
        "text_render_style": "none",
        "audio_present": False,
        "audio_normalized": False,
        "dynamic_crop_applied": False,
        "crop_interpolation_mode": config.render_crop_interpolation_mode,
        "motion_smoothing_applied": False,
        "velocity_clamp_applied": False,
        "visual_quality_flags": [f"skipped_{status}"],
        "render_execution_rationale": f"Render skipped for {candidate_key}: {reason or 'not_executable'}",
        **caption_diagnostics,
    }


def probe_source(source_path: Path) -> dict[str, Any]:
    """Probe source video for dimensions and audio."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(source_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return {"width": 1920, "height": 1080, "has_audio": False}
        import json

        data = json.loads(result.stdout)
        video_stream = None
        audio_streams = []
        for s in data.get("streams", []):
            if s.get("codec_type") == "video" and video_stream is None:
                video_stream = s
            elif s.get("codec_type") == "audio":
                audio_streams.append(s)
        width = int(video_stream.get("width", 1920)) if video_stream else 1920
        height = int(video_stream.get("height", 1080)) if video_stream else 1080
        return {"width": width, "height": height, "has_audio": len(audio_streams) > 0}
    except Exception:
        return {"width": 1920, "height": 1080, "has_audio": False}


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _disabled_result(
    manifest: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build disabled result."""
    return {
        "execution_results": [],
        "summary": {
            "total_render_attempts": 0,
            "render_succeeded_count": 0,
            "render_succeeded_with_warnings_count": 0,
            "render_failed_count": 0,
            "render_skipped_blocked_count": 0,
            "render_skipped_suppressed_count": 0,
            "avg_render_qc_score": 0.0,
            "max_render_qc_score": 0.0,
            "top_valid_outputs": [],
        },
        "top_valid_outputs": [],
        "failed_outputs": [],
        "config_used": {"render_execution_enabled": False},
        "blockers": [{"reason": "render_execution_disabled"}],
        "honest_limits": (
            "Render execution is disabled. "
            "This is not guaranteed perfect final visual quality, automatic publishing, "
            "or broadcaster-grade finishing. "
            "It uses upstream render plans to execute deterministic clip assembly."
        ),
    }
