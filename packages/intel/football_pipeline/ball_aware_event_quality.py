"""
Ball-Aware Event Quality — Batch FI-2

Applies ball evidence as a strict enforcement layer on top of existing
event scores.  If the ball is not convincingly present, the system
loses confidence in that event.

This is the mechanism that turns "this looks like a dribble" into
"this looks like a dribble — BUT the ball is missing → downgrade".
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

# ---------------------------------------------------------------------------
# Ball presence label → numeric mapping
# ---------------------------------------------------------------------------

BALL_PRESENCE_SCORE: dict[str, float] = {
    "strong_ball_presence": 1.00,
    "moderate_ball_presence": 0.65,
    "weak_ball_presence": 0.30,
    "ball_missing_or_unclear": 0.00,
}

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def apply_ball_aware_event_quality(
    *,
    event: dict[str, Any],
    ball_context: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Adjust a single event's score based on ball evidence.

    Parameters
    ----------
    event : dict
        Event dict containing at least ``final_score`` and ``event_type``.
        May also contain a ``ball_context`` key from FI-1, or the caller
        can pass it explicitly via *ball_context*.
    ball_context : dict
        The FI-1 ball context for this event.  Must contain a
        ``ball_context`` sub-dict with keys such as
        ``ball_context_label``, ``ball_track_confidence``,
        ``coverage_ratio``, ``ball_motion_intensity``,
        ``ball_motion_direction_consistency``.
    config : PipelineConfig, optional

    Returns
    -------
    dict
        * ``original_final_score``
        * ``ball_support_score``
        * ``ball_adjustment``
        * ``ball_adjusted_final_score``
        * ``ball_context_label``
        * ``status_impact`` — one of ``boosted``, ``unchanged``,
          ``ranked_lower``, ``suppressed``, ``already_below``
        * ``ball_adjustment_reason``
    """
    if config is None:
        config = PipelineConfig()

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.ball_aware_event_quality_enabled:
        original = float(event.get("final_score", 0.0) or 0.0)
        return _disabled_result(original)

    # ── Extract inputs ─────────────────────────────────────────────────
    original_score = float(event.get("final_score", 0.0) or 0.0)
    event_type = str(event.get("event_type") or "").lower()

    # ball_context may be nested or flat
    bc = ball_context.get("ball_context", ball_context)

    presence_label = str(bc.get("ball_context_label", "ball_missing_or_unclear"))
    track_confidence = float(bc.get("ball_track_confidence", 0.0) or 0.0)
    coverage_ratio = float(bc.get("coverage_ratio", 0.0) or 0.0)
    motion_intensity = float(bc.get("ball_motion_intensity", 0.0) or 0.0)
    direction_consistency = float(bc.get("ball_motion_direction_consistency", 0.0) or 0.0)

    # ── Ball support score ─────────────────────────────────────────────
    presence_label_score = BALL_PRESENCE_SCORE.get(presence_label, 0.0)

    ball_support_score = _compute_ball_support_score(
        presence_label_score=presence_label_score,
        track_confidence=track_confidence,
        coverage_ratio=coverage_ratio,
        motion_intensity=motion_intensity,
        direction_consistency=direction_consistency,
    )

    # ── Adjustment ─────────────────────────────────────────────────────
    ball_adjustment, reason = _compute_ball_adjustment(
        event_type=event_type,
        presence_label=presence_label,
        ball_support_score=ball_support_score,
        config=config,
    )

    # ── Final score ────────────────────────────────────────────────────
    adjusted = _clamp(original_score + ball_adjustment)

    # ── Status impact ──────────────────────────────────────────────────
    status_impact = _determine_status_impact(original_score, adjusted)

    return {
        "original_final_score": round(original_score, 4),
        "ball_support_score": round(ball_support_score, 4),
        "ball_adjustment": round(ball_adjustment, 4),
        "ball_adjusted_final_score": round(adjusted, 4),
        "ball_context_label": presence_label,
        "status_impact": status_impact,
        "ball_adjustment_reason": reason,
    }


def apply_ball_aware_event_quality_batch(
    *,
    events: list[dict[str, Any]],
    ball_contexts: list[dict[str, Any]] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Batch version — returns a summary report for all events."""
    if config is None:
        config = PipelineConfig()

    if ball_contexts is None:
        # Try to pull ball_context from each event
        ball_contexts = [e.get("ball_context", {}) for e in events]

    results: list[dict[str, Any]] = []
    for event, bc in zip(events, ball_contexts):
        result = apply_ball_aware_event_quality(
            event=event, ball_context=bc, config=config,
        )
        results.append({**event, **result})

    # Summary stats
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    already_below = sum(1 for r in results if r["status_impact"] == "already_below")

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
            "already_below": already_below,
            "ball_adjusted_event_count": boosted + ranked_lower + suppressed + already_below,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _compute_ball_support_score(
    *,
    presence_label_score: float,
    track_confidence: float,
    coverage_ratio: float,
    motion_intensity: float,
    direction_consistency: float,
) -> float:
    """
    ball_support_score =
        0.35 * presence_label_score +
        0.25 * ball_track_confidence +
        0.20 * coverage_ratio +
        0.10 * motion_intensity +
        0.10 * direction_consistency
    """
    score = (
        0.35 * presence_label_score +
        0.25 * track_confidence +
        0.20 * coverage_ratio +
        0.10 * motion_intensity +
        0.10 * direction_consistency
    )
    return _clamp(score)


def _compute_ball_adjustment(
    *,
    event_type: str,
    presence_label: str,
    ball_support_score: float,
    config: PipelineConfig,
) -> tuple[float, str]:
    """
    Adjustment rules:
        Strong presence  → boost up to +0.15
        Moderate         → neutral to slight boost
        Weak             → slight penalty
        Missing          → penalty up to -0.25

    HARD RULE:
        If event_type in {dribble, build_up} AND ball_missing_or_unclear
        → apply extra penalty
    """
    max_boost = config.ball_strong_presence_boost_max  # 0.15
    max_penalty = config.ball_missing_penalty_max      # 0.25

    if presence_label == "strong_ball_presence":
        # Scale boost by ball_support_score above the neutral threshold
        boost = max_boost * ball_support_score
        return round(boost, 4), (
            f"Strong ball presence (support={ball_support_score:.3f}); "
            f"boost +{boost:.3f}"
        )

    elif presence_label == "moderate_ball_presence":
        # Neutral to slight boost
        slight_boost = 0.05 * ball_support_score
        return round(slight_boost, 4), (
            f"Moderate ball presence (support={ball_support_score:.3f}); "
            f"slight boost +{slight_boost:.3f}"
        )

    elif presence_label == "weak_ball_presence":
        # Slight penalty, scales with how weak the signal is
        weakness = 1.0 - ball_support_score
        penalty = 0.10 * weakness
        return round(-penalty, 4), (
            f"Weak ball presence (support={ball_support_score:.3f}); "
            f"penalty −{penalty:.3f}"
        )

    else:
        # ball_missing_or_unclear — THIS IS KEY
        penalty = max_penalty * (1.0 - ball_support_score * 0.5)
        extra = ""

        # HARD RULE: extra penalty for dribble / build_up with missing ball
        extra_penalty = 0.0
        if event_type in ("dribble_candidate", "dribble_sequence_candidate",
                          "build_up_candidate"):
            extra_penalty = 0.10
            penalty += extra_penalty
            extra = (
                f" EXTRA HARD-RULE PENALTY −{extra_penalty:.3f} "
                f"(dribble/build_up with missing ball)"
            )

        return round(-penalty, 4), (
            f"Ball missing or unclear (support={ball_support_score:.3f}); "
            f"penalty −{penalty:.3f}{extra}"
        )


def _determine_status_impact(original: float, adjusted: float) -> str:
    """
    boosted       → adjusted > original
    unchanged     → adjusted == original (within tolerance)
    ranked_lower  → adjusted < original but still above minimums
    suppressed    → adjusted dropped below a meaningful threshold
    already_below → original was already low, stayed low
    """
    tolerance = 0.005

    if adjusted > original + tolerance:
        return "boosted"
    if abs(adjusted - original) <= tolerance:
        return "unchanged"

    # adjusted < original
    if original < 0.25 and adjusted < 0.25:
        return "already_below"
    if adjusted < 0.25:
        return "suppressed"
    return "ranked_lower"


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _disabled_result(original: float) -> dict[str, Any]:
    return {
        "original_final_score": round(original, 4),
        "ball_support_score": None,
        "ball_adjustment": 0.0,
        "ball_adjusted_final_score": round(original, 4),
        "ball_context_label": "ball_aware_event_quality_disabled",
        "status_impact": "unchanged",
        "ball_adjustment_reason": "Ball-aware event quality is disabled.",
    }
