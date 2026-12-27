"""
Render Composition / Subtitle-Safe Framing / Output QA — Batch RG-1

Takes FI-12 packaged clip windows + FI-13 smart crop framing guidance
and produces a final render-ready presentation plan that is safe for:
- 9:16 output
- future subtitles/captions
- scoreboard overlays
- mobile viewing
- clean visual composition

This is NOT:
- final video rendering engine
- actual subtitle generation
- semantic typography understanding
- broadcaster-grade composition analysis
- aesthetic perfection guarantee

It is a deterministic composition planning + QA layer.

Components:
A. subtitle_safe_layout_component
B. action_protection_component
C. scoreboard_protection_component
D. composition_balance_component
E. render_stability_component
F. event_type_composition_profile_component
G. text_recommendation_component
H. render_quality_component
"""
from __future__ import annotations

import math
from typing import Any, List, Optional
from .config import PipelineConfig

# ---------------------------------------------------------------------------
# Composition strategy labels (exactly these 8)
# ---------------------------------------------------------------------------
COMPOSITION_STRATEGIES = [
    "balanced_action_first_composition",
    "subtitle_safe_lower_band_composition",
    "scoreboard_protected_upper_band_composition",
    "dribble_lane_preserving_composition",
    "shot_aftermath_centered_composition",
    "scramble_safe_compact_composition",
    "replay_safe_static_composition",
    "fallback_safe_composition",
]

# Text region labels
TEXT_REGION_LABELS = [
    "lower_third_center",
    "lower_third_left",
    "lower_third_right",
    "mid_safe_band",
    "minimal_text_only",
    "text_not_recommended",
]

# Event type → composition profile
_EVENT_TYPE_COMPOSITION_PROFILE = {
    "likely_shot_like_action": {
        "strategy": "balanced_action_first_composition",
        "preserve_central_impact": True,
        "allow_mild_aftermath_centering": True,
        "text_region_preference": "lower_third_center",
    },
    "likely_cutback_or_final_pass": {
        "strategy": "balanced_action_first_composition",
        "preserve_lateral_lane": True,
        "avoid_crushing_passing_corridor": True,
        "text_region_preference": "lower_third_left",
    },
    "likely_cross_like_delivery": {
        "strategy": "subtitle_safe_lower_band_composition",
        "wider_visible_corridor": True,
        "narrower_lower_text": True,
        "text_region_preference": "lower_third_center",
    },
    "likely_dribble_breakthrough": {
        "strategy": "dribble_lane_preserving_composition",
        "preserve_dribble_lane": True,
        "aggressive_text_avoidance": True,
        "text_region_preference": "lower_third_right",
    },
    "likely_scramble_box_action": {
        "strategy": "scramble_safe_compact_composition",
        "compact_safe_composition": True,
        "reduced_text_footprint": True,
        "protect_central_lower_danger": True,
        "text_region_preference": "minimal_text_only",
    },
    "likely_save_like_aftermath": {
        "strategy": "shot_aftermath_centered_composition",
        "stable_centered_aftermath": True,
        "preserve_reaction_space": True,
        "text_region_preference": "lower_third_center",
    },
    "likely_clearance_or_reset_touch": {
        "strategy": "fallback_safe_composition",
        "conservative_composition": True,
        "basic_lower_third_safe": True,
        "text_region_preference": "lower_third_center",
    },
    "unresolved_or_ambiguous_action": {
        "strategy": "fallback_safe_composition",
        "high_caution": True,
        "text_region_preference": "minimal_text_only",
    },
}

_DEFAULT_COMPOSITION_PROFILE = {
    "strategy": "fallback_safe_composition",
    "text_region_preference": "minimal_text_only",
}


def build_render_composition_plan(
    packaged_events: list[dict[str, Any]],
    *,
    smart_crop_framing_summary: dict[str, Any] | None = None,
    event_typing_summary: dict[str, Any] | None = None,
    scoreboard_state_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build render composition plan for packaged highlight events.

    Parameters
    ----------
    packaged_events : list
        Output from FI-12 highlight_packaging_batch.
    smart_crop_framing_summary : dict
        Output from FI-13 smart_crop_framing. Contains frame_crop_guidance.
    event_typing_summary : dict
        Output from FI-11 event typing inference.
    scoreboard_state_summary : dict
        Output from FI-8 scoreboard state confirmation.
    config : PipelineConfig

    Returns
    -------
    dict
        Per-event composition plan with frame-level guidance, safe regions,
        text recommendations, and quality scores.
    """
    if config is None:
        config = PipelineConfig()

    if not config.render_composition_enabled:
        return _disabled_result(packaged_events, config)

    # Build lookups from upstream summaries
    sc_map = _build_smart_crop_map(smart_crop_framing_summary)
    et_map = _build_event_type_map(event_typing_summary)
    sb_map = _build_scoreboard_map(scoreboard_state_summary)

    results: list[dict[str, Any]] = []
    for ev in packaged_events:
        event_id = str(ev.get("event_id", ""))
        candidate_key = str(ev.get("candidate_key", ""))
        clip_start = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        clip_end = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        ev_type_label = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))

        ev_sc = sc_map.get(event_id, {})
        ev_et = et_map.get(event_id, {})
        ev_sb = sb_map.get(event_id, {})

        frame_crop_guidance = ev_sc.get("frame_crop_guidance", [])
        crop_strategy = ev_sc.get("crop_strategy_label", "fallback_stable_crop")

        comp_profile = _EVENT_TYPE_COMPOSITION_PROFILE.get(
            ev_type_label, _DEFAULT_COMPOSITION_PROFILE)

        dominant_strategy = _select_composition_strategy(
            ev_type_label, crop_strategy, ev_sb, comp_profile, config)

        frame_composition = _build_frame_composition_guidance(
            frame_crop_guidance=frame_crop_guidance,
            clip_start_sec=clip_start,
            clip_end_sec=clip_end,
            event_type_label=ev_type_label,
            composition_profile=comp_profile,
            dominant_strategy=dominant_strategy,
            scoreboard_context=ev_sb,
            config=config,
        )

        # Compute safe regions
        subtitle_safe = _compute_subtitle_safe_regions(frame_composition, config)
        action_protected = _compute_action_protected_region(frame_composition, config)
        scoreboard_protected = _compute_scoreboard_protected_region(ev_sb, config)
        text_recommended = _compute_text_recommended_region(
            frame_composition, subtitle_safe, action_protected,
            ev_type_label, comp_profile, config)

        # Penalties
        subtitle_overlap = _compute_subtitle_overlap_penalty(
            frame_composition, subtitle_safe, action_protected, config)
        scoreboard_overlap = _compute_scoreboard_overlap_penalty(
            frame_composition, scoreboard_protected, config)
        edge_crowding = _compute_edge_crowding_penalty(frame_composition, config)
        unstable_text = _compute_unstable_text_region_penalty(frame_composition, config)
        focal_conflict = _compute_focal_conflict_penalty(
            frame_composition, subtitle_safe, action_protected, config)
        low_confidence = _compute_low_render_confidence_penalty(frame_composition, config)

        # Component scores
        stability_score = _compute_render_stability_score(frame_composition)
        readability_score = _compute_render_readability_score(
            frame_composition, subtitle_safe, config)
        balance_score = _compute_composition_balance_score(frame_composition, config)
        safety_score = _compute_render_safety_score(
            subtitle_overlap, scoreboard_overlap, edge_crowding, config)
        action_protection_score = _compute_action_protection_score(
            frame_composition, action_protected, config)
        text_layout_confidence = text_recommended.get("text_layout_confidence", 0.0)

        render_quality_score = _compute_render_quality_score(
            stability_score, readability_score, balance_score,
            safety_score, action_protection_score, text_layout_confidence,
            subtitle_overlap, scoreboard_overlap, edge_crowding,
            unstable_text, focal_conflict, low_confidence, config)

        status_impact = _compute_render_status_impact(
            render_quality_score, ev_type_label, config)

        rationale = _build_composition_rationale(
            event_id, ev_type_label, dominant_strategy, render_quality_score,
            stability_score, readability_score, balance_score, safety_score,
            subtitle_overlap, scoreboard_overlap, edge_crowding,
            text_recommended.get("recommended_text_region_label", "unknown"),
            status_impact)

        results.append({
            "event_id": event_id,
            "candidate_key": candidate_key,
            "clip_start_sec": round(clip_start, 3),
            "clip_end_sec": round(clip_end, 3),
            "render_canvas_width": config.render_canvas_width,
            "render_canvas_height": config.render_canvas_height,
            "composition_strategy_label": dominant_strategy,
            "subtitle_safe_regions": subtitle_safe,
            "action_protected_region": action_protected,
            "scoreboard_protected_region": scoreboard_protected,
            "text_recommended_region": text_recommended,
            "frame_composition_guidance": frame_composition,
            "render_stability_score": round(stability_score, 4),
            "render_readability_score": round(readability_score, 4),
            "render_balance_score": round(balance_score, 4),
            "render_safety_score": round(safety_score, 4),
            "render_quality_score": round(render_quality_score, 4),
            "status_impact": status_impact,
            "composition_rationale": rationale,
        })

    # Summary
    stability_scores = [r["render_stability_score"] for r in results]
    readability_scores = [r["render_readability_score"] for r in results]
    quality_scores = [r["render_quality_score"] for r in results]
    strategy_counts: dict[str, int] = {}
    for r in results:
        s = r["composition_strategy_label"]
        strategy_counts[s] = strategy_counts.get(s, 0) + 1

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_render_stability_score": round(_safe_mean(stability_scores), 4),
            "avg_render_readability_score": round(_safe_mean(readability_scores), 4),
            "avg_render_quality_score": round(_safe_mean(quality_scores), 4),
            "max_render_quality_score": round(max(quality_scores) if quality_scores else 0.0, 4),
            "high_render_quality_count": sum(
                1 for s in quality_scores if s >= config.render_high_quality_threshold),
            "low_render_quality_count": sum(
                1 for s in quality_scores if s < config.render_low_quality_threshold),
            "strategy_distribution": strategy_counts,
        },
        "config_used": {
            "render_composition_enabled": config.render_composition_enabled,
            "render_canvas_width": config.render_canvas_width,
            "render_canvas_height": config.render_canvas_height,
            "render_subtitle_lower_band_ratio": config.render_subtitle_lower_band_ratio,
            "render_action_protection_margin_ratio": config.render_action_protection_margin_ratio,
            "render_scoreboard_protection_margin_ratio": config.render_scoreboard_protection_margin_ratio,
            "render_max_safe_text_overlap_ratio": config.render_max_safe_text_overlap_ratio,
        },
        "blockers": [],
        "honest_limits": (
            "This is not final video rendering. "
            "This is not subtitle generation. "
            "This is not true scene understanding. "
            "It uses crop guidance, action anchors, scoreboard-safe regions, "
            "and text safety proxies. "
            "It improves final presentation readiness without claiming perfect aesthetics."
        ),
    }


# ---------------------------------------------------------------------------
# Helper: build lookup maps
# ---------------------------------------------------------------------------

def _build_smart_crop_map(sc_summary: dict[str, Any] | None) -> dict[str, dict]:
    if not sc_summary:
        return {}
    result = {}
    for ev in sc_summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result

def _build_event_type_map(et_summary: dict[str, Any] | None) -> dict[str, dict]:
    if not et_summary:
        return {}
    result = {}
    for ev in et_summary.get("events", []):
        eid = str(ev.get("event_id", ""))
        if eid:
            result[eid] = ev
    return result

def _build_scoreboard_map(sb_summary: dict[str, Any] | None) -> dict[str, dict]:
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

def _select_composition_strategy(
    event_type_label: str,
    crop_strategy: str,
    sb_context: dict,
    comp_profile: dict,
    config: PipelineConfig,
) -> str:
    """Select dominant composition strategy based on event type + crop + context."""
    # Replay-safe: favor stability
    if crop_strategy == "replay_resilient_crop":
        return "replay_safe_static_composition"

    # Scoreboard-heavy: protect upper band
    sb_score = float(sb_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_visibility = float(sb_context.get("scoreboard_visibility_signal", 0.0) or 0.0)
    if sb_score >= 0.60 and sb_visibility >= 0.50:
        return "scoreboard_protected_upper_band_composition"

    # Scramble: compact
    if crop_strategy == "scramble_reactive_crop":
        return "scramble_safe_compact_composition"

    # Dribble: preserve lane
    if crop_strategy == "dribble_carry_crop":
        return "dribble_lane_preserving_composition"

    # Shot aftermath: centered
    if crop_strategy == "shot_aftermath_crop":
        return "shot_aftermath_centered_composition"

    # Fallback
    if crop_strategy == "fallback_stable_crop":
        return "fallback_safe_composition"

    # Default from event type profile
    return comp_profile.get("strategy", "balanced_action_first_composition")


# ---------------------------------------------------------------------------
# A. Subtitle Safe Layout Component
# ---------------------------------------------------------------------------

def _compute_subtitle_safe_regions(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Determine where subtitles can safely sit.

    Produces:
    - lower_third safe band
    - mid_safe_band fallback if lower-third unsafe
    - unsafe_for_text zones
    """
    if not frame_composition:
        return {
            "lower_third_safe": {"left": 0.05, "right": 0.95, "top": 0.80, "bottom": 0.98},
            "mid_safe_band": {"left": 0.05, "right": 0.95, "top": 0.60, "bottom": 0.75},
            "unsafe_for_text": [{"label": "scoreboard_zone", "top": 0.0, "bottom": 0.10}],
            "primary_text_region": "lower_third_center",
        }

    lower_band_ratio = config.render_subtitle_lower_band_ratio
    lower_top = 1.0 - lower_band_ratio  # e.g., 0.80
    lower_bottom = 0.98  # Leave small bottom margin

    # Check if lower-third overlaps action too much
    lower_overlaps_action = _check_lower_third_overlaps_action(
        frame_composition, lower_top, lower_bottom, config)

    lower_third_safe = {
        "left": 0.05,
        "right": 0.95,
        "top": round(lower_top, 4),
        "bottom": round(lower_bottom, 4),
        "safe": not lower_overlaps_action,
    }

    # Mid-band fallback
    mid_top = lower_top - 0.15
    mid_bottom = lower_top - 0.02
    mid_safe_band = {
        "left": 0.05,
        "right": 0.95,
        "top": round(mid_top, 4),
        "bottom": round(mid_bottom, 4),
        "safe": True,  # Mid is usually safer
    }

    # Unsafe zones
    unsafe_zones: list[dict] = []
    # Scoreboard zone (upper)
    unsafe_zones.append({"label": "scoreboard_zone", "top": 0.0, "bottom": 0.10})

    if lower_overlaps_action:
        unsafe_zones.append({"label": "lower_action_overlap",
                              "top": lower_top, "bottom": lower_bottom})

    primary = "lower_third_center" if not lower_overlaps_action else "mid_safe_band"

    return {
        "lower_third_safe": lower_third_safe,
        "mid_safe_band": mid_safe_band,
        "unsafe_for_text": unsafe_zones,
        "primary_text_region": primary,
    }


def _check_lower_third_overlaps_action(
    frame_composition: list[dict],
    lower_top: float,
    lower_bottom: float,
    config: PipelineConfig,
) -> bool:
    """Check if lower-third region overlaps action anchors too much."""
    if not frame_composition:
        return False

    overlap_count = 0
    total = len(frame_composition)
    max_overlap = config.render_max_safe_text_overlap_ratio

    for fc in frame_composition:
        anchor_y = fc.get("action_anchor_y", 0.5)
        anchor_x = fc.get("action_anchor_x", 0.5)
        margin = config.render_action_protection_margin_ratio

        # Check if anchor is in lower-third band (with margin)
        if (lower_top - margin) <= anchor_y <= (lower_bottom + margin):
            # Check horizontal overlap
            if 0.10 <= anchor_x <= 0.90:
                overlap_count += 1

    overlap_ratio = overlap_count / max(total, 1)
    return overlap_ratio > max_overlap


# ---------------------------------------------------------------------------
# B. Action Protection Component
# ---------------------------------------------------------------------------

def _compute_action_protected_region(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Reserve protected region around action anchor / motion corridor.

    Uses FI-10 action center + FI-13 crop anchor + event-type profile.
    """
    if not frame_composition:
        return {
            "center_x": 0.5,
            "center_y": 0.5,
            "margin_x": 0.15,
            "margin_y": 0.15,
            "protected": True,
        }

    margin = config.render_action_protection_margin_ratio

    # Compute bounding box of action anchors across frames
    anchor_xs = [fc.get("action_anchor_x", 0.5) for fc in frame_composition]
    anchor_ys = [fc.get("action_anchor_y", 0.5) for fc in frame_composition]

    min_x = min(anchor_xs)
    max_x = max(anchor_xs)
    min_y = min(anchor_ys)
    max_y = max(anchor_ys)

    center_x = (min_x + max_x) / 2.0
    center_y = (min_y + max_y) / 2.0

    # Expand by margin
    protected_left = max(0.0, min_x - margin)
    protected_right = min(1.0, max_x + margin)
    protected_top = max(0.0, min_y - margin)
    protected_bottom = min(1.0, max_y + margin)

    return {
        "center_x": round(center_x, 4),
        "center_y": round(center_y, 4),
        "margin_x": round(margin, 4),
        "margin_y": round(margin, 4),
        "protected_left": round(protected_left, 4),
        "protected_right": round(protected_right, 4),
        "protected_top": round(protected_top, 4),
        "protected_bottom": round(protected_bottom, 4),
        "protected": True,
        "action_span_x": round(max_x - min_x, 4),
        "action_span_y": round(max_y - min_y, 4),
    }


# ---------------------------------------------------------------------------
# C. Scoreboard Protection Component
# ---------------------------------------------------------------------------

def _compute_scoreboard_protected_region(
    sb_context: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Protect scoreboard / overlay zone.

    Defines upper protected zone when scoreboard is active.
    """
    sb_score = float(sb_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    sb_visibility = float(sb_context.get("scoreboard_visibility_signal", 0.0) or 0.0)
    sb_stability = float(sb_context.get("scoreboard_stability_signal", 0.0) or 0.0)

    margin = config.render_scoreboard_protection_margin_ratio

    # Base upper zone
    base_bottom = 0.08  # Default scoreboard zone

    if sb_score >= 0.50 and sb_visibility >= 0.40:
        # Active scoreboard — protect more
        protected_bottom = base_bottom + margin
        active = True
    else:
        # Minimal protection
        protected_bottom = base_bottom
        active = False

    protected_bottom = min(0.20, protected_bottom)  # Cap at 20%

    return {
        "protected_top": 0.0,
        "protected_bottom": round(protected_bottom, 4),
        "protected_left": 0.0,
        "protected_right": 1.0,
        "scoreboard_active": active,
        "scoreboard_confidence": round(sb_score, 4),
        "protected": active,
    }


# ---------------------------------------------------------------------------
# D. Composition Balance Component
# ---------------------------------------------------------------------------

def _compute_composition_balance_score(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> float:
    """Measure whether composition is balanced for mobile viewing.

    Rewards:
    - action not too close to edges
    - enough clean space for text
    - no excessive top-heavy or bottom-heavy bias
    """
    if not frame_composition:
        return 0.5

    signals: list[float] = []

    for fc in frame_composition:
        anchor_x = fc.get("action_anchor_x", 0.5)
        anchor_y = fc.get("action_anchor_y", 0.5)

        # Edge distance score
        edge_dist_x = min(anchor_x, 1.0 - anchor_x)
        edge_dist_y = min(anchor_y, 1.0 - anchor_y)
        edge_score = min(1.0, (edge_dist_x + edge_dist_y) / 0.30)
        signals.append(edge_score * 0.5)

        # Vertical balance: not too top-heavy or bottom-heavy
        vertical_balance = 1.0 - abs(anchor_y - 0.50) * 2.0
        signals.append(max(0.0, vertical_balance) * 0.3)

        # Has clean space (lower third not dominated by action)
        if anchor_y < 0.75:
            signals.append(0.2)
        else:
            signals.append(0.05)

    return _clamp(_safe_mean(signals))


# ---------------------------------------------------------------------------
# E. Render Stability Component
# ---------------------------------------------------------------------------

def _compute_render_stability_score(frame_composition: list[dict]) -> float:
    """Assess whether final presentation is stable enough for publishing.

    Uses FI-13 frame crop guidance: smooth crop, stable subtitle-safe region,
    stable scoreboard avoidance, low jitter.
    """
    if len(frame_composition) < 2:
        return 0.7

    # Compute crop center jitter
    cx_vals = [fc.get("composition_center_x", 0.5) for fc in frame_composition]
    cy_vals = [fc.get("composition_center_y", 0.5) for fc in frame_composition]

    cx_deltas = [abs(cx_vals[i] - cx_vals[i-1]) for i in range(1, len(cx_vals))]
    cy_deltas = [abs(cy_vals[i] - cy_vals[i-1]) for i in range(1, len(cy_vals))]

    avg_cx = _safe_mean(cx_deltas) if cx_deltas else 0.0
    avg_cy = _safe_mean(cy_deltas) if cy_deltas else 0.0

    # Low deltas = high stability
    jitter_score = max(0.0, 1.0 - (avg_cx + avg_cy) * 10.0)

    # Check frame render confidence consistency
    confs = [fc.get("frame_render_confidence", 0.5) for fc in frame_composition]
    conf_mean = _safe_mean(confs)
    if len(confs) > 1:
        conf_var = math.sqrt(sum((c - conf_mean) ** 2 for c in confs) / len(confs))
        conf_stability = max(0.0, 1.0 - conf_var * 3.0)
    else:
        conf_stability = conf_mean

    return _clamp(0.6 * jitter_score + 0.4 * conf_stability)


# ---------------------------------------------------------------------------
# F. Event Type Composition Profile Component
# ---------------------------------------------------------------------------

def _get_composition_profile(event_type_label: str) -> dict:
    return _EVENT_TYPE_COMPOSITION_PROFILE.get(
        event_type_label, _DEFAULT_COMPOSITION_PROFILE)


# ---------------------------------------------------------------------------
# G. Text Recommendation Component
# ---------------------------------------------------------------------------

def _compute_text_recommended_region(
    frame_composition: list[dict],
    subtitle_safe: dict,
    action_protected: dict,
    event_type_label: str,
    comp_profile: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Choose best text placement region for future subtitle/caption layer.

    Outputs:
    - recommended_text_region_label
    - recommended_text_box
    - text_layout_confidence
    """
    if not frame_composition:
        return {
            "recommended_text_region_label": "text_not_recommended",
            "recommended_text_box": {},
            "text_layout_confidence": 0.0,
        }

    lower_safe = subtitle_safe.get("lower_third_safe", {})
    mid_safe = subtitle_safe.get("mid_safe_band", {})
    lower_is_safe = lower_safe.get("safe", True)

    # Check action overlap with lower third
    ap = action_protected
    action_bottom = ap.get("protected_bottom", 0.65)

    # Determine best region
    if lower_is_safe and action_bottom < lower_safe.get("top", 0.80):
        # Lower third is clean
        region = "lower_third_center"
        text_box = {
            "left": lower_safe.get("left", 0.05),
            "right": lower_safe.get("right", 0.95),
            "top": lower_safe.get("top", 0.80),
            "bottom": lower_safe.get("bottom", 0.98),
        }
        confidence = 0.85
    elif lower_is_safe:
        region = "lower_third_center"
        text_box = {
            "left": lower_safe.get("left", 0.05),
            "right": lower_safe.get("right", 0.95),
            "top": max(lower_safe.get("top", 0.80), action_bottom + 0.05),
            "bottom": lower_safe.get("bottom", 0.98),
        }
        confidence = 0.65
    else:
        # Fallback to mid-band
        region = "mid_safe_band"
        text_box = {
            "left": mid_safe.get("left", 0.05),
            "right": mid_safe.get("right", 0.95),
            "top": mid_safe.get("top", 0.65),
            "bottom": mid_safe.get("bottom", 0.78),
        }
        confidence = 0.50

    # Scramble / compact: reduce text footprint
    profile = comp_profile
    if profile.get("reduced_text_footprint"):
        if confidence < config.render_min_text_confidence_threshold:
            region = "minimal_text_only"
            confidence = 0.30
        else:
            confidence *= 0.8
            region = "minimal_text_only"

    # Unresolved: high caution
    if event_type_label == "unresolved_or_ambiguous_action":
        if confidence < config.render_min_text_confidence_threshold:
            region = "text_not_recommended"
            confidence = 0.15

    # Hard Rule 5: If no safe region, mark text_not_recommended
    if confidence < config.render_min_text_confidence_threshold:
        region = "text_not_recommended"
        text_box = {}
        confidence = 0.10

    return {
        "recommended_text_region_label": region,
        "recommended_text_box": {k: round(v, 4) for k, v in text_box.items()} if text_box else {},
        "text_layout_confidence": round(_clamp(confidence), 4),
    }


# ---------------------------------------------------------------------------
# H. Render Quality Component
# ---------------------------------------------------------------------------

def _compute_render_readability_score(
    frame_composition: list[dict],
    subtitle_safe: dict,
    config: PipelineConfig,
) -> float:
    """Compute render readability score.

    Based on: subtitle safety, text region stability, clean space availability.
    """
    if not frame_composition:
        return 0.4

    lower_safe = subtitle_safe.get("lower_third_safe", {})
    has_clean_lower = lower_safe.get("safe", False)

    # Text region stability across frames
    text_regions = []
    for fc in frame_composition:
        crop_b = fc.get("crop_bottom", 1.0)
        # Available text space below crop
        text_space = 1.0 - crop_b
        text_regions.append(text_space)

    if len(text_regions) > 1:
        space_var = math.sqrt(
            sum((t - _safe_mean(text_regions)) ** 2 for t in text_regions) / len(text_regions))
        space_stability = max(0.0, 1.0 - space_var * 5.0)
    else:
        space_stability = 0.7

    readability = 0.5 + 0.3 * (1.0 if has_clean_lower else 0.0) + 0.2 * space_stability
    return _clamp(readability)


def _compute_render_safety_score(
    subtitle_overlap: float,
    scoreboard_overlap: float,
    edge_crowding: float,
    config: PipelineConfig,
) -> float:
    """Compute render safety score from penalties."""
    base = 1.0
    deductions = (
        subtitle_overlap * 0.4 +
        scoreboard_overlap * 0.35 +
        edge_crowding * 0.25
    )
    return _clamp(max(0.0, base - deductions))


def _compute_action_protection_score(
    frame_composition: list[dict],
    action_protected: dict,
    config: PipelineConfig,
) -> float:
    """Score how well action is protected from text/UI intrusion."""
    if not frame_composition:
        return 0.5

    ap = action_protected
    span_x = ap.get("action_span_x", 0.0)
    span_y = ap.get("action_span_y", 0.0)

    # Compact action = easier to protect
    compactness = max(0.0, 1.0 - (span_x + span_y))

    # Check how many frames have action in safe zone
    safe_count = 0
    for fc in frame_composition:
        ax = fc.get("action_anchor_x", 0.5)
        ay = fc.get("action_anchor_y", 0.5)
        if 0.15 <= ax <= 0.85 and 0.15 <= ay <= 0.85:
            safe_count += 1

    safe_ratio = safe_count / max(len(frame_composition), 1)

    return _clamp(0.5 * compactness + 0.5 * safe_ratio)


def _compute_subtitle_overlap_penalty(
    frame_composition: list[dict],
    subtitle_safe: dict,
    action_protected: dict,
    config: PipelineConfig,
) -> float:
    """Penalize if subtitle-safe region overlaps action too much."""
    if not frame_composition:
        return 0.0

    lower_safe = subtitle_safe.get("lower_third_safe", {})
    if not lower_safe:
        return 0.3  # Unknown = assume overlap

    ap = action_protected
    action_bottom = ap.get("protected_bottom", 0.65)
    lower_top = lower_safe.get("top", 0.80)

    # Overlap if action extends into lower-third zone
    overlap = max(0.0, action_bottom - lower_top + config.render_action_protection_margin_ratio)
    return _clamp(min(0.5, overlap * 3.0))


def _compute_scoreboard_overlap_penalty(
    frame_composition: list[dict],
    scoreboard_protected: dict,
    config: PipelineConfig,
) -> float:
    """Penalize if composition conflicts with scoreboard overlay zone."""
    if not scoreboard_protected.get("protected", False):
        return 0.0

    sb_bottom = scoreboard_protected.get("protected_bottom", 0.08)

    # Check if action anchors are in scoreboard zone
    conflict_count = 0
    for fc in frame_composition:
        ay = fc.get("action_anchor_y", 0.5)
        if ay <= sb_bottom + 0.05:
            conflict_count += 1

    conflict_ratio = conflict_count / max(len(frame_composition), 1)
    return _clamp(min(0.4, conflict_ratio * 0.8))


def _compute_edge_crowding_penalty(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> float:
    """Penalize if action sits too close to crop edges."""
    if not frame_composition:
        return 0.2

    crowd_count = 0
    edge_threshold = 0.08

    for fc in frame_composition:
        ax = fc.get("action_anchor_x", 0.5)
        ay = fc.get("action_anchor_y", 0.5)
        if ax < edge_threshold or ax > (1.0 - edge_threshold) or \
           ay < edge_threshold or ay > (1.0 - edge_threshold):
            crowd_count += 1

    crowd_ratio = crowd_count / len(frame_composition)
    return _clamp(min(0.5, crowd_ratio * 0.8))


def _compute_unstable_text_region_penalty(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> float:
    """Penalize if safe text region moves too much frame-to-frame."""
    if len(frame_composition) < 3:
        return 0.0

    # Check text space variance
    text_spaces = [1.0 - fc.get("crop_bottom", 1.0) for fc in frame_composition]
    mean_ts = _safe_mean(text_spaces)
    if len(text_spaces) > 1:
        ts_var = math.sqrt(
            sum((t - mean_ts) ** 2 for t in text_spaces) / len(text_spaces))
    else:
        ts_var = 0.0

    if ts_var > config.render_text_stability_threshold:
        return _clamp(min(0.4, (ts_var - config.render_text_stability_threshold) * 2.0))
    return 0.0


def _compute_focal_conflict_penalty(
    frame_composition: list[dict],
    subtitle_safe: dict,
    action_protected: dict,
    config: PipelineConfig,
) -> float:
    """Penalize if action region and text region compete heavily."""
    if not frame_composition:
        return 0.0

    ap = action_protected
    lower_safe = subtitle_safe.get("lower_third_safe", {})

    action_bottom = ap.get("protected_bottom", 0.65)
    lower_top = lower_safe.get("top", 0.80)
    margin = config.render_action_protection_margin_ratio

    # Conflict if action zone and text zone overlap significantly
    overlap = max(0.0, action_bottom + margin - lower_top)
    return _clamp(min(0.5, overlap * 4.0))


def _compute_low_render_confidence_penalty(
    frame_composition: list[dict],
    config: PipelineConfig,
) -> float:
    """Penalize if framing is too weak/noisy for confident presentation."""
    if not frame_composition:
        return 0.5

    low_conf_count = sum(
        1 for fc in frame_composition
        if fc.get("frame_render_confidence", 0.5) < config.render_min_text_confidence_threshold)
    low_ratio = low_conf_count / len(frame_composition)

    return _clamp(min(0.5, low_ratio * 0.8))


def _compute_render_quality_score(
    stability_score: float,
    readability_score: float,
    balance_score: float,
    safety_score: float,
    action_protection_score: float,
    text_layout_confidence: float,
    subtitle_overlap: float,
    scoreboard_overlap: float,
    edge_crowding: float,
    unstable_text: float,
    focal_conflict: float,
    low_confidence: float,
    config: PipelineConfig,
) -> float:
    """Compute final render_quality_score.

    Formula:
    render_quality_score =
        0.22 * stability +
        0.22 * readability +
        0.18 * balance +
        0.18 * safety +
        0.10 * action_protection +
        0.10 * text_layout_confidence
        - penalties
    """
    total_penalties = (
        subtitle_overlap * 0.25 +
        scoreboard_overlap * 0.20 +
        edge_crowding * 0.15 +
        unstable_text * 0.15 +
        focal_conflict * 0.15 +
        low_confidence * 0.10
    )

    raw_score = (
        0.22 * stability_score +
        0.22 * readability_score +
        0.18 * balance_score +
        0.18 * safety_score +
        0.10 * action_protection_score +
        0.10 * text_layout_confidence
        - total_penalties
    )

    return _clamp(raw_score)


def _compute_render_status_impact(
    render_quality_score: float,
    event_type_label: str,
    config: PipelineConfig,
) -> str:
    """Determine downstream status impact."""
    is_capped = event_type_label in (
        "likely_clearance_or_reset_touch",
        "unresolved_or_ambiguous_action",
    )

    if render_quality_score >= config.render_high_quality_threshold and not is_capped:
        return "boosted"
    elif render_quality_score < config.render_low_quality_threshold:
        return "ranked_lower"
    elif is_capped and render_quality_score >= config.render_high_quality_threshold:
        return "unchanged"
    else:
        return "unchanged"


def _build_composition_rationale(
    event_id: str,
    event_type_label: str,
    dominant_strategy: str,
    render_quality_score: float,
    stability_score: float,
    readability_score: float,
    balance_score: float,
    safety_score: float,
    subtitle_overlap: float,
    scoreboard_overlap: float,
    edge_crowding: float,
    text_region: str,
    status_impact: str,
) -> str:
    """Build honest composition rationale."""
    parts = [
        f"Event {event_id} ({event_type_label}): render_quality={render_quality_score:.3f}, "
        f"strategy={dominant_strategy}, stability={stability_score:.3f}, "
        f"readability={readability_score:.3f}, balance={balance_score:.3f}, "
        f"safety={safety_score:.3f}, subtitle_overlap={subtitle_overlap:.3f}, "
        f"scoreboard_overlap={scoreboard_overlap:.3f}, edge_crowding={edge_crowding:.3f}, "
        f"text_region={text_region}, status={status_impact}",
    ]
    parts.append(
        "Note: This is deterministic composition planning using crop guidance, "
        "action anchors, scoreboard-safe regions, and text safety proxies. "
        "It is not final video rendering, subtitle generation, "
        "true scene understanding, or aesthetic perfection. "
        "It improves final presentation readiness for 9:16 output."
    )
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Frame-level composition guidance builder
# ---------------------------------------------------------------------------

def _build_frame_composition_guidance(
    *,
    frame_crop_guidance: list[dict],
    clip_start_sec: float,
    clip_end_sec: float,
    event_type_label: str,
    composition_profile: dict,
    dominant_strategy: str,
    scoreboard_context: dict,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Build frame-level composition guidance."""
    if not frame_crop_guidance:
        return _build_fallback_frame_composition(clip_start_sec, clip_end_sec, config)

    fps = max(config.sample_fps, 1.0)
    comp_profile = composition_profile

    frame_composition: list[dict[str, Any]] = []

    for fc in frame_crop_guidance:
        crop_cx = fc.get("crop_center_x", 0.5)
        crop_cy = fc.get("crop_center_y", 0.5)
        crop_w = fc.get("crop_width", 0.5625)
        crop_h = fc.get("crop_height", 1.0)

        # Derive crop bounds
        half_w = crop_w / 2.0
        half_h = crop_h / 2.0
        crop_left = max(0.0, crop_cx - half_w)
        crop_top = max(0.0, crop_cy - half_h)
        crop_right = min(1.0, crop_cx + half_w)
        crop_bottom = min(1.0, crop_cy + half_h)

        # Action region (around anchor)
        anchor_x = fc.get("action_anchor_x", crop_cx)
        anchor_y = fc.get("action_anchor_y", crop_cy)
        action_margin = config.render_action_protection_margin_ratio
        action_region = {
            "center_x": round(anchor_x, 4),
            "center_y": round(anchor_y, 4),
            "left": round(max(0.0, anchor_x - action_margin), 4),
            "right": round(min(1.0, anchor_x + action_margin), 4),
            "top": round(max(0.0, anchor_y - action_margin), 4),
            "bottom": round(min(1.0, anchor_y + action_margin), 4),
        }

        # Subtitle safe region (lower third)
        lower_band = config.render_subtitle_lower_band_ratio
        subtitle_region = {
            "left": 0.05,
            "right": 0.95,
            "top": round(1.0 - lower_band, 4),
            "bottom": 0.98,
        }

        # Scoreboard region
        sb_bottom = 0.08
        sb_score = float(scoreboard_context.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
        if sb_score >= 0.50:
            sb_bottom = min(0.15, sb_bottom + config.render_scoreboard_protection_margin_ratio)
        scoreboard_region = {
            "left": 0.0,
            "right": 1.0,
            "top": 0.0,
            "bottom": round(sb_bottom, 4),
            "active": sb_score >= 0.50,
        }

        # Text avoidance regions
        text_avoidance = [scoreboard_region]
        if anchor_y > (1.0 - lower_band - action_margin):
            text_avoidance.append({
                "label": "action_in_lower_third",
                "left": round(max(0.0, anchor_x - action_margin * 2), 4),
                "right": round(min(1.0, anchor_x + action_margin * 2), 4),
                "top": round(1.0 - lower_band, 4),
                "bottom": 0.98,
            })

        # Composition center
        comp_cx = crop_cx
        comp_cy = crop_cy

        # Frame render confidence (from FI-13 crop confidence)
        frame_render_confidence = fc.get("crop_confidence", 0.5) * 0.6 + \
                                   fc.get("anchor_reliability", 0.5) * 0.4

        # Composition flags
        flags: list[str] = []
        if scoreboard_region["active"]:
            flags.append("scoreboard_active")
        if anchor_y > (1.0 - lower_band):
            flags.append("action_in_text_zone")
        if anchor_x < 0.15 or anchor_x > 0.85:
            flags.append("action_near_edge")
        if dominant_strategy == "replay_safe_static_composition":
            flags.append("replay_safe_layout")

        frame_composition.append({
            "frame_index": fc.get("frame_index", 0),
            "time_sec": fc.get("time_sec", 0.0),
            "crop_left": round(crop_left, 4),
            "crop_top": round(crop_top, 4),
            "crop_right": round(crop_right, 4),
            "crop_bottom": round(crop_bottom, 4),
            "action_region": action_region,
            "subtitle_safe_region": subtitle_region,
            "scoreboard_region": scoreboard_region,
            "text_avoidance_regions": text_avoidance,
            "composition_center_x": round(comp_cx, 4),
            "composition_center_y": round(comp_cy, 4),
            "frame_render_confidence": round(frame_render_confidence, 4),
            "frame_composition_flags": flags,
        })

    return frame_composition


def _build_fallback_frame_composition(
    clip_start_sec: float,
    clip_end_sec: float,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Build fallback composition when no crop guidance exists."""
    fps = max(config.sample_fps, 1.0)
    start_frame = int(clip_start_sec * fps)
    end_frame = int(clip_end_sec * fps)

    lower_band = config.render_subtitle_lower_band_ratio
    sb_bottom = 0.08

    frames = []
    for fi in range(start_frame, end_frame + 1):
        frames.append({
            "frame_index": fi,
            "time_sec": round(fi / fps, 3),
            "crop_left": round((1.0 - 9.0/16.0) / 2, 4),
            "crop_top": 0.0,
            "crop_right": round((1.0 + 9.0/16.0) / 2, 4),
            "crop_bottom": 1.0,
            "action_region": {
                "center_x": 0.5, "center_y": 0.5,
                "left": 0.38, "right": 0.62, "top": 0.38, "bottom": 0.62,
            },
            "subtitle_safe_region": {
                "left": 0.05, "right": 0.95,
                "top": round(1.0 - lower_band, 4), "bottom": 0.98,
            },
            "scoreboard_region": {
                "left": 0.0, "right": 1.0,
                "top": 0.0, "bottom": sb_bottom, "active": False,
            },
            "text_avoidance_regions": [{"label": "scoreboard_zone",
                                         "left": 0.0, "right": 1.0,
                                         "top": 0.0, "bottom": sb_bottom}],
            "composition_center_x": 0.5,
            "composition_center_y": 0.5,
            "frame_render_confidence": 0.30,
            "frame_composition_flags": ["fallback_layout"],
        })

    return frames


# ---------------------------------------------------------------------------
# Disabled result
# ---------------------------------------------------------------------------

def _disabled_result(
    packaged_events: list[dict],
    config: PipelineConfig,
) -> dict[str, Any]:
    results = []
    for ev in packaged_events:
        eid = str(ev.get("event_id", ""))
        ck = str(ev.get("candidate_key", ""))
        cs = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        ce = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        results.append({
            "event_id": eid, "candidate_key": ck,
            "clip_start_sec": round(cs, 3), "clip_end_sec": round(ce, 3),
            "render_canvas_width": config.render_canvas_width,
            "render_canvas_height": config.render_canvas_height,
            "composition_strategy_label": "fallback_safe_composition",
            "subtitle_safe_regions": {},
            "action_protected_region": {},
            "scoreboard_protected_region": {},
            "text_recommended_region": {
                "recommended_text_region_label": "text_not_recommended",
                "recommended_text_box": {},
                "text_layout_confidence": 0.0,
            },
            "frame_composition_guidance": [],
            "render_stability_score": 0.0,
            "render_readability_score": 0.0,
            "render_balance_score": 0.0,
            "render_safety_score": 0.0,
            "render_quality_score": 0.0,
            "status_impact": "unchanged",
            "composition_rationale": f"Event {eid}: render composition is disabled.",
        })

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_render_stability_score": 0.0,
            "avg_render_readability_score": 0.0,
            "avg_render_quality_score": 0.0,
            "max_render_quality_score": 0.0,
            "high_render_quality_count": 0,
            "low_render_quality_count": len(results),
            "strategy_distribution": {"fallback_safe_composition": len(results)},
        },
        "config_used": {"render_composition_enabled": False},
        "blockers": [{"reason": "render_composition_disabled"}],
        "honest_limits": (
            "Render composition is disabled. No layout guidance generated. "
            "This is not final video rendering, subtitle generation, "
            "true scene understanding, or aesthetic perfection."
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
