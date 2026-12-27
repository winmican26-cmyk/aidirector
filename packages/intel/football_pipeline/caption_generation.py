"""
Caption / Commentary Generation System — Batch RG-2

Generates short-form, platform-ready football captions/commentary overlays.

This is NOT:
- true commentary or factual match reporting
- player identification
- broadcaster-grade commentary
- perfect narration or exact match-event truth
- live commentator replacement

It is a controlled, short-form, football-aware caption/commentary layer.

Components:
A. event_type_to_caption_intent_component
B. truth_safety_component
C. short_form_text_generation_component
D. style_profile_component
E. caption_timing_component
F. caption_layout_component
G. suppression_and_minimalism_component
H. caption_quality_component
"""
from __future__ import annotations

import math
import random
from typing import Any, List, Optional
from .config import PipelineConfig
from .caption_variation_engine import upgrade_caption_generation_result

# ---------------------------------------------------------------------------
# Caption mode labels (exactly these 5)
# ---------------------------------------------------------------------------
CAPTION_MODES = [
    "single_hook_caption",
    "two_stage_caption",
    "minimal_reaction_caption",
    "commentary_light_caption",
    "text_suppressed_for_visual_clarity",
]

# Style labels (exactly these 5)
STYLE_LABELS = [
    "viral_short_hook",
    "football_commentary_light",
    "reaction_punch",
    "calm_descriptive",
    "minimal_clean",
]

# ---------------------------------------------------------------------------
# Caption vocabulary — short, punchy, non-factual
# ---------------------------------------------------------------------------

# Primary hooks by event type intent
_SHOT_HOOKS = [
    "BIG SHOT", "WHAT A HIT", "ON TARGET", "DANGER",
    "BIG CHANCE", "SHOT AWAY", "HE GOES FOR IT",
]

_CUTBACK_HOOKS = [
    "NICE SETUP", "KILLER BALL", "FINAL BALL", "GOOD LOOK",
    "THROUGH BALL", "NICE PLAY", "SET UP NICELY",
]

_CROSS_HOOKS = [
    "BIG CROSS", "INCOMING", "DELIVERED", "WHIPPED IN",
    "CROSSED IN", "SENT IN", "DANGER ARRIVES",
]

_DRIBBLE_HOOKS = [
    "WHAT A RUN", "THROUGH HE GOES", "UNREAL MOVE",
    "BEATEN THE DEFENDER", "DRIVING FORWARD", "ON A RUN",
]

_SCRAMBLE_HOOKS = [
    "CHAOS IN THE BOX", "MESSY BUT DANGEROUS", "BOX MADNESS",
    "LOOSE BALL DANGER", "ALL OVER THE PLACE", "SCRAPED CLEAR",
]

_SAVE_HOOKS = [
    "WHAT A SAVE", "DENIED", "HE KEEPS IT OUT",
    "GOOD STOP", "KEEPER SAVES", "HOLDING FIRM",
]

_CLEARANCE_HOOKS = [
    "CLEARED", "RELIEF", "GOT IT CLEAR",
]

_AMBIGUOUS_HOOKS = [
    "INTERESTING SEQUENCE", "SOMETHING HAPPENING",
]

# Secondary captions (2-stage)
_SHOT_SECONDARY = [
    "ON FRAME", "BIG MOMENT", "OFF THE MARK", "GOOD STRIKE",
]
_CUTBACK_SECONDARY = [
    "RIGHT PLACE", "NICE TOUCH", "WELL PLAYED",
]
_CROSS_SECONDARY = [
    "INTO THE MIX", "LOOKING DANGEROUS", "IN THE AREA",
]
_DRIBBLE_SECONDARY = [
    "STRAIGHT THROUGH", "CAN'T STOP HIM", "MOMENTUM",
]
_SCRAMBLE_SECONDARY = [
    "SO MESSY", "ANYTHING CAN HAPPEN", "DANGEROUS MOMENT",
]
_SAVE_SECONDARY = [
    "HOW DID THAT STAY OUT", "BIG REACTION", "TOP SAVE",
]

# Commentary light (short descriptive)
_COMMENTARY_TEMPLATES = {
    "likely_shot_like_action": [
        "Ball struck with purpose — the crowd reacts",
        "A chance to test the keeper — pressure builds",
    ],
    "likely_cutback_or_final_pass": [
        "A nice bit of buildup — the final ball arrives",
        "Good movement — the pass finds its man",
    ],
    "likely_cross_like_delivery": [
        "Ball whipped into the box — danger incoming",
        "A driven cross — bodies gather in the area",
    ],
    "likely_dribble_breakthrough": [
        "Carrying the ball forward — defender turned",
        "A surge of momentum — the run continues",
    ],
    "likely_scramble_box_action": [
        "Chaotic moments in the area — anything can happen",
        "Loose ball in the box — defenders scrambling",
    ],
    "likely_save_like_aftermath": [
        "The keeper was equal to it — a vital stop",
        "A strong denial — the attack goes begging",
    ],
    "likely_clearance_or_reset_touch": [],  # Usually suppressed
    "unresolved_or_ambiguous_action": [],  # Usually suppressed
}

# Suppression reasons
_SUPPRESSION_REASONS = {
    "low_truth_safety": "Caption too risky — evidence too weak for strong text",
    "no_safe_text_region": "No safe text region available from render composition",
    "ambiguous_event": "Event type unresolved — suppressing to avoid overclaim",
    "weak_render_quality": "Render quality too low for reliable caption placement",
    "text_region_unstable": "Text region too unstable frame-to-frame",
    "clearance_type": "Clearance/reset type — defaulting to minimal text",
}


def build_caption_generation_plan(
    packaged_events: list[dict[str, Any]],
    *,
    event_typing_summary: dict[str, Any] | None = None,
    highlight_packaging_summary: dict[str, Any] | None = None,
    smart_crop_framing_summary: dict[str, Any] | None = None,
    render_composition_summary: dict[str, Any] | None = None,
    broadcast_payoff_summary: dict[str, Any] | None = None,
    scoreboard_state_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build caption generation plan for packaged highlight events.

    Consumes FI-11 event typing, FI-12 packaging, FI-13 framing,
    RG-1 render composition, FI-7 broadcast payoff, FI-8 scoreboard state.

    Returns per-clip caption plans with timing, layout, and quality scores.
    """
    if config is None:
        config = PipelineConfig()

    if not config.caption_generation_enabled:
        return _disabled_result(packaged_events, config)

    # Build lookup maps
    et_map = _build_event_type_map(event_typing_summary)
    hp_map = _build_highlight_packaging_map(highlight_packaging_summary)
    sc_map = _build_smart_crop_map(smart_crop_framing_summary)
    rc_map = _build_render_composition_map(render_composition_summary)
    bp_map = _build_broadcast_payoff_map(broadcast_payoff_summary)
    sb_map = _build_scoreboard_map(scoreboard_state_summary)

    results: list[dict[str, Any]] = []
    for ev in packaged_events:
        event_id = str(ev.get("event_id", ""))
        candidate_key = str(ev.get("candidate_key", ""))
        clip_start = float(ev.get("clip_start_sec", ev.get("start_sec", 0.0)))
        clip_end = float(ev.get("clip_end_sec", ev.get("end_sec", 0.0)))
        clip_peak = float(ev.get("clip_peak_sec", (clip_start + clip_end) / 2.0))
        ev_type_label = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))

        ev_et = et_map.get(event_id, {})
        ev_hp = hp_map.get(event_id, {})
        ev_sc = sc_map.get(event_id, {})
        ev_rc = rc_map.get(event_id, {})
        ev_bp = bp_map.get(event_id, {})
        ev_sb = sb_map.get(event_id, {})

        # A. Caption intent from event type
        caption_intent = _event_type_to_caption_intent(ev_type_label, config)

        # B. Truth safety score
        truth_safety_score = _compute_truth_safety_score(
            ev_type_label, ev_et, ev_sc, ev_bp, config)

        # G. Suppression check
        suppression = _check_suppression(
            ev_type_label, truth_safety_score, ev_rc, ev_et, config)

        if suppression["suppressed"]:
            # Suppressed result
            mode = suppression.get("mode", "text_suppressed_for_visual_clarity")
            style = suppression.get("style", "minimal_clean")
            result = _build_suppressed_result(
                event_id, candidate_key, clip_start, clip_end,
                mode, style, suppression.get("reason", ""),
                truth_safety_score, config)
            results.append(result)
            continue

        # C. Generate caption text
        primary_text = _generate_primary_caption(
            ev_type_label, caption_intent, truth_safety_score, config)
        secondary_text = _generate_secondary_caption(
            ev_type_label, caption_intent, truth_safety_score, config)
        commentary_text = _generate_commentary_text(
            ev_type_label, caption_intent, truth_safety_score, config)
        caption_text_fallback_applied = False

        # Determine caption mode
        caption_mode = _determine_caption_mode(
            ev_type_label, primary_text, secondary_text, commentary_text,
            truth_safety_score, suppression, config)

        if caption_mode != "text_suppressed_for_visual_clarity":
            if not primary_text and not secondary_text:
                primary_text = get_safe_fallback(ev_type_label)
                caption_text_fallback_applied = True

        # D. Style profile
        style_label = _determine_style_profile(
            ev_type_label, truth_safety_score, ev_sc, ev_rc, caption_mode, config)

        # E. Caption timing
        timing_plan = _compute_caption_timing(
            clip_start, clip_end, clip_peak, caption_mode, ev_type_label, config)

        # F. Caption layout (uses RG-1)
        layout_plan = _compute_caption_layout(ev_rc, config)

        # H. Caption quality
        overclaim_penalty = _compute_overclaim_penalty(ev_type_label, primary_text, truth_safety_score, config)
        visual_conflict = _compute_visual_conflict_penalty(layout_plan, ev_rc, config)
        timing_mismatch = _compute_timing_mismatch_penalty(timing_plan, clip_peak, config)
        verbosity = _compute_verbosity_penalty(primary_text, secondary_text, config)
        ambiguity = _compute_ambiguity_penalty(ev_type_label, truth_safety_score, config)
        layout_instability = _compute_layout_instability_penalty(layout_plan, ev_rc, config)

        caption_quality = _compute_caption_quality(
            truth_safety_score,
            _compute_hook_strength(primary_text, style_label, config),
            layout_plan.get("layout_confidence", 0.0),
            timing_plan.get("timing_fit_score", 0.5),
            _compute_style_fit_score(style_label, ev_type_label, config),
            overclaim_penalty, visual_conflict, timing_mismatch,
            verbosity, ambiguity, layout_instability, config)

        # Status impact
        status_impact = _compute_caption_status_impact(
            caption_quality, truth_safety_score, caption_mode, config)

        # Rationale
        rationale = _build_caption_rationale(
            event_id, ev_type_label, caption_mode, style_label,
            primary_text, caption_quality, truth_safety_score,
            layout_plan.get("layout_confidence", 0.0),
            status_impact)

        results.append({
            "event_id": event_id,
            "candidate_key": candidate_key,
            "clip_start_sec": round(clip_start, 3),
            "clip_end_sec": round(clip_end, 3),
            "clip_peak_sec": round(clip_peak, 3),
            "caption_mode_label": caption_mode,
            "caption_style_label": style_label,
            "primary_caption_text": primary_text,
            "secondary_caption_text": secondary_text,
            "commentary_text": commentary_text,
            "caption_text_fallback_applied": caption_text_fallback_applied,
            "caption_truth_safety_score": round(truth_safety_score, 4),
            "caption_quality_score": round(caption_quality, 4),
            "caption_confidence_score": round(caption_quality, 4),
            "caption_timing_plan": timing_plan,
            "caption_layout_plan": layout_plan,
            "text_suppression_reason": None,
            "status_impact": status_impact,
            "caption_rationale": rationale,
        })

    # Summary
    quality_scores = [r["caption_quality_score"] for r in results]
    truth_scores = [r["caption_truth_safety_score"] for r in results]
    mode_counts: dict[str, int] = {}
    style_counts: dict[str, int] = {}
    for r in results:
        mode_counts[r["caption_mode_label"]] = mode_counts.get(r["caption_mode_label"], 0) + 1
        style_counts[r["caption_style_label"]] = style_counts.get(r["caption_style_label"], 0) + 1

    result = {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_caption_quality_score": round(_safe_mean(quality_scores), 4),
            "max_caption_quality_score": round(max(quality_scores) if quality_scores else 0.0, 4),
            "avg_caption_truth_safety_score": round(_safe_mean(truth_scores), 4),
            "caption_ready_count": sum(1 for r in results if r["caption_mode_label"] != "text_suppressed_for_visual_clarity"),
            "caption_suppressed_count": sum(1 for r in results if r["caption_mode_label"] == "text_suppressed_for_visual_clarity"),
            "mode_distribution": mode_counts,
            "style_distribution": style_counts,
        },
        "config_used": {
            "caption_generation_enabled": config.caption_generation_enabled,
            "caption_max_primary_words": config.caption_max_primary_words,
            "caption_max_secondary_words": config.caption_max_secondary_words,
            "caption_max_commentary_words": config.caption_max_commentary_words,
            "caption_truth_safety_threshold": config.caption_truth_safety_threshold,
            "caption_strong_hook_threshold": config.caption_strong_hook_threshold,
            "caption_suppression_threshold": config.caption_suppression_threshold,
            "caption_allow_commentary_light_mode": config.caption_allow_commentary_light_mode,
            "caption_allow_two_stage_caption": config.caption_allow_two_stage_caption,
            "caption_intelligence_upgrade_enabled": config.caption_intelligence_upgrade_enabled,
            "caption_variation_enabled": config.caption_variation_enabled,
            "caption_two_stage_variation_enabled": config.caption_two_stage_variation_enabled,
            "caption_fallback_seed_strategy": config.caption_fallback_seed_strategy,
        },
        "blockers": [],
        "honest_limits": (
            "This is not true commentary. "
            "This is not factual match reporting. "
            "This is not player identification. "
            "It uses event typing, packaging, crop safety, and render-safe layout proxies. "
            "It improves short-form caption readiness without claiming semantic certainty."
        ),
    }
    return upgrade_caption_generation_result(result, config=config)


# ---------------------------------------------------------------------------
# Helper: build lookup maps
# ---------------------------------------------------------------------------

def _build_event_type_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}

def _build_highlight_packaging_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}

def _build_smart_crop_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}

def _build_render_composition_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}

def _build_broadcast_payoff_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}

def _build_scoreboard_map(s: dict[str, Any] | None) -> dict[str, dict]:
    if not s:
        return {}
    return {str(e.get("event_id", "")): e for e in s.get("events", []) if e.get("event_id")}


# ---------------------------------------------------------------------------
# A. Event Type → Caption Intent
# ---------------------------------------------------------------------------

def _event_type_to_caption_intent(
    event_type_label: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Convert FI-11 event type into caption intent."""
    intent_map = {
        "likely_shot_like_action": {
            "intent": "impact_finish_payoff",
            "captionable": True,
            "allow_strong_hook": True,
            "factual_risk": "medium",
        },
        "likely_cutback_or_final_pass": {
            "intent": "setup_final_ball",
            "captionable": True,
            "allow_strong_hook": True,
            "factual_risk": "low",
        },
        "likely_cross_like_delivery": {
            "intent": "service_danger_arriving",
            "captionable": True,
            "allow_strong_hook": True,
            "factual_risk": "low",
        },
        "likely_dribble_breakthrough": {
            "intent": "carry_breakthrough_momentum",
            "captionable": True,
            "allow_strong_hook": True,
            "factual_risk": "low",
        },
        "likely_scramble_box_action": {
            "intent": "chaos_loose_ball_danger",
            "captionable": True,
            "allow_strong_hook": False,
            "factual_risk": "medium",
        },
        "likely_save_like_aftermath": {
            "intent": "denial_reaction",
            "captionable": True,
            "allow_strong_hook": True,
            "factual_risk": "medium",
        },
        "likely_clearance_or_reset_touch": {
            "intent": "suppressed_minimal",
            "captionable": False,
            "allow_strong_hook": False,
            "factual_risk": "low",
        },
        "unresolved_or_ambiguous_action": {
            "intent": "conservative_suppress",
            "captionable": False,
            "allow_strong_hook": False,
            "factual_risk": "high",
        },
    }
    return intent_map.get(event_type_label, {
        "intent": "conservative_suppress",
        "captionable": False,
        "allow_strong_hook": False,
        "factual_risk": "high",
    })


# ---------------------------------------------------------------------------
# B. Truth Safety Component
# ---------------------------------------------------------------------------

def _compute_truth_safety_score(
    event_type_label: str,
    et_context: dict,
    sc_context: dict,
    bp_context: dict,
    config: PipelineConfig,
) -> float:
    """Score how safe it is to make claims.

    Higher = safer to caption.
    Considers event type, broadcast payoff, crop framing quality.
    """
    signals: list[float] = []

    # Event type safety base
    type_safety = {
        "likely_shot_like_action": 0.70,
        "likely_cutback_or_final_pass": 0.75,
        "likely_cross_like_delivery": 0.72,
        "likely_dribble_breakthrough": 0.78,
        "likely_scramble_box_action": 0.55,
        "likely_save_like_aftermath": 0.60,
        "likely_clearance_or_reset_touch": 0.40,
        "unresolved_or_ambiguous_action": 0.25,
    }
    signals.append(type_safety.get(event_type_label, 0.30))

    # Broadcast payoff confirmation boosts truth safety
    bp_score = float(bp_context.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    if bp_score >= 0.50:
        signals.append(min(0.85, 0.60 + bp_score * 0.25))

    # Smart crop framing quality affects how confidently we caption
    sc_quality = float(sc_context.get("framing_quality_score", 0.0) or 0.0)
    if sc_quality >= 0.60:
        signals.append(min(0.80, 0.50 + sc_quality * 0.30))

    return _clamp(_safe_mean(signals))


# ---------------------------------------------------------------------------
# C. Short Form Text Generation
# ---------------------------------------------------------------------------

def _generate_primary_caption(
    event_type_label: str,
    caption_intent: dict,
    truth_safety_score: float,
    config: PipelineConfig,
) -> str:
    """Generate primary caption (1-5 words)."""
    if not caption_intent.get("captionable", False):
        return ""

    hooks = {
        "likely_shot_like_action": _SHOT_HOOKS,
        "likely_cutback_or_final_pass": _CUTBACK_HOOKS,
        "likely_cross_like_delivery": _CROSS_HOOKS,
        "likely_dribble_breakthrough": _DRIBBLE_HOOKS,
        "likely_scramble_box_action": _SCRAMBLE_HOOKS,
        "likely_save_like_aftermath": _SAVE_HOOKS,
        "likely_clearance_or_reset_touch": _CLEARANCE_HOOKS,
        "unresolved_or_ambiguous_action": _AMBIGUOUS_HOOKS,
    }

    candidates = hooks.get(event_type_label, _AMBIGUOUS_HOOKS)
    if not candidates:
        return ""

    # Select deterministically (first available for now)
    text = candidates[0]

    # Enforce word limit
    words = text.split()
    if len(words) > config.caption_max_primary_words:
        text = " ".join(words[:config.caption_max_primary_words])

    # If truth safety is low, use safer text
    if truth_safety_score < config.caption_truth_safety_threshold:
        safer = {
            "likely_shot_like_action": "DANGER",
            "likely_scramble_box_action": "BOX ACTION",
            "likely_save_like_aftermath": "DENIED",
        }
        text = safer.get(event_type_label, "INTERESTING")

    return text


def _generate_secondary_caption(
    event_type_label: str,
    caption_intent: dict,
    truth_safety_score: float,
    config: PipelineConfig,
) -> str:
    """Generate secondary caption (1-6 words)."""
    if not caption_intent.get("captionable", False):
        return ""

    secondaries = {
        "likely_shot_like_action": _SHOT_SECONDARY,
        "likely_cutback_or_final_pass": _CUTBACK_SECONDARY,
        "likely_cross_like_delivery": _CROSS_SECONDARY,
        "likely_dribble_breakthrough": _DRIBBLE_SECONDARY,
        "likely_scramble_box_action": _SCRAMBLE_SECONDARY,
        "likely_save_like_aftermath": _SAVE_SECONDARY,
    }

    candidates = secondaries.get(event_type_label, [])
    if not candidates:
        return ""

    text = candidates[0]
    words = text.split()
    if len(words) > config.caption_max_secondary_words:
        text = " ".join(words[:config.caption_max_secondary_words])

    if truth_safety_score < config.caption_truth_safety_threshold:
        return ""

    return text


def _generate_commentary_text(
    event_type_label: str,
    caption_intent: dict,
    truth_safety_score: float,
    config: PipelineConfig,
) -> str | None:
    """Generate optional commentary text (short, not essay-like)."""
    if not config.caption_allow_commentary_light_mode:
        return None

    if not caption_intent.get("captionable", False):
        return None

    if truth_safety_score < config.caption_truth_safety_threshold:
        return None

    templates = _COMMENTARY_TEMPLATES.get(event_type_label, [])
    if not templates:
        return None

    text = templates[0]
    words = text.split()
    if len(words) > config.caption_max_commentary_words:
        text = " ".join(words[:config.caption_max_commentary_words])

    return text


def get_safe_fallback(event_type: str) -> str:
    mapping = {
        "likely_shot_like_action": ["BIG CHANCE", "SO CLOSE", "WHAT A HIT"],
        "likely_dribble_breakthrough": ["WHAT A RUN", "TOO QUICK", "HE'S FLYING"],
        "likely_scramble_box_action": ["CHAOS", "SCRAMBLE", "STILL ALIVE"],
        "likely_cross_like_delivery": ["BALL IN", "DANGEROUS DELIVERY"],
        "likely_cutback_or_final_pass": ["WHAT A PASS", "BIG OPENING"],
        "likely_save_like_aftermath": ["HOW DID THAT STAY OUT", "UNREAL STOP"],
    }
    candidates = mapping.get(event_type, ["BIG MOMENT"])
    return random.Random(event_type or "default").choice(candidates)


# ---------------------------------------------------------------------------
# D. Style Profile Component
# ---------------------------------------------------------------------------

def _determine_style_profile(
    event_type_label: str,
    truth_safety_score: float,
    sc_context: dict,
    rc_context: dict,
    caption_mode: str,
    config: PipelineConfig,
) -> str:
    """Map clip type + confidence + render safety into style label."""
    # Strong shot-like + strong payoff → viral_short_hook
    if event_type_label == "likely_shot_like_action" and truth_safety_score >= 0.70:
        return "viral_short_hook"

    # Dribble-breakthrough + decent space → reaction_punch
    if event_type_label == "likely_dribble_breakthrough" and truth_safety_score >= 0.60:
        return "reaction_punch"

    # Scramble with decent truth → reaction_punch
    if event_type_label == "likely_scramble_box_action" and truth_safety_score >= 0.55:
        return "reaction_punch"

    # Stable replay-like aftermath → football_commentary_light
    if event_type_label == "likely_save_like_aftermath" and truth_safety_score >= 0.55:
        return "football_commentary_light"

    # Cutback/cross with good truth → football_commentary_light
    if event_type_label in ("likely_cutback_or_final_pass", "likely_cross_like_delivery"):
        if truth_safety_score >= 0.60:
            return "football_commentary_light"

    # Suppressed → minimal_clean
    if caption_mode == "text_suppressed_for_visual_clarity":
        return "minimal_clean"

    if caption_mode == "minimal_reaction_caption":
        return "minimal_clean"

    # Lower-confidence → calm_descriptive
    if truth_safety_score < config.caption_truth_safety_threshold:
        return "calm_descriptive"

    # Default
    return "viral_short_hook"


# ---------------------------------------------------------------------------
# E. Caption Timing Component
# ---------------------------------------------------------------------------

def _compute_caption_timing(
    clip_start: float,
    clip_end: float,
    clip_peak: float,
    caption_mode: str,
    event_type_label: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Determine when captions appear and exit.

    Suggested behavior:
    - primary hook appears before peak
    - strongest text lands near peak
    - aftermath text only if event type supports it
    - do not overcrowd short clips
    """
    clip_duration = max(clip_end - clip_start, 0.001)
    timing_fit_score = 0.7  # Default

    if caption_mode == "single_hook_caption":
        # Single hook: appears 1-2s before peak, exits 1-2s after
        primary_start = max(clip_start, clip_peak - 2.0)
        primary_end = min(clip_end, clip_peak + 1.5)
        primary_phase = "pre_peak" if primary_start < clip_peak else "peak"

        timing_fit_score = 0.75

        return {
            "primary": {
                "start_sec": round(primary_start, 3),
                "end_sec": round(primary_end, 3),
                "phase": primary_phase,
            },
            "secondary": None,
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "two_stage_caption" and config.caption_allow_two_stage_caption:
        # Primary before peak, secondary at/near peak
        primary_start = max(clip_start, clip_peak - 3.0)
        primary_end = min(clip_end, clip_peak - 0.5)
        secondary_start = max(clip_start, clip_peak - 0.8)
        secondary_end = min(clip_end, clip_peak + 2.0)

        timing_fit_score = 0.80

        return {
            "primary": {
                "start_sec": round(primary_start, 3),
                "end_sec": round(primary_end, 3),
                "phase": "pre_peak",
            },
            "secondary": {
                "start_sec": round(secondary_start, 3),
                "end_sec": round(secondary_end, 3),
                "phase": "peak",
            },
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "commentary_light_caption":
        # Commentary text appears after peak
        primary_start = max(clip_start, clip_peak - 1.5)
        primary_end = min(clip_end, clip_peak + 1.0)

        timing_fit_score = 0.65

        return {
            "primary": {
                "start_sec": round(primary_start, 3),
                "end_sec": round(primary_end, 3),
                "phase": "peak",
            },
            "secondary": None,
            "commentary": {
                "start_sec": round(min(clip_end, clip_peak + 1.0), 3),
                "end_sec": round(clip_end, 3),
                "phase": "post_peak",
            },
            "timing_fit_score": round(timing_fit_score, 4),
        }

    elif caption_mode == "minimal_reaction_caption":
        # Minimal: brief flash at peak
        flash_start = max(clip_start, clip_peak - 1.0)
        flash_end = min(clip_end, clip_peak + 1.0)

        timing_fit_score = 0.50

        return {
            "primary": {
                "start_sec": round(flash_start, 3),
                "end_sec": round(flash_end, 3),
                "phase": "peak",
            },
            "secondary": None,
            "commentary": None,
            "timing_fit_score": round(timing_fit_score, 4),
        }

    else:
        # Suppressed
        return {
            "primary": None,
            "secondary": None,
            "commentary": None,
            "timing_fit_score": 0.0,
        }


# ---------------------------------------------------------------------------
# F. Caption Layout Component (uses RG-1)
# ---------------------------------------------------------------------------

def _compute_caption_layout(
    rc_context: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Use RG-1 output to choose safe text placement.

    Consumes text_recommended_region, subtitle_safe_regions,
    action_protected_region, scoreboard_protected_region.
    """
    text_rec = rc_context.get("text_recommended_region", {})
    subtitle_safe = rc_context.get("subtitle_safe_regions", {})
    action_protected = rc_context.get("action_protected_region", {})
    scoreboard_protected = rc_context.get("scoreboard_protected_region", {})

    region_label = text_rec.get("recommended_text_region_label", "text_not_recommended")
    text_box = text_rec.get("recommended_text_box", {})
    layout_confidence = text_rec.get("text_layout_confidence", 0.0)

    # Compute text box center and dimensions
    if text_box:
        tb_x = (text_box.get("left", 0.05) + text_box.get("right", 0.95)) / 2.0
        tb_y = (text_box.get("top", 0.80) + text_box.get("bottom", 0.98)) / 2.0
        tb_w = text_box.get("right", 0.95) - text_box.get("left", 0.05)
        tb_h = text_box.get("bottom", 0.98) - text_box.get("top", 0.80)
    else:
        tb_x, tb_y, tb_w, tb_h = 0.5, 0.88, 0.5, 0.10

    # Check if two-line is safe
    lower_safe = subtitle_safe.get("lower_third_safe", {})
    safe_for_two_line = lower_safe.get("safe", False) and layout_confidence >= config.caption_layout_confidence_threshold

    # Check scoreboard conflict
    sb_conflict = False
    if scoreboard_protected.get("protected", False):
        sb_bottom = scoreboard_protected.get("protected_bottom", 0.08)
        if tb_y < sb_bottom + 0.05:
            sb_conflict = True

    if sb_conflict:
        layout_confidence *= 0.6

    return {
        "recommended_region_label": region_label,
        "text_box": {
            "x": round(tb_x, 4),
            "y": round(tb_y, 4),
            "w": round(tb_w, 4),
            "h": round(tb_h, 4),
        },
        "layout_confidence": round(layout_confidence, 4),
        "safe_for_two_line": safe_for_two_line,
        "scoreboard_conflict": sb_conflict,
    }


# ---------------------------------------------------------------------------
# G. Suppression and Minimalism Component
# ---------------------------------------------------------------------------

def _check_suppression(
    event_type_label: str,
    truth_safety_score: float,
    rc_context: dict,
    et_context: dict,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Check if caption should be suppressed or minimized."""
    # Hard Rule 2: Clearance/reset and ambiguous → minimal or suppressed
    if event_type_label == "likely_clearance_or_reset_touch":
        return {
            "suppressed": True,
            "mode": "text_suppressed_for_visual_clarity",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["clearance_type"],
        }

    if event_type_label == "unresolved_or_ambiguous_action":
        return {
            "suppressed": True,
            "mode": "text_suppressed_for_visual_clarity",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["ambiguous_event"],
        }

    # Hard Rule 1: Low truth safety → suppress
    if truth_safety_score < config.caption_suppression_threshold:
        return {
            "suppressed": True,
            "mode": "text_suppressed_for_visual_clarity",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["low_truth_safety"],
        }

    # Hard Rule 3: No safe text region → suppress
    text_rec = rc_context.get("text_recommended_region", {})
    region = text_rec.get("recommended_text_region_label", "")
    if region == "text_not_recommended":
        return {
            "suppressed": True,
            "mode": "text_suppressed_for_visual_clarity",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["no_safe_text_region"],
        }

    # Weak render quality → suppress
    rc_quality = float(rc_context.get("render_quality_score", 0.0) or 0.0)
    if rc_quality < config.caption_suppression_threshold:
        return {
            "suppressed": True,
            "mode": "text_suppressed_for_visual_clarity",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["weak_render_quality"],
        }

    # Unstable text region → minimal
    text_conf = text_rec.get("text_layout_confidence", 0.0)
    if text_conf < config.caption_layout_confidence_threshold:
        return {
            "suppressed": True,
            "mode": "minimal_reaction_caption",
            "style": "minimal_clean",
            "reason": _SUPPRESSION_REASONS["text_region_unstable"],
        }

    return {"suppressed": False}


def _determine_caption_mode(
    event_type_label: str,
    primary_text: str,
    secondary_text: str,
    commentary_text: str | None,
    truth_safety_score: float,
    suppression: dict,
    config: PipelineConfig,
) -> str:
    """Determine caption mode based on context."""
    if suppression.get("suppressed"):
        return suppression.get("mode", "text_suppressed_for_visual_clarity")

    # Two-stage: primary + secondary both present
    if primary_text and secondary_text and config.caption_allow_two_stage_caption:
        if truth_safety_score >= config.caption_truth_safety_threshold:
            return "two_stage_caption"

    # Commentary light
    if commentary_text and config.caption_allow_commentary_light_mode:
        if truth_safety_score >= config.caption_truth_safety_threshold:
            return "commentary_light_caption"

    # Single hook
    if primary_text:
        return "single_hook_caption"

    # Minimal
    return "minimal_reaction_caption"


# ---------------------------------------------------------------------------
# H. Caption Quality Component
# ---------------------------------------------------------------------------

def _compute_hook_strength(
    primary_text: str,
    style_label: str,
    config: PipelineConfig,
) -> float:
    """Score hook strength."""
    if not primary_text:
        return 0.0

    word_count = len(primary_text.split())
    if word_count == 0:
        return 0.0

    # Shorter is punchier (up to a point)
    length_score = min(1.0, word_count / config.caption_max_primary_words)

    # Style boost
    style_boost = {
        "viral_short_hook": 1.0,
        "reaction_punch": 0.9,
        "football_commentary_light": 0.7,
        "calm_descriptive": 0.5,
        "minimal_clean": 0.3,
    }

    return _clamp(length_score * style_boost.get(style_label, 0.5))


def _compute_style_fit_score(
    style_label: str,
    event_type_label: str,
    config: PipelineConfig,
) -> float:
    """Score how well style fits event type."""
    good_fits = {
        ("likely_shot_like_action", "viral_short_hook"): 1.0,
        ("likely_dribble_breakthrough", "reaction_punch"): 1.0,
        ("likely_scramble_box_action", "reaction_punch"): 0.9,
        ("likely_save_like_aftermath", "football_commentary_light"): 0.9,
        ("likely_cutback_or_final_pass", "football_commentary_light"): 0.8,
        ("likely_cross_like_delivery", "football_commentary_light"): 0.8,
        ("likely_clearance_or_reset_touch", "minimal_clean"): 1.0,
        ("unresolved_or_ambiguous_action", "minimal_clean"): 1.0,
    }
    return good_fits.get((event_type_label, style_label), 0.5)


def _compute_overclaim_penalty(
    event_type_label: str,
    primary_text: str,
    truth_safety_score: float,
    config: PipelineConfig,
) -> float:
    """Penalize captions that say more than evidence supports."""
    if not primary_text:
        return 0.0

    # Check for factual claims that should be avoided
    factual_words = {"GOAL", "SCORED", "ASSIST", "SAVE", "RED CARD", "PENALTY"}
    text_upper = primary_text.upper()
    has_factual = any(w in text_upper for w in factual_words)

    if has_factual and truth_safety_score < config.caption_strong_hook_threshold:
        return 0.4

    # Low truth safety with strong text = overclaim
    if truth_safety_score < config.caption_truth_safety_threshold and len(primary_text.split()) >= 3:
        return 0.2

    return 0.0


def _compute_visual_conflict_penalty(
    layout_plan: dict,
    rc_context: dict,
    config: PipelineConfig,
) -> float:
    """Penalize captions placed where action/scoreboard is unsafe."""
    penalty = 0.0

    if layout_plan.get("scoreboard_conflict", False):
        penalty += 0.25

    layout_conf = layout_plan.get("layout_confidence", 0.0)
    if layout_conf < config.caption_layout_confidence_threshold:
        penalty += 0.15

    return _clamp(min(0.5, penalty))


def _compute_timing_mismatch_penalty(
    timing_plan: dict,
    clip_peak: float,
    config: PipelineConfig,
) -> float:
    """Penalize text that appears too early, too late, or overstays."""
    primary = timing_plan.get("primary")
    if not primary:
        return 0.3  # No timing = mismatch

    start = primary.get("start_sec", 0.0)
    end = primary.get("end_sec", 0.0)

    # Check if primary is well before or after peak
    peak = clip_peak
    if start > peak + 1.0:
        return 0.3  # Too late
    if end < peak - 2.0:
        return 0.2  # Too early

    return 0.0


def _compute_verbosity_penalty(
    primary_text: str,
    secondary_text: str,
    config: PipelineConfig,
) -> float:
    """Penalize bloated captions."""
    penalty = 0.0

    if primary_text:
        words = len(primary_text.split())
        if words > config.caption_max_primary_words:
            penalty += 0.2

    if secondary_text:
        words = len(secondary_text.split())
        if words > config.caption_max_secondary_words:
            penalty += 0.15

    return _clamp(min(0.4, penalty))


def _compute_ambiguity_penalty(
    event_type_label: str,
    truth_safety_score: float,
    config: PipelineConfig,
) -> float:
    """Penalize strong text on unresolved clips."""
    if event_type_label == "unresolved_or_ambiguous_action":
        return 0.3

    if truth_safety_score < config.caption_suppression_threshold:
        return 0.2

    return 0.0


def _compute_layout_instability_penalty(
    layout_plan: dict,
    rc_context: dict,
    config: PipelineConfig,
) -> float:
    """Penalize multi-line captioning when region stability is weak."""
    layout_conf = layout_plan.get("layout_confidence", 0.0)
    safe_two = layout_plan.get("safe_for_two_line", False)

    if safe_two and layout_conf < config.caption_timing_fit_threshold:
        return 0.15

    return 0.0


def _compute_caption_quality(
    truth_safety_score: float,
    hook_strength: float,
    layout_confidence: float,
    timing_fit: float,
    style_fit: float,
    overclaim_penalty: float,
    visual_conflict: float,
    timing_mismatch: float,
    verbosity: float,
    ambiguity: float,
    layout_instability: float,
    config: PipelineConfig,
) -> float:
    """Compute final caption_quality_score.

    Formula:
    caption_quality_score =
        0.25 * truth_safety +
        0.20 * hook_strength +
        0.15 * layout_confidence +
        0.15 * timing_fit +
        0.10 * style_fit +
        0.15 * (1 - total_penalties)
    """
    total_penalties = min(1.0,
        overclaim_penalty * 0.30 +
        visual_conflict * 0.20 +
        timing_mismatch * 0.15 +
        verbosity * 0.15 +
        ambiguity * 0.10 +
        layout_instability * 0.10
    )

    raw = (
        0.25 * truth_safety_score +
        0.20 * hook_strength +
        0.15 * layout_confidence +
        0.15 * timing_fit +
        0.10 * style_fit +
        0.15 * (1.0 - total_penalties)
    )

    return _clamp(raw)


def _compute_caption_status_impact(
    caption_quality: float,
    truth_safety: float,
    caption_mode: str,
    config: PipelineConfig,
) -> str:
    """Determine caption readiness status."""
    if caption_mode == "text_suppressed_for_visual_clarity":
        return "caption_suppressed"

    if caption_quality >= config.caption_strong_hook_threshold and truth_safety >= 0.65:
        return "caption_ready"

    if caption_quality < config.caption_suppression_threshold:
        return "caption_weak"

    return "caption_partial"


def _build_caption_rationale(
    event_id: str,
    event_type_label: str,
    caption_mode: str,
    style_label: str,
    primary_text: str,
    caption_quality: float,
    truth_safety: float,
    layout_confidence: float,
    status_impact: str,
) -> str:
    """Build honest caption rationale."""
    text_display = primary_text if primary_text else "(none)"
    parts = [
        f"Event {event_id} ({event_type_label}): mode={caption_mode}, style={style_label}, "
        f"primary='{text_display}', quality={caption_quality:.3f}, "
        f"truth_safety={truth_safety:.3f}, layout_conf={layout_confidence:.3f}, "
        f"status={status_impact}",
    ]
    parts.append(
        "Note: This is short-form caption generation using event typing, packaging, "
        "crop safety, and render-safe layout proxies. "
        "It is not true commentary, factual match reporting, player identification, "
        "or broadcaster-grade commentary. "
        "It improves short-form caption readiness without claiming semantic certainty."
    )
    return "; ".join(parts)


def _build_suppressed_result(
    event_id: str,
    candidate_key: str,
    clip_start: float,
    clip_end: float,
    mode: str,
    style: str,
    reason: str,
    truth_safety: float,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a suppressed/minimal result."""
    return {
        "event_id": event_id,
        "candidate_key": candidate_key,
        "clip_start_sec": round(clip_start, 3),
        "clip_end_sec": round(clip_end, 3),
        "clip_peak_sec": round((clip_start + clip_end) / 2, 3),
        "caption_mode_label": mode,
        "caption_style_label": style,
        "primary_caption_text": "",
        "secondary_caption_text": "",
        "commentary_text": None,
        "caption_truth_safety_score": round(truth_safety, 4),
        "caption_quality_score": round(_clamp(truth_safety * 0.5), 4),
        "caption_confidence_score": round(_clamp(truth_safety * 0.5), 4),
        "caption_timing_plan": {
            "primary": None, "secondary": None, "commentary": None,
            "timing_fit_score": 0.0,
        },
        "caption_layout_plan": {
            "recommended_region_label": "text_not_recommended",
            "text_box": {}, "layout_confidence": 0.0,
            "safe_for_two_line": False, "scoreboard_conflict": False,
        },
        "text_suppression_reason": reason,
        "status_impact": "caption_suppressed",
        "caption_rationale": f"Event {event_id}: caption suppressed — {reason}.",
    }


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
            "clip_peak_sec": round((cs + ce) / 2, 3),
            "caption_mode_label": "text_suppressed_for_visual_clarity",
            "caption_style_label": "minimal_clean",
            "primary_caption_text": "",
            "secondary_caption_text": "",
            "commentary_text": None,
            "caption_truth_safety_score": 0.0,
            "caption_quality_score": 0.0,
            "caption_confidence_score": 0.0,
            "caption_timing_plan": {"primary": None, "secondary": None, "commentary": None, "timing_fit_score": 0.0},
            "caption_layout_plan": {"recommended_region_label": "text_not_recommended", "text_box": {}, "layout_confidence": 0.0, "safe_for_two_line": False, "scoreboard_conflict": False},
            "text_suppression_reason": "Caption generation is disabled.",
            "status_impact": "caption_suppressed",
            "caption_rationale": f"Event {eid}: caption generation is disabled.",
        })

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_caption_quality_score": 0.0, "max_caption_quality_score": 0.0,
            "avg_caption_truth_safety_score": 0.0,
            "caption_ready_count": 0, "caption_suppressed_count": len(results),
            "mode_distribution": {"text_suppressed_for_visual_clarity": len(results)},
            "style_distribution": {"minimal_clean": len(results)},
        },
        "config_used": {"caption_generation_enabled": False},
        "blockers": [{"reason": "caption_generation_disabled"}],
        "honest_limits": (
            "Caption generation is disabled. "
            "This is not true commentary, factual match reporting, player identification."
        ),
    }


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)
