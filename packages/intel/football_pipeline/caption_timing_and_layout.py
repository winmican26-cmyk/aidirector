"""
Caption Timing and Layout Planning — Batch RG-2 (Supplement)

Provides standalone timing and layout utilities that can be used
independently or as part of the full caption generation pipeline.

This module can compute:
- caption entry/exit timing relative to clip peak
- text layout positioning from RG-1 composition data
- layout stability scoring
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def compute_caption_timing(
    clip_start_sec: float,
    clip_end_sec: float,
    clip_peak_sec: float,
    caption_mode: str,
    event_type_label: str = "unresolved_or_ambiguous_action",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Compute when a caption should appear and disappear.

    Returns timing plan with primary, secondary, commentary phases.
    """
    if config is None:
        config = PipelineConfig()

    clip_duration = max(clip_end_sec - clip_start_sec, 0.001)
    timing_fit_score = 0.7

    if caption_mode == "single_hook_caption":
        primary_start = max(clip_start_sec, clip_peak_sec - 2.0)
        primary_end = min(clip_end_sec, clip_peak_sec + 1.5)
        primary_phase = "pre_peak" if primary_start < clip_peak_sec else "peak"
        timing_fit_score = 0.75

        return {
            "primary": {"start_sec": round(primary_start, 3), "end_sec": round(primary_end, 3), "phase": primary_phase},
            "secondary": None,
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "two_stage_caption" and config.caption_allow_two_stage_caption:
        primary_start = max(clip_start_sec, clip_peak_sec - 3.0)
        primary_end = min(clip_end_sec, clip_peak_sec - 0.5)
        secondary_start = max(clip_start_sec, clip_peak_sec - 0.8)
        secondary_end = min(clip_end_sec, clip_peak_sec + 2.0)
        timing_fit_score = 0.80

        return {
            "primary": {"start_sec": round(primary_start, 3), "end_sec": round(primary_end, 3), "phase": "pre_peak"},
            "secondary": {"start_sec": round(secondary_start, 3), "end_sec": round(secondary_end, 3), "phase": "peak"},
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "commentary_light_caption" and config.caption_allow_commentary_light_mode:
        primary_start = max(clip_start_sec, clip_peak_sec - 1.5)
        primary_end = min(clip_end_sec, clip_peak_sec + 1.0)
        timing_fit_score = 0.65

        return {
            "primary": {"start_sec": round(primary_start, 3), "end_sec": round(primary_end, 3), "phase": "peak"},
            "secondary": None,
            "commentary": {"start_sec": round(min(clip_end_sec, clip_peak_sec + 1.0), 3), "end_sec": round(clip_end_sec, 3), "phase": "post_peak"},
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "minimal_reaction_caption":
        flash_start = max(clip_start_sec, clip_peak_sec - 1.0)
        flash_end = min(clip_end_sec, clip_peak_sec + 1.0)
        timing_fit_score = 0.50

        return {
            "primary": {"start_sec": round(flash_start, 3), "end_sec": round(flash_end, 3), "phase": "peak"},
            "secondary": None,
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    else:
        return {
            "primary": None, "secondary": None, "commentary": None,
            "timing_fit_score": 0.0,
        }


def compute_caption_layout(
    render_composition_event: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Compute safe text layout from RG-1 composition data.

    Consumes RG-1's text_recommended_region, subtitle_safe_regions,
    action_protected_region, scoreboard_protected_region.
    """
    if config is None:
        config = PipelineConfig()

    text_rec = render_composition_event.get("text_recommended_region", {})
    subtitle_safe = render_composition_event.get("subtitle_safe_regions", {})
    scoreboard_protected = render_composition_event.get("scoreboard_protected_region", {})

    region_label = text_rec.get("recommended_text_region_label", "text_not_recommended")
    text_box = text_rec.get("recommended_text_box", {})
    layout_confidence = text_rec.get("text_layout_confidence", 0.0)

    if text_box:
        tb_x = (text_box.get("left", 0.05) + text_box.get("right", 0.95)) / 2.0
        tb_y = (text_box.get("top", 0.80) + text_box.get("bottom", 0.98)) / 2.0
        tb_w = text_box.get("right", 0.95) - text_box.get("left", 0.05)
        tb_h = text_box.get("bottom", 0.98) - text_box.get("top", 0.80)
    else:
        tb_x, tb_y, tb_w, tb_h = 0.5, 0.88, 0.5, 0.10

    lower_safe = subtitle_safe.get("lower_third_safe", {})
    safe_for_two_line = lower_safe.get("safe", False) and layout_confidence >= config.caption_layout_confidence_threshold

    sb_conflict = False
    if scoreboard_protected.get("protected", False):
        sb_bottom = scoreboard_protected.get("protected_bottom", 0.08)
        if tb_y < sb_bottom + 0.05:
            sb_conflict = True

    if sb_conflict:
        layout_confidence *= 0.6

    return {
        "recommended_region_label": region_label,
        "text_box": {"x": round(tb_x, 4), "y": round(tb_y, 4), "w": round(tb_w, 4), "h": round(tb_h, 4)},
        "layout_confidence": round(layout_confidence, 4),
        "safe_for_two_line": safe_for_two_line,
        "scoreboard_conflict": sb_conflict,
    }
