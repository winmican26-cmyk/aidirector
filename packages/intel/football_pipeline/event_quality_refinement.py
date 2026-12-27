from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def refine_event_quality(
    *,
    event: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Score and optionally down-rank / suppress a dribble or build-up candidate.

    Uses only lightweight signals already available from the existing
    detection pipelines.  Does NOT add new models, tracking, or ball
    detection.

    Returns a refinement dict that can be merged back into the candidate
    or used for ranking adjustments.
    """
    if not config.quality_refinement_enabled:
        return {
            "refined_quality_score": None,
            "quality_breakdown": {},
            "refined_rationale": "Quality refinement is disabled.",
            "quality_blockers": ["quality_refinement_disabled"],
            "status_impact": "unchanged",
        }

    event_type = str(event.get("event_type") or "")

    if event_type in ("dribble_candidate", "dribble_sequence_candidate"):
        return _refine_dribble_quality(event, config=config)
    if event_type in ("build_up_candidate",):
        return _refine_buildup_quality(event, config=config)

    return {
        "refined_quality_score": None,
        "quality_breakdown": {},
        "refined_rationale": f"Unknown event type: {event_type}",
        "quality_blockers": ["unsupported_event_type"],
        "status_impact": "unchanged",
    }


def refine_event_quality_batch(
    *,
    events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Batch-refine quality for a list of events."""
    results: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []

    for event in events:
        refinement = refine_event_quality(event=event, config=config)
        entry = {
            "asset": event.get("asset"),
            "event_type": event.get("event_type"),
            "event_index": event.get("event_index"),
            "original_score": event.get("final_score"),
            **refinement,
        }
        results.append(entry)
        if refinement.get("quality_blockers"):
            blockers.append(
                {
                    "asset": event.get("asset"),
                    "event_type": event.get("event_type"),
                    "event_index": event.get("event_index"),
                    "reasons": refinement["quality_blockers"],
                }
            )

    return {
        "refined_events": results,
        "blockers": blockers,
    }


# ---------------------------------------------------------------------------
# Dribble quality refinement
# ---------------------------------------------------------------------------

def _refine_dribble_quality(
    event: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    breakdown = event.get("score_breakdown") or {}

    sustained = float(breakdown.get("sustained_motion_score", 0.0) or 0.0)
    stability = float(breakdown.get("motion_stability_score", 0.0) or 0.0)
    directional = float(breakdown.get("directional_continuity_score", 0.0) or 0.0)
    low_cut = float(breakdown.get("low_cut_density_score", 0.0) or 0.0)
    attack = float(breakdown.get("attack_phase_build_score", 0.0) or 0.0)
    audio = float(breakdown.get("audio_support_score", 0.0) or 0.0)

    # --- Sustained progression stability ---
    # A meaningful dribble needs sustained motion + stability.  If motion is
    # high but unstable, it is likely generic chaos, not a clean dribble.
    progression_stability = min(1.0, (sustained * 0.5) + (stability * 0.3) + (directional * 0.2))

    # --- Motion continuity shape ---
    # High sustained + high directional = continuous forward motion.
    # High sustained + low directional = random scrambling.
    motion_continuity_shape = min(1.0, sustained * directional)

    # --- Context compactness ---
    # A tight, focused window is more likely meaningful than a dilated one.
    duration = float((event.get("candidate_window") or {}).get("duration_seconds", 0.0) or 0.0)
    preferred_duration = 5.0  # sweet spot for dribble
    if duration > 0:
        context_compactness = max(0.0, 1.0 - abs(duration - preferred_duration) / max(1.0, preferred_duration))
    else:
        context_compactness = 0.0

    # --- Overlong-window penalty ---
    overlong_penalty = 0.0
    if duration > 8.0:
        overlong_penalty = min(0.3, (duration - 8.0) / 10.0)

    # --- Weak-signal penalty ---
    weak_signal_penalty = 0.0
    if sustained < 0.3 and directional < 0.3:
        weak_signal_penalty += 0.25
    if stability < 0.2:
        weak_signal_penalty += 0.15
    if low_cut < 0.2:
        weak_signal_penalty += 0.1

    # --- Duplicate-style penalty (overlapping windows with very similar scores) ---
    # Simplified: if event_index > 0 and original score is very close to a
    # hypothetical baseline, penalise slightly.
    duplicate_penalty = 0.0
    event_index = int(event.get("event_index", 0) or 0)
    if event_index > 2:
        duplicate_penalty = min(0.1, event_index * 0.01)

    # --- Weighted combination ---
    weights = config.quality_refinement_weights or {
        "progression_stability": 0.30,
        "motion_continuity_shape": 0.25,
        "context_compactness": 0.15,
        "attack_phase_coherence": 0.15,
        "audio_support": 0.15,
    }
    refined = (
        float(weights.get("progression_stability", 0.30)) * progression_stability
        + float(weights.get("motion_continuity_shape", 0.25)) * motion_continuity_shape
        + float(weights.get("context_compactness", 0.15)) * context_compactness
        + float(weights.get("attack_phase_coherence", 0.15)) * attack
        + float(weights.get("audio_support", 0.15)) * audio
    )

    # Apply penalties.
    penalty_mode = str(config.quality_refinement_penalty_mode or "additive")
    if penalty_mode == "additive":
        refined = max(0.0, refined - overlong_penalty - weak_signal_penalty - duplicate_penalty)
    elif penalty_mode == "multiplicative":
        penalty_factor = max(0.0, 1.0 - overlong_penalty - weak_signal_penalty - duplicate_penalty)
        refined = refined * penalty_factor

    refined = round(max(0.0, min(1.0, refined)), 4)

    # --- Status impact ---
    original_score = float(event.get("final_score", 0.0) or 0.0)
    dribble_min = float(config.dribble_quality_min_score or 0.0)
    status_impact = "unchanged"
    if refined < dribble_min:
        status_impact = "suppressed" if original_score >= dribble_min else "already_below"
    elif refined < original_score * 0.7:
        status_impact = "ranked_lower"

    # --- Rationale ---
    rationale = (
        f"Dribble quality refined to {refined:.3f}. "
        f"Progression stability {progression_stability:.3f}, "
        f"motion continuity shape {motion_continuity_shape:.3f}, "
        f"context compactness {context_compactness:.3f}."
    )
    if overlong_penalty > 0:
        rationale += f" Overlong penalty −{overlong_penalty:.3f}."
    if weak_signal_penalty > 0:
        rationale += f" Weak-signal penalty −{weak_signal_penalty:.3f}."
    if duplicate_penalty > 0:
        rationale += f" Duplicate-style penalty −{duplicate_penalty:.3f}."
    if status_impact != "unchanged":
        rationale += f" Status: {status_impact}."

    return {
        "refined_quality_score": refined,
        "quality_breakdown": {
            "progression_stability": round(progression_stability, 4),
            "motion_continuity_shape": round(motion_continuity_shape, 4),
            "context_compactness": round(context_compactness, 4),
            "overlong_penalty": round(overlong_penalty, 4),
            "weak_signal_penalty": round(weak_signal_penalty, 4),
            "duplicate_penalty": round(duplicate_penalty, 4),
        },
        "refined_rationale": rationale,
        "quality_blockers": [],
        "status_impact": status_impact,
    }


# ---------------------------------------------------------------------------
# Build-up quality refinement
# ---------------------------------------------------------------------------

def _refine_buildup_quality(
    event: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    breakdown = event.get("score_breakdown") or {}

    motion = float(breakdown.get("motion_concentration_score", 0.0) or 0.0)
    shot_change = float(breakdown.get("shot_change_score", 0.0) or 0.0)
    proximity = float(breakdown.get("proximity_to_downstream_score", 0.0) or 0.0)
    event_structure = float(breakdown.get("event_structure_score", 0.0) or 0.0)
    audio = float(breakdown.get("audio_build_score", 0.0) or 0.0)

    # --- Pre-payoff structural coherence ---
    # A meaningful build-up shows motion + event structure + audio building
    # toward the payoff event.
    pre_payoff_coherence = min(1.0, (motion * 0.35) + (event_structure * 0.35) + (audio * 0.30))

    # --- Motion concentration pattern ---
    # High motion + low shot-change = sustained buildup.  High shot-change
    # without motion = editing noise.
    motion_concentration_pattern = min(1.0, motion * max(0.5, 1.0 - shot_change * 0.5))

    # --- Proximity-to-payoff coherence ---
    # Build-up should be close enough to the payoff event to be meaningful.
    proximity_coherence = proximity  # already 0-1

    # --- Context compactness ---
    duration = float(event.get("window_duration_seconds", 0.0) or 0.0)
    preferred_duration = 5.0
    if duration > 0:
        context_compactness = max(0.0, 1.0 - abs(duration - preferred_duration) / max(1.0, preferred_duration))
    else:
        context_compactness = 0.0

    # --- Overlong-window penalty ---
    overlong_penalty = 0.0
    if duration > 8.0:
        overlong_penalty = min(0.3, (duration - 8.0) / 10.0)

    # --- Weak-signal penalty ---
    weak_signal_penalty = 0.0
    if motion < 0.2 and event_structure < 0.2:
        weak_signal_penalty += 0.25
    if proximity < 0.2:
        weak_signal_penalty += 0.15
    if audio < 0.15:
        weak_signal_penalty += 0.1

    # --- Weighted combination ---
    weights = config.quality_refinement_weights or {
        "pre_payoff_coherence": 0.30,
        "motion_concentration_pattern": 0.20,
        "proximity_coherence": 0.20,
        "context_compactness": 0.15,
        "audio_support": 0.15,
    }
    refined = (
        float(weights.get("pre_payoff_coherence", 0.30)) * pre_payoff_coherence
        + float(weights.get("motion_concentration_pattern", 0.20)) * motion_concentration_pattern
        + float(weights.get("proximity_coherence", 0.20)) * proximity_coherence
        + float(weights.get("context_compactness", 0.15)) * context_compactness
        + float(weights.get("audio_support", 0.15)) * audio
    )

    # Apply penalties.
    penalty_mode = str(config.quality_refinement_penalty_mode or "additive")
    if penalty_mode == "additive":
        refined = max(0.0, refined - overlong_penalty - weak_signal_penalty)
    elif penalty_mode == "multiplicative":
        penalty_factor = max(0.0, 1.0 - overlong_penalty - weak_signal_penalty)
        refined = refined * penalty_factor

    refined = round(max(0.0, min(1.0, refined)), 4)

    # --- Status impact ---
    original_score = float(event.get("final_score", 0.0) or 0.0)
    buildup_min = float(config.buildup_quality_min_score or 0.0)
    status_impact = "unchanged"
    if refined < buildup_min:
        status_impact = "suppressed" if original_score >= buildup_min else "already_below"
    elif refined < original_score * 0.7:
        status_impact = "ranked_lower"

    # --- Rationale ---
    rationale = (
        f"Build-up quality refined to {refined:.3f}. "
        f"Pre-payoff coherence {pre_payoff_coherence:.3f}, "
        f"motion concentration {motion_concentration_pattern:.3f}, "
        f"proximity coherence {proximity_coherence:.3f}."
    )
    if overlong_penalty > 0:
        rationale += f" Overlong penalty −{overlong_penalty:.3f}."
    if weak_signal_penalty > 0:
        rationale += f" Weak-signal penalty −{weak_signal_penalty:.3f}."
    if status_impact != "unchanged":
        rationale += f" Status: {status_impact}."

    return {
        "refined_quality_score": refined,
        "quality_breakdown": {
            "pre_payoff_coherence": round(pre_payoff_coherence, 4),
            "motion_concentration_pattern": round(motion_concentration_pattern, 4),
            "proximity_coherence": round(proximity_coherence, 4),
            "context_compactness": round(context_compactness, 4),
            "overlong_penalty": round(overlong_penalty, 4),
            "weak_signal_penalty": round(weak_signal_penalty, 4),
        },
        "refined_rationale": rationale,
        "quality_blockers": [],
        "status_impact": status_impact,
    }
