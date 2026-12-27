"""
Render Visual Enhancements — Batch RG-5

Upgrades text rendering, visual QC scoring, and output quality.

Components:
E. advanced_text_rendering_component
G. render_quality_enhancement_component
H. visual_qc_upgrade_component
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any
from .config import PipelineConfig


# ---------------------------------------------------------------------------
# E. Advanced Text Rendering Component
# ---------------------------------------------------------------------------

def build_enhanced_text_filter(
    text_overlay_plan: list[dict[str, Any]],
    output_width: int,
    output_height: int,
    config: PipelineConfig | None = None,
) -> tuple[str, list[str]]:
    """Build enhanced ffmpeg drawtext filter with stroke, shadow, and readability.

    Minimum improvements:
    - stroke (outline) for readability
    - shadow for contrast
    - adaptive font size based on region
    - consistent padding inside text box
    - multi-line spacing control
    """
    if config is None:
        config = PipelineConfig()

    if not text_overlay_plan:
        return "", []

    warnings: list[str] = []
    filter_parts: list[str] = []
    font_path = resolve_drawtext_font_path(config)
    if not font_path:
        warnings.append("caption_font_path_unavailable")

    for overlay in text_overlay_plan:
        text_content = overlay.get("text_content", "").strip()
        if not text_content:
            continue

        text_box = overlay.get("text_box", {})
        tb_x = text_box.get("x", 0.5)
        tb_y = text_box.get("y", 0.88)
        style = overlay.get("style_label", "minimal_clean")
        safe_conf = overlay.get("safe_layout_confidence", 0.5)

        # Pixel coordinates
        px = int(tb_x * output_width)
        py = int(tb_y * output_height)

        # Adaptive font size
        font_size = _adaptive_font_size(style, output_height, config)

        # Style parameters
        font_color, stroke_color, shadow_offset = _style_params(style, config)

        # Check readability
        readability_ok = _check_text_readability(font_size, output_height, safe_conf)
        if not readability_ok:
            warnings.append(f"text_readability_low_{style}")
            # Boost font size if readability is poor
            font_size = int(font_size * 1.2)

        # Escape text for ffmpeg
        escaped = text_content.replace("'", "").replace(":", "").replace("\\", "")

        # Build drawtext filter with stroke + shadow
        stroke_w = config.rg5_text_stroke_width
        shadow_x = shadow_offset
        shadow_y = shadow_offset

        filter_str = (
            f"drawtext=text='{escaped}':"
            f"x={px}:y={py}:"
            f"fontsize={font_size}:"
            f"fontcolor={font_color}:"
            f"borderw={stroke_w}:"
            f"bordercolor={stroke_color}:"
            f"shadowx={shadow_x}:"
            f"shadowy={shadow_y}:"
            f"shadowcolor=black"
        )
        if font_path:
            filter_str += f":fontfile='{_escape_ffmpeg_font_path(font_path)}'"
        filter_parts.append(filter_str)

    if not filter_parts:
        return "", ["no_valid_text_overlays"]

    return ",".join(filter_parts), warnings


def resolve_drawtext_font_path(config: PipelineConfig | None = None) -> str:
    """Resolve a readable system font path for ffmpeg drawtext."""
    if config is None:
        config = PipelineConfig()

    candidates = [
        os.environ.get("OMEGACLIPS_DRAWTEXT_FONT"),
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ]

    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if path.exists() and path.is_file() and os.access(path, os.R_OK):
            return str(path)
    return ""


def validate_drawtext_runtime(
    text_overlay_plan: list[dict[str, Any]],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Validate drawtext runtime and font availability before rendering text."""
    if config is None:
        config = PipelineConfig()

    expected_count = len([o for o in text_overlay_plan if str(o.get("text_content", "")).strip()])
    if expected_count == 0:
        return {
            "ok": True,
            "failure_stage": "none",
            "warnings": [],
            "font_path": "",
        }

    font_path = resolve_drawtext_font_path(config)
    if not font_path:
        return {
            "ok": False,
            "failure_stage": "font_validation",
            "warnings": ["caption_font_path_unavailable"],
            "font_path": "",
        }

    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        return {
            "ok": False,
            "failure_stage": "drawtext_preflight",
            "warnings": ["ffmpeg_not_found"],
            "font_path": font_path,
        }
    except Exception as exc:
        return {
            "ok": False,
            "failure_stage": "drawtext_preflight",
            "warnings": [f"drawtext_preflight_exception_{str(exc)[:80]}"],
            "font_path": font_path,
        }

    filter_listing = f"{result.stdout}\n{result.stderr}".lower()
    if result.returncode != 0 or "drawtext" not in filter_listing:
        return {
            "ok": False,
            "failure_stage": "drawtext_preflight",
            "warnings": ["drawtext_filter_unavailable"],
            "font_path": font_path,
        }

    return {
        "ok": True,
        "failure_stage": "none",
        "warnings": [],
        "font_path": font_path,
    }


def _escape_ffmpeg_font_path(font_path: str) -> str:
    normalized = font_path.replace("\\", "/")
    return normalized.replace(":", "\\:")


def _adaptive_font_size(
    style: str,
    output_height: int,
    config: PipelineConfig,
) -> int:
    """Adaptive font size based on style and output dimensions."""
    base = max(24, int(output_height // 20 * config.rg5_default_font_scale))
    sizes = {
        "viral_short_hook": int(base * 1.4),
        "reaction_punch": int(base * 1.25),
        "football_commentary_light": int(base * 1.1),
        "calm_descriptive": int(base * 0.95),
        "minimal_clean": int(base * 0.85),
    }
    return sizes.get(style, base)


def _style_params(
    style: str,
    config: PipelineConfig,
) -> tuple[str, str, int]:
    """Get font color, stroke color, shadow offset for style."""
    shadow = config.rg5_text_shadow_offset
    defaults = {
        "viral_short_hook": ("white", "black", shadow),
        "reaction_punch": ("yellow", "black", shadow),
        "football_commentary_light": ("white", "black", shadow),
        "calm_descriptive": ("lightgray", "black", shadow),
        "minimal_clean": ("white", "black", shadow),
    }
    return defaults.get(style, ("white", "black", shadow))


def _check_text_readability(
    font_size: int,
    output_height: int,
    safe_confidence: float,
) -> bool:
    """Check if text will be readable on mobile."""
    # Text should be at least 3% of output height
    min_readable_size = max(20, int(output_height * 0.03))
    if font_size < min_readable_size:
        return False
    if safe_confidence < 0.3:
        return False
    return True


# ---------------------------------------------------------------------------
# G. Render Quality Enhancement Component
# ---------------------------------------------------------------------------

def build_cinematic_video_filter(
    crop_filter: str,
    text_filter: str,
    config: PipelineConfig,
) -> str:
    """Build cinematic video filter chain with enhancements."""
    parts = [crop_filter]
    
    if config.rg5_cinematic_sharpen:
        parts.append(f"unsharp=5:5:{config.rg5_cinematic_sharpen_strength}")
    
    if config.rg5_cinematic_denoise:
        parts.append(f"nlmeans=s={config.rg5_cinematic_denoise_strength}")
    
    if config.rg5_cinematic_color_grade:
        parts.append(
            f"eq=contrast={config.rg5_cinematic_contrast}:"
            f"saturation={config.rg5_cinematic_saturation}"
        )
    
    if text_filter:
        parts.append(text_filter)
    
    return ",".join(parts)


def build_watermark_filter(
    text: str,
    output_width: int,
    output_height: int,
    config: PipelineConfig | None = None,
) -> str:
    """Build a subtle watermark filter for branding/gating."""
    if config is None:
        config = PipelineConfig()
    
    font_path = resolve_drawtext_font_path(config)
    font_size = max(14, int(output_height * 0.025))
    
    # Position: Top Right with margin
    margin = 30
    # For right alignment in ffmpeg: x=w-tw-margin
    
    escaped = text.replace("'", "").replace(":", "")
    
    filter_str = (
        f"drawtext=text='{escaped}':"
        f"x=w-tw-{margin}:y={margin}:"
        f"fontsize={font_size}:"
        f"fontcolor=white@0.4:"
        f"borderw=1:bordercolor=black@0.3"
    )
    if font_path:
        filter_str += f":fontfile='{_escape_ffmpeg_font_path(font_path)}'"
    return filter_str


def build_enhanced_ffmpeg_cmd(
    crop_filter: str,
    text_filter: str,
    source_path: str,
    output_path: str,
    start_sec: float,
    duration: float,
    audio_filter: str = "",
    watermark_text: str | None = None,
    config: "PipelineConfig | None" = None,
) -> list[str]:
    """Build enhanced ffmpeg command with cinematic quality settings.

    Improvements:
    - Cinematic encoding (libx264 with slow preset)
    - High bitrate for better quality
    - Proper bitrate control
    - Consistent frame rate
    - Audio integration with high quality AAC
    - Video enhancements (sharpen, denoise, color grading)
    - Optional branding watermark
    """
    if config is None:
        config = PipelineConfig()

    output_width = config.render_target_output_width
    output_height = config.render_target_output_height

    # Build cinematic video filter chain
    if config.rg5_cinematic_mode:
        vf_chain = build_cinematic_video_filter(crop_filter, text_filter, config)
    else:
        vf_parts = [crop_filter]
        if text_filter:
            vf_parts.append(text_filter)
        vf_chain = ",".join(vf_parts)
    
    if watermark_text:
        watermark_filter = build_watermark_filter(watermark_text, output_width, output_height, config)
        vf_chain += f",{watermark_filter}"

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-i", source_path,
        "-t", str(duration),
        "-vf", vf_chain,
        "-c:v", "libx264",
    ]

    # Cinematic quality settings
    if config.rg5_cinematic_mode:
        cmd.extend([
            "-preset", config.rg5_cinematic_preset,
            "-crf", str(config.rg5_cinematic_crf),
            "-b:v", "0",
        ])
    else:
        cmd.extend([
            "-preset", "ultrafast",
            "-crf", "23",
            "-b:v", config.rg5_target_bitrate,
        ])

    cmd.extend(["-r", "30"])

    # Audio handling - cinematic quality
    if audio_filter and config.rg5_audio_enabled:
        cmd.extend([
            "-c:a", "aac",
            "-b:a", config.rg5_cinematic_audio_bitrate if config.rg5_cinematic_mode else "128k",
        ])
        if audio_filter:
            cmd.extend(["-af", audio_filter])
    else:
        cmd.extend(["-an"])

    cmd.extend([
        "-movflags", "+faststart",
        output_path,
    ])

    return cmd


# ---------------------------------------------------------------------------
# H. Visual QC Upgrade Component
# ---------------------------------------------------------------------------

def compute_render_qc_score_v2(
    base_qc_score: float,
    motion_stats: dict[str, Any],
    text_readability_ok: bool,
    audio_present: bool,
    visual_flags: list[str],
    config: PipelineConfig | None = None,
) -> float:
    """Compute upgraded render_qc_score_v2.

    Extends RG-4 QC scoring with:
    - crop smoothness score
    - motion realism score
    - text readability score
    - audio presence score
    - visual consistency score
    """
    if config is None:
        config = PipelineConfig()

    # Component scores
    crop_smoothness = motion_stats.get("motion_smoothness", 0.5)
    motion_realism = motion_stats.get("continuity_score", 0.5)
    text_readability = 1.0 if text_readability_ok else 0.4
    audio_score = 1.0 if audio_present else 0.0
    visual_consistency = motion_stats.get("jitter_score", 0.5)

    # Penalties
    penalties = 0.0

    # Jitter penalty
    jitter_score = motion_stats.get("jitter_score", 1.0)
    if jitter_score < 1.0 - config.rg5_jitter_threshold:
        penalties += config.rg5_motion_penalty_cap * (1.0 - jitter_score)

    # Dead follow penalty
    avg_vel = motion_stats.get("avg_velocity", 0.0)
    if avg_vel < config.rg5_dead_follow_threshold * 0.05 and motion_stats.get("total_frames", 0) > 10:
        penalties += config.rg5_motion_penalty_cap * 0.3

    # Text readability penalty
    if not text_readability_ok:
        penalties += config.rg5_text_readability_penalty_cap

    # Silent clip penalty
    if not audio_present:
        penalties += config.rg5_silent_clip_penalty

    # Motion discontinuity penalty
    discontinuity_score = motion_stats.get("continuity_score", 1.0)
    if discontinuity_score < 1.0 - config.rg5_motion_discontinuity_threshold:
        penalties += config.rg5_motion_penalty_cap * 0.2

    # V2 formula: blend base QC with new components
    raw = (
        0.35 * base_qc_score +
        0.20 * crop_smoothness +
        0.15 * motion_realism +
        0.10 * text_readability +
        0.10 * audio_score +
        0.10 * visual_consistency
        - penalties
    )

    return _clamp(raw)


def assess_visual_quality(
    render_result: dict[str, Any],
    motion_stats: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Assess overall visual quality and return flags."""
    if config is None:
        config = PipelineConfig()

    flags: list[str] = []

    # Check motion quality
    jitter = motion_stats.get("jitter_score", 1.0)
    continuity = motion_stats.get("continuity_score", 1.0)
    smoothness = motion_stats.get("motion_smoothness", 1.0)

    if jitter < 0.5:
        flags.append("high_motion_jitter")
    if continuity < 0.5:
        flags.append("motion_discontinuities_detected")
    if smoothness < 0.3:
        flags.append("poor_crop_smoothness")

    # Check text rendering
    text_overlays = render_result.get("applied_text_overlays", [])
    layout_plan = render_result.get("render_style_profile", {})
    has_text = len([t for t in text_overlays if t.get("rendered")]) > 0

    if has_text:
        flags.append("text_rendered")
    else:
        flags.append("no_text_overlay")

    # Check audio
    audio_present = render_result.get("audio_present", False)
    if audio_present:
        flags.append("audio_present")
    else:
        flags.append("silent_clip")

    # Overall assessment
    if not any(f.startswith("high_") or f.startswith("poor_") for f in flags):
        flags.append("visual_quality_acceptable")

    return {
        "visual_quality_flags": flags,
        "motion_stats": motion_stats,
        "text_rendered": has_text,
        "audio_present": audio_present,
    }


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
