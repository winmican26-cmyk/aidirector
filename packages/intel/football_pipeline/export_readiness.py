"""
Export Readiness Assessment — Batch RG-3 (Supplement)

Provides standalone export readiness evaluation utilities.
Can be used independently or as part of the full render plan pipeline.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def assess_export_readiness(
    render_plan: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Assess whether a single render plan is ready for export.

    Returns detailed readiness breakdown with component scores and blockers.
    """
    if config is None:
        config = PipelineConfig()

    blockers = render_plan.get("render_blockers", [])
    readiness = float(render_plan.get("render_readiness_score", 0.0) or 0.0)
    export_status = render_plan.get("export_status", "blocked_from_export")
    style = render_plan.get("render_style_profile", {})
    text_overlays = render_plan.get("text_overlay_plan", [])
    crop_kfs = render_plan.get("crop_keyframes", [])

    # Component breakdown
    has_valid_crop = len(crop_kfs) >= 2
    has_valid_text = len(text_overlays) > 0
    has_valid_style = len(style) == 4
    has_no_critical_blockers = not any(
        b in ("missing_crop_guidance", "invalid_duration", "caption_without_safe_text_region")
        for b in blockers)

    # Timing integrity check
    timing_valid = _check_timing_integrity(text_overlays, render_plan)

    component_scores = {
        "has_valid_crop": has_valid_crop,
        "has_valid_text_overlay": has_valid_text,
        "has_complete_style_profile": has_valid_style,
        "has_no_critical_blockers": has_no_critical_blockers,
        "has_valid_timing": timing_valid,
    }

    # Overall readiness classification
    if export_status == "ready_for_export":
        classification = "ready"
    elif export_status == "ready_for_export_with_warnings":
        classification = "ready_with_warnings"
    elif export_status == "blocked_from_export":
        classification = "blocked"
    else:
        classification = "suppressed"

    return {
        "render_plan_id": render_plan.get("render_plan_id", "unknown"),
        "candidate_key": render_plan.get("candidate_key", "unknown"),
        "export_status": export_status,
        "readiness_classification": classification,
        "render_readiness_score": readiness,
        "export_priority_score": render_plan.get("export_priority_score", 0.0),
        "component_scores": component_scores,
        "render_blockers": blockers,
        "text_overlay_count": len(text_overlays),
        "crop_keyframe_count": len(crop_kfs),
        "ready_for_export": export_status == "ready_for_export",
    }


def _check_timing_integrity(
    text_overlays: list[dict],
    render_plan: dict,
) -> bool:
    """Check that text overlay timing is valid and consistent."""
    if not text_overlays:
        return True  # No overlays = no timing issues

    clip_start = render_plan.get("source_start_sec", 0.0)
    clip_end = render_plan.get("source_end_sec", 0.0)

    for overlay in text_overlays:
        start = overlay.get("start_sec", 0.0)
        end = overlay.get("end_sec", 0.0)
        if start < clip_start or end > clip_end or start >= end:
            return False

    return True
