"""
Final Render + Export Engine — Batch RG-3

Converts all upstream planning outputs into final render-ready clip
specifications and export-ready deliverables.

This is NOT:
- full video rendering implementation unless actually integrated
- automatic publishing
- aesthetic perfection guarantee
- semantic correctness assurance of captions

It is a render plan and export orchestration layer.

Components:
A. render_plan_assembly_component
B. crop_keyframe_reduction_component
C. text_overlay_assembly_component
D. render_readiness_scoring_component
E. export_blocking_component
F. export_priority_component
G. output_naming_and_manifest_component
H. final_export_manifest_component
"""
from __future__ import annotations

import math
from typing import Any, List, Optional
from .config import PipelineConfig


def build_final_render_plan(
    packaged_events: list[dict[str, Any]],
    *,
    smart_crop_framing_summary: dict[str, Any] | None = None,
    render_composition_summary: dict[str, Any] | None = None,
    caption_generation_summary: dict[str, Any] | None = None,
    event_typing_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build final render plans for packaged highlight events.

    Consumes FI-12 packaging, FI-13 framing, RG-1 composition, RG-2 captions.
    Returns render-ready specifications with readiness scores and export status.
    """
    if config is None:
        config = PipelineConfig()

    if not config.final_render_export_enabled:
        return _disabled_result(packaged_events, config)

    # Build lookups
    sc_map = _build_event_map(smart_crop_framing_summary)
    rc_map = _build_event_map(render_composition_summary)
    cg_map = _build_event_map(caption_generation_summary)
    et_map = _build_event_map(event_typing_summary)

    results: list[dict[str, Any]] = []
    for idx, ev in enumerate(packaged_events):
        event_id = str(ev.get("event_id", ""))
        candidate_key = str(ev.get("candidate_key", ""))
        clip_start = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        clip_end = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        clip_peak = float(ev.get("clip_peak_sec", (clip_start + clip_end) / 2.0))
        ev_type_label = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))

        ev_sc = sc_map.get(event_id, {})
        ev_rc = rc_map.get(event_id, {})
        ev_cg = cg_map.get(event_id, {})
        ev_et = et_map.get(event_id, {})

        render_plan_id = f"rp_{idx:03d}"
        output_duration = max(clip_end - clip_start, 0.001)

        # A. Render plan assembly — collect upstream data
        frame_crop_guidance = ev_sc.get("frame_crop_guidance", [])
        crop_strategy = ev_sc.get("crop_strategy_label", "fallback_stable_crop")
        framing_quality = float(ev_sc.get("framing_quality_score", 0.0) or 0.0)

        comp_strategy = ev_rc.get("composition_strategy_label", "fallback_safe_composition")
        render_quality = float(ev_rc.get("render_quality_score", 0.0) or 0.0)

        caption_mode = ev_cg.get("caption_mode_label", "text_suppressed_for_visual_clarity")
        caption_style = ev_cg.get("caption_style_label", "minimal_clean")
        caption_quality = float(ev_cg.get("caption_quality_score", 0.0) or 0.0)
        caption_truth = float(ev_cg.get("caption_truth_safety_score", 0.0) or 0.0)
        primary_text = ev_cg.get("primary_caption_text", "")
        secondary_text = ev_cg.get("secondary_caption_text", "")
        commentary_text = ev_cg.get("commentary_text")
        timing_plan = ev_cg.get("caption_timing_plan", {})
        layout_plan = ev_cg.get("caption_layout_plan", {})
        suppression_reason = ev_cg.get("text_suppression_reason")

        # Check upstream completeness
        blockers = _check_upstream_blockers(
            frame_crop_guidance, ev_rc, ev_cg, clip_start, clip_end, config)

        # B. Crop keyframe reduction
        crop_keyframes = _reduce_crop_keyframes(frame_crop_guidance, config)

        # C. Text overlay assembly
        text_overlay_plan = _assemble_text_overlay_plan(
            primary_text, secondary_text, commentary_text,
            timing_plan, layout_plan, caption_mode, caption_style,
            suppression_reason, config)
        text_overlay_plan = _sanitize_text_overlay_plan(text_overlay_plan)
        caption_expected_count = len(text_overlay_plan)
        caption_status = _determine_caption_plan_status(
            caption_mode=caption_mode,
            suppression_reason=suppression_reason,
            caption_expected_count=caption_expected_count,
            primary_text=primary_text,
            secondary_text=secondary_text,
            commentary_text=commentary_text,
        )

        # D. Render style profile
        render_style = {
            "crop_strategy_label": crop_strategy,
            "composition_strategy_label": comp_strategy,
            "caption_mode_label": caption_mode,
            "caption_style_label": caption_style,
        }

        # Penalties
        missing_crop_penalty = _compute_missing_crop_plan_penalty(frame_crop_guidance)
        caption_overlay_penalty = _compute_caption_overlay_conflict_penalty(
            text_overlay_plan, ev_rc, config)
        unstable_penalty = _compute_unstable_crop_penalty(
            framing_quality, render_quality, caption_quality, config)
        unsafe_penalty = _compute_unsafe_export_penalty(blockers, config)
        low_publishability = _compute_low_publishability_penalty(
            framing_quality, render_quality, caption_quality, caption_truth, config)
        suppressed_penalty = _compute_suppressed_content_penalty(caption_mode, ev_type_label, config)

        # E. Export status determination
        export_status = _determine_export_status(
            blockers, caption_mode, framing_quality, render_quality,
            caption_truth, ev_type_label, config)

        # D. Render readiness scoring
        export_safety = _compute_export_safety_score(blockers, export_status, config)

        render_readiness = _compute_render_readiness_score(
            packaging_quality=float(ev.get("packaging_quality_score", 0.5) or 0.5),
            framing_quality=framing_quality,
            render_quality=render_quality,
            caption_quality=caption_quality,
            caption_truth_safety=caption_truth,
            export_safety=export_safety,
            missing_crop_penalty=missing_crop_penalty,
            caption_overlay_penalty=caption_overlay_penalty,
            unstable_penalty=unstable_penalty,
            unsafe_penalty=unsafe_penalty,
            low_publishability_penalty=low_publishability,
            suppressed_content_penalty=suppressed_penalty,
            config=config,
        )

        # F. Export priority
        candidate_confidence = float(ev_et.get("event_type_score", 0.0) or 0.5)
        export_priority = _compute_export_priority_score(
            render_readiness, candidate_confidence, ev_type_label, blockers, config)

        # Ensure Hard Rule 6: priority <= readiness
        export_priority = min(export_priority, render_readiness)

        # Rationale
        rationale = _build_render_rationale(
            event_id, ev_type_label, render_plan_id, export_status,
            render_readiness, export_priority, crop_strategy, comp_strategy,
            caption_mode, len(blockers), suppression_reason)

        results.append({
            "event_id": event_id,
            "candidate_key": candidate_key,
            "render_plan_id": render_plan_id,
            "source_video_path": ev.get("source_video_path", "source_video.mp4"),
            "source_start_sec": round(clip_start, 3),
            "source_end_sec": round(clip_end, 3),
            "output_duration_sec": round(output_duration, 3),
            "output_aspect_ratio": config.smart_crop_target_aspect_ratio,
            "crop_keyframes": crop_keyframes,
            "text_overlay_plan": text_overlay_plan,
            "text_overlay_expected_count": caption_expected_count,
            "text_suppression_reason": suppression_reason,
            "render_style_profile": render_style,
            "render_readiness_score": round(render_readiness, 4),
            "render_blockers": blockers,
            "export_status": export_status,
            "export_priority_score": round(export_priority, 4),
            "final_render_rationale": rationale,
            "caption_mode_label": caption_mode,
            "caption_style_label": caption_style,
            "primary_caption_text": primary_text,
            "secondary_caption_text": secondary_text,
            "commentary_text": commentary_text,
            "caption_layout_plan": layout_plan,
            "caption_timing_plan": timing_plan,
            "caption_expected_count": caption_expected_count,
            "caption_rendered_count": 0,
            "caption_render_status": caption_status,
            "caption_render_failure_stage": "none",
            "caption_render_warning": "",
            "caption_suppression_reason": suppression_reason,
        })

    # Summary
    statuses: dict[str, int] = {}
    readiness_scores = [r["render_readiness_score"] for r in results]
    priority_scores = [r["export_priority_score"] for r in results]

    for r in results:
        s = r["export_status"]
        statuses[s] = statuses.get(s, 0) + 1

    ready_count = statuses.get("ready_for_export", 0)
    warning_count = statuses.get("ready_for_export_with_warnings", 0)
    blocked_count = statuses.get("blocked_from_export", 0)
    suppressed_count = statuses.get("suppressed_from_export", 0)

    # Top export candidates sorted by priority
    exportable = [r for r in results
                  if r["export_status"] in ("ready_for_export", "ready_for_export_with_warnings")]
    exportable.sort(key=lambda x: -x["export_priority_score"])
    top_candidates = exportable[:config.top_export_candidates_cap]

    return {
        "render_plans": results,
        "summary": {
            "total_render_plans": len(results),
            "ready_for_export_count": ready_count,
            "ready_with_warnings_count": warning_count,
            "blocked_count": blocked_count,
            "suppressed_count": suppressed_count,
            "avg_render_readiness_score": round(_safe_mean(readiness_scores), 4),
            "max_render_readiness_score": round(max(readiness_scores) if readiness_scores else 0.0, 4),
            "avg_export_priority_score": round(_safe_mean(priority_scores), 4),
            "top_export_candidates": [r["render_plan_id"] for r in top_candidates],
            "status_distribution": statuses,
        },
        "config_used": {
            "final_render_export_enabled": config.final_render_export_enabled,
            "export_manifest_version": config.export_manifest_version,
            "minimum_render_readiness_threshold": config.minimum_render_readiness_threshold,
            "warning_render_readiness_threshold": config.warning_render_readiness_threshold,
            "suppression_render_readiness_threshold": config.suppression_render_readiness_threshold,
            "allow_ready_with_warnings": config.allow_ready_with_warnings,
        },
        "blockers": [],
        "honest_limits": (
            "This is not final video rendering unless a renderer is actually integrated. "
            "This is not automatic publishing. "
            "This is not aesthetic perfection. "
            "It uses upstream crop/composition/caption planning to build render-ready export specifications. "
            "It improves operational output readiness without claiming perfect final visuals."
        ),
    }


# ---------------------------------------------------------------------------
# Helper: build event lookup maps
# ---------------------------------------------------------------------------

def _build_event_map(summary: dict[str, Any] | None) -> dict[str, dict]:
    if not summary:
        return {}
    result = {}
    for ev in summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result


# ---------------------------------------------------------------------------
# A. Render Plan Assembly — upstream completeness check
# ---------------------------------------------------------------------------

def _check_upstream_blockers(
    frame_crop_guidance: list[dict],
    rc_event: dict,
    cg_event: dict,
    clip_start: float,
    clip_end: float,
    config: PipelineConfig,
) -> list[str]:
    """Check for critical upstream blockers."""
    blockers: list[str] = []

    # Missing crop guidance
    if not frame_crop_guidance:
        blockers.append("missing_crop_guidance")

    # Invalid duration
    duration = clip_end - clip_start
    if duration <= 0.0:
        blockers.append("invalid_duration")

    # Missing render composition
    if not rc_event:
        blockers.append("missing_render_composition")

    # Caption mode inconsistent with layout
    caption_mode = cg_event.get("caption_mode_label", "")
    text_region = cg_event.get("caption_layout_plan", {}).get("recommended_region_label", "")
    if caption_mode not in ("text_suppressed_for_visual_clarity", "minimal_reaction_caption"):
        if text_region == "text_not_recommended":
            blockers.append("caption_without_safe_text_region")

    return blockers


# ---------------------------------------------------------------------------
# B. Crop Keyframe Reduction Component
# ---------------------------------------------------------------------------

def _reduce_crop_keyframes(
    frame_crop_guidance: list[dict],
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Convert dense frame-level crop guidance into render-efficient keyframe sequence.

    Goals: preserve motion intent, reduce redundant keyframes, keep stability.
    """
    if not frame_crop_guidance:
        return []

    tolerance = config.crop_keyframe_reduction_tolerance
    keyframes: list[dict[str, Any]] = []

    prev: dict[str, Any] | None = None
    for fc in frame_crop_guidance:
        cx = fc.get("crop_center_x", 0.5)
        cy = fc.get("crop_center_y", 0.5)
        cw = fc.get("crop_width", 0.5625)
        ch = fc.get("crop_height", 1.0)
        confidence = fc.get("crop_confidence", 0.5)
        source_type = _map_source_type(fc.get("anchor_source_type", "center_frame_default"))

        if prev is None:
            # Always emit first frame
            kf = _make_keyframe(fc, cx, cy, cw, ch, confidence, source_type)
            keyframes.append(kf)
            prev = {"cx": cx, "cy": cy, "cw": cw, "ch": ch, "confidence": confidence}
            continue

        # Check if change exceeds tolerance
        dx = abs(cx - prev["cx"])
        dy = abs(cy - prev["cy"])
        dw = abs(cw - prev["cw"])
        dh = abs(ch - prev["ch"])

        if dx > tolerance or dy > tolerance or dw > tolerance or dh > tolerance:
            kf = _make_keyframe(fc, cx, cy, cw, ch, confidence, source_type)
            keyframes.append(kf)
            prev = {"cx": cx, "cy": cy, "cw": cw, "ch": ch, "confidence": confidence}

    # Always emit last frame if different from last keyframe
    if keyframes and frame_crop_guidance:
        last_fc = frame_crop_guidance[-1]
        last_kf = keyframes[-1]
        if (abs(last_fc.get("crop_center_x", 0.5) - last_kf["center_x"]) > tolerance or
                abs(last_fc.get("crop_center_y", 0.5) - last_kf["center_y"]) > tolerance):
            lx = last_fc.get("crop_center_x", 0.5)
            ly = last_fc.get("crop_center_y", 0.5)
            lw = last_fc.get("crop_width", 0.5625)
            lh = last_fc.get("crop_height", 1.0)
            lc = last_fc.get("crop_confidence", 0.5)
            lst = _map_source_type(last_fc.get("anchor_source_type", "center_frame_default"))
            keyframes.append(_make_keyframe(last_fc, lx, ly, lw, lh, lc, lst))

    return keyframes


def _make_keyframe(
    fc: dict, cx: float, cy: float, cw: float, ch: float,
    confidence: float, source_type: str,
) -> dict[str, Any]:
    return {
        "time_sec": round(fc.get("time_sec", 0.0), 3),
        "center_x": round(cx, 4),
        "center_y": round(cy, 4),
        "width": round(cw, 4),
        "height": round(ch, 4),
        "confidence": round(confidence, 4),
        "source_type": source_type,
    }


def _map_source_type(anchor_type: str) -> str:
    mapping = {
        "observed_ball": "ball_observed",
        "interpolated_ball": "ball_interpolated",
        "carried_forward_ball": "ball_carried_forward",
        "fallback_motion_center": "fallback_motion",
        "last_good_anchor": "last_good_anchor",
        "center_frame_default": "center_default",
    }
    return mapping.get(anchor_type, "center_default")


# ---------------------------------------------------------------------------
# C. Text Overlay Assembly Component
# ---------------------------------------------------------------------------

def _assemble_text_overlay_plan(
    primary_text: str,
    secondary_text: str,
    commentary_text: str | None,
    timing_plan: dict,
    layout_plan: dict,
    caption_mode: str,
    caption_style: str,
    suppression_reason: str | None,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Assemble captions into final overlay entries.

    Enforces: no unsafe overlaps, no impossible timing, suppressed stays suppressed.
    """
    overlays: list[dict[str, Any]] = []

    # Hard Rule 2: Suppressed captions must not reappear
    if caption_mode == "text_suppressed_for_visual_clarity":
        return []

    text_box = layout_plan.get("text_box", {})
    region_label = layout_plan.get("recommended_region_label", "lower_third_center")
    safe_conf = layout_plan.get("layout_confidence", 0.5)

    # Primary overlay
    primary_timing = timing_plan.get("primary")
    if primary_timing and primary_text:
        overlays.append({
            "text_id": "txt_primary",
            "text_role": "primary",
            "text_content": primary_text,
            "start_sec": round(primary_timing.get("start_sec", 0.0), 3),
            "end_sec": round(primary_timing.get("end_sec", 0.0), 3),
            "region_label": region_label,
            "text_box": text_box,
            "style_label": caption_style,
            "safe_layout_confidence": round(safe_conf, 4),
        })

    # Secondary overlay
    secondary_timing = timing_plan.get("secondary")
    if secondary_timing and secondary_text:
        overlays.append({
            "text_id": "txt_secondary",
            "text_role": "secondary",
            "text_content": secondary_text,
            "start_sec": round(secondary_timing.get("start_sec", 0.0), 3),
            "end_sec": round(secondary_timing.get("end_sec", 0.0), 3),
            "region_label": region_label,
            "text_box": text_box,
            "style_label": caption_style,
            "safe_layout_confidence": round(safe_conf * 0.9, 4),
        })

    # Commentary overlay
    commentary_timing = timing_plan.get("commentary")
    if commentary_timing and commentary_text:
        overlays.append({
            "text_id": "txt_commentary",
            "text_role": "commentary",
            "text_content": commentary_text,
            "start_sec": round(commentary_timing.get("start_sec", 0.0), 3),
            "end_sec": round(commentary_timing.get("end_sec", 0.0), 3),
            "region_label": region_label,
            "text_box": text_box,
            "style_label": "football_commentary_light",
            "safe_layout_confidence": round(safe_conf * 0.8, 4),
        })

    return overlays


def _sanitize_text_overlay_plan(text_overlay_plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove malformed text overlays before RG-4 execution."""
    sanitized: list[dict[str, Any]] = []
    for overlay in text_overlay_plan:
        text_content = str(overlay.get("text_content", "")).strip()
        start_sec = float(overlay.get("start_sec", 0.0) or 0.0)
        end_sec = float(overlay.get("end_sec", 0.0) or 0.0)
        text_box = overlay.get("text_box", {})
        if not text_content:
            continue
        if end_sec <= start_sec:
            continue
        if not isinstance(text_box, dict):
            continue
        if not {"x", "y", "w", "h"}.issubset(text_box):
            continue
        sanitized.append(overlay)
    return sanitized


def _determine_caption_plan_status(
    *,
    caption_mode: str,
    suppression_reason: str | None,
    caption_expected_count: int,
    primary_text: str,
    secondary_text: str,
    commentary_text: str | None,
) -> str:
    """Classify the RG-3 caption plan before RG-4 burn-in occurs."""
    if caption_mode == "text_suppressed_for_visual_clarity":
        return "captions_safely_suppressed"
    if caption_expected_count > 0:
        return "captions_planned_for_render"
    if any(str(text).strip() for text in (primary_text, secondary_text, commentary_text or "")):
        return "captions_missing_upstream"
    if suppression_reason:
        return "captions_safely_suppressed"
    return "captions_missing_upstream"


# ---------------------------------------------------------------------------
# D. Render Readiness Scoring Component
# ---------------------------------------------------------------------------

def _compute_render_readiness_score(
    packaging_quality: float,
    framing_quality: float,
    render_quality: float,
    caption_quality: float,
    caption_truth_safety: float,
    export_safety: float,
    missing_crop_penalty: float,
    caption_overlay_penalty: float,
    unstable_penalty: float,
    unsafe_penalty: float,
    low_publishability_penalty: float,
    suppressed_content_penalty: float,
    config: PipelineConfig,
) -> float:
    """Compute final render_readiness_score.

    Formula:
    render_readiness_score =
        0.22 * packaging_quality +
        0.20 * framing_quality +
        0.18 * render_quality +
        0.18 * caption_quality +
        0.12 * caption_truth_safety +
        0.10 * export_safety
        - penalties
    """
    total_penalties = min(1.0,
        missing_crop_penalty * 0.25 +
        caption_overlay_penalty * 0.20 +
        unstable_penalty * 0.15 +
        unsafe_penalty * 0.20 +
        low_publishability_penalty * 0.10 +
        suppressed_content_penalty * 0.10
    )

    raw = (
        0.22 * packaging_quality +
        0.20 * framing_quality +
        0.18 * render_quality +
        0.18 * caption_quality +
        0.12 * caption_truth_safety +
        0.10 * export_safety
        - total_penalties
    )

    return _clamp(raw)


def _compute_export_safety_score(
    blockers: list[str],
    export_status: str,
    config: PipelineConfig,
) -> float:
    """Score export safety based on blockers and status."""
    if export_status in ("blocked_from_export", "suppressed_from_export"):
        return 0.0

    if not blockers:
        return 1.0

    # Each blocker reduces safety
    safety = max(0.0, 1.0 - len(blockers) * 0.25)
    return safety


# ---------------------------------------------------------------------------
# E. Export Blocking Component
# ---------------------------------------------------------------------------

def _determine_export_status(
    blockers: list[str],
    caption_mode: str,
    framing_quality: float,
    render_quality: float,
    caption_truth: float,
    event_type_label: str,
    config: PipelineConfig,
) -> str:
    """Determine export status.

    Hard Rule 1: Clip with critical blockers cannot be marked ready.
    Hard Rule 5: Clearance/unresolved low-value can be suppressed even if renderable.
    """
    critical_blockers = {
        "missing_crop_guidance",
        "invalid_duration",
        "caption_without_safe_text_region",
    }

    # Hard Rule 1 — critical blockers → blocked
    if any(b in critical_blockers for b in blockers):
        return "blocked_from_export"

    # Hard Rule 5 — clearance/unresolved suppression
    if event_type_label in ("likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"):
        if caption_mode == "text_suppressed_for_visual_clarity":
            return "suppressed_from_export"
        # Even if technically renderable, low-value → suppressed
        if framing_quality < config.suppression_render_readiness_threshold:
            return "suppressed_from_export"

    # Suppressed caption mode → suppressed export
    if caption_mode == "text_suppressed_for_visual_clarity":
        return "suppressed_from_export"

    # Non-critical blockers → blocked
    if blockers:
        return "blocked_from_export"

    # Determine ready vs warning
    readiness = min(framing_quality, render_quality, caption_truth)
    if readiness >= config.minimum_render_readiness_threshold:
        return "ready_for_export"

    if readiness >= config.warning_render_readiness_threshold and config.allow_ready_with_warnings:
        return "ready_for_export_with_warnings"

    if readiness < config.suppression_render_readiness_threshold:
        return "suppressed_from_export"

    return "blocked_from_export"


# ---------------------------------------------------------------------------
# F. Export Priority Component
# ---------------------------------------------------------------------------

def _compute_export_priority_score(
    render_readiness: float,
    candidate_confidence: float,
    event_type_label: str,
    blockers: list[str],
    config: PipelineConfig,
) -> float:
    """Assign export priority based on readiness, confidence, event type, blockers."""
    # Base: blend readiness and confidence
    base = 0.6 * render_readiness + 0.4 * candidate_confidence

    # Event type value boost
    type_boost = {
        "likely_shot_like_action": 0.05,
        "likely_dribble_breakthrough": 0.05,
        "likely_cutback_or_final_pass": 0.03,
        "likely_cross_like_delivery": 0.03,
        "likely_scramble_box_action": 0.02,
        "likely_save_like_aftermath": 0.02,
        "likely_clearance_or_reset_touch": -0.05,
        "unresolved_or_ambiguous_action": -0.08,
    }
    base += type_boost.get(event_type_label, 0.0)

    # Blocker penalty
    base -= len(blockers) * 0.10

    return _clamp(base)


# ---------------------------------------------------------------------------
# G/H. Rationale
# ---------------------------------------------------------------------------

def _build_render_rationale(
    event_id: str,
    event_type_label: str,
    render_plan_id: str,
    export_status: str,
    render_readiness: float,
    export_priority: float,
    crop_strategy: str,
    comp_strategy: str,
    caption_mode: str,
    blocker_count: int,
    suppression_reason: str | None,
) -> str:
    """Build honest render rationale."""
    parts = [
        f"Event {event_id} ({event_type_label}): plan={render_plan_id}, "
        f"status={export_status}, readiness={render_readiness:.3f}, "
        f"priority={export_priority:.3f}, crop={crop_strategy}, "
        f"composition={comp_strategy}, caption={caption_mode}, "
        f"blockers={blocker_count}",
    ]
    if suppression_reason:
        parts.append(f"suppression: {suppression_reason}")
    parts.append(
        "Note: This is a render plan and export orchestration layer. "
        "It is not final video rendering unless a renderer is actually integrated. "
        "It is not automatic publishing, aesthetic perfection, or semantic correctness assurance. "
        "It uses upstream crop/composition/caption planning to build render-ready export specifications."
    )
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Penalty computations
# ---------------------------------------------------------------------------

def _compute_missing_crop_plan_penalty(frame_crop_guidance: list[dict]) -> float:
    """Penalize if crop guidance is incomplete or too weak."""
    if not frame_crop_guidance:
        return 0.5
    if len(frame_crop_guidance) < 3:
        return 0.3
    return 0.0


def _compute_caption_overlay_conflict_penalty(
    text_overlay_plan: list[dict],
    rc_event: dict,
    config: PipelineConfig,
) -> float:
    """Penalize if overlay timing/layout conflicts remain unresolved."""
    if not text_overlay_plan:
        return 0.0

    # Check for overlapping overlay entries
    penalty = 0.0
    for i in range(len(text_overlay_plan)):
        for j in range(i + 1, len(text_overlay_plan)):
            o1 = text_overlay_plan[i]
            o2 = text_overlay_plan[j]
            # Time overlap check
            if o1["start_sec"] < o2["end_sec"] and o2["start_sec"] < o1["end_sec"]:
                # Same region overlap
                if o1.get("region_label") == o2.get("region_label"):
                    penalty += 0.3

    return _clamp(min(0.5, penalty))


def _compute_unstable_crop_penalty(
    framing_quality: float,
    render_quality: float,
    caption_quality: float,
    config: PipelineConfig,
) -> float:
    """Penalize if crop/composition/caption combination is too unstable."""
    scores = [framing_quality, render_quality, caption_quality]
    if len(scores) < 2:
        return 0.2

    mean_s = _safe_mean(scores)
    variance = sum((s - mean_s) ** 2 for s in scores) / len(scores)
    std_dev = math.sqrt(variance)

    # High variance = unstable combination
    if std_dev > 0.20:
        return _clamp(min(0.4, std_dev * 1.5))
    return 0.0


def _compute_unsafe_export_penalty(
    blockers: list[str],
    config: PipelineConfig,
) -> float:
    """Penalize if render blockers exist but not severe enough for full block."""
    if not blockers:
        return 0.0
    # Minor blockers contribute to unsafe penalty
    return _clamp(min(0.3, len(blockers) * 0.10))


def _compute_low_publishability_penalty(
    framing_quality: float,
    render_quality: float,
    caption_quality: float,
    caption_truth: float,
    config: PipelineConfig,
) -> float:
    """Penalize if clip is technically renderable but weak in quality/readiness."""
    avg_quality = (framing_quality + render_quality + caption_quality + caption_truth) / 4.0
    if avg_quality < config.minimum_render_readiness_threshold:
        deficit = config.minimum_render_readiness_threshold - avg_quality
        return _clamp(min(0.3, deficit * 0.8))
    return 0.0


def _compute_suppressed_content_penalty(
    caption_mode: str,
    event_type_label: str,
    config: PipelineConfig,
) -> float:
    """Penalize low-value clips that should stay out of export."""
    penalty = 0.0
    if caption_mode == "text_suppressed_for_visual_clarity":
        penalty += 0.2
    if event_type_label in ("likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"):
        penalty += 0.15
    return _clamp(min(0.5, penalty))


# ---------------------------------------------------------------------------
# Disabled result
# ---------------------------------------------------------------------------

def _disabled_result(
    packaged_events: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    results = []
    for idx, ev in enumerate(packaged_events):
        eid = str(ev.get("event_id", ""))
        ck = str(ev.get("candidate_key", ""))
        cs = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        ce = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        results.append({
            "event_id": eid, "candidate_key": ck,
            "render_plan_id": f"rp_{idx:03d}",
            "source_video_path": "source_video.mp4",
            "source_start_sec": round(cs, 3), "source_end_sec": round(ce, 3),
            "output_duration_sec": round(max(ce - cs, 0.001), 3),
            "output_aspect_ratio": config.smart_crop_target_aspect_ratio,
            "crop_keyframes": [],
            "text_overlay_plan": [],
            "render_style_profile": {
                "crop_strategy_label": "fallback_stable_crop",
                "composition_strategy_label": "fallback_safe_composition",
                "caption_mode_label": "text_suppressed_for_visual_clarity",
                "caption_style_label": "minimal_clean",
            },
            "render_readiness_score": 0.0,
            "render_blockers": ["final_render_export_disabled"],
            "export_status": "suppressed_from_export",
            "export_priority_score": 0.0,
            "final_render_rationale": f"Event {eid}: final render export is disabled.",
        })

    return {
        "render_plans": results,
        "summary": {
            "total_render_plans": len(results),
            "ready_for_export_count": 0, "ready_with_warnings_count": 0,
            "blocked_count": 0, "suppressed_count": len(results),
            "avg_render_readiness_score": 0.0, "max_render_readiness_score": 0.0,
            "avg_export_priority_score": 0.0,
            "top_export_candidates": [],
            "status_distribution": {"suppressed_from_export": len(results)},
        },
        "config_used": {"final_render_export_enabled": False},
        "blockers": [{"reason": "final_render_export_disabled"}],
        "honest_limits": (
            "Final render export is disabled. "
            "This is not final video rendering, automatic publishing, or aesthetic perfection."
        ),
    }


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)
