"""
Ball-Aware Candidate Confidence — Batch FI-2

Zooms out from individual events to ask:
"Are these candidate events actually supported by ball evidence?"

A candidate built from multiple events with strong ball evidence gets
a confidence boost.  A candidate where most events lack ball evidence
gets a hard penalty.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def apply_ball_aware_candidate_confidence(
    *,
    candidate: dict[str, Any],
    event_ball_results: list[dict[str, Any]],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Adjust a candidate's confidence based on aggregate ball evidence.

    Parameters
    ----------
    candidate : dict
        Candidate dict containing at least ``refined_candidate_confidence``
        (or ``original_upstream_scores.final_score`` as fallback).
    event_ball_results : list[dict]
        List of per-event ball-aware quality results (output of
        ``apply_ball_aware_event_quality``).  Each must contain
        ``ball_support_score`` and ``ball_context_label``.
    config : PipelineConfig, optional

    Returns
    -------
    dict
        * ``original_refined_candidate_confidence``
        * ``ball_support_score`` — average of event ball_support_scores
        * ``strong_ball_event_count``
        * ``missing_ball_event_count``
        * ``ball_confidence_adjustment``
        * ``ball_aware_refined_candidate_confidence``
        * ``status_impact`` — ``boosted``, ``unchanged``, ``ranked_lower``,
          ``suppressed``, ``already_below``
        * ``downstream_effect`` — ``none``, ``excluded_from_shortlist``,
          ``re_ranked_with_lower_priority``,
          ``re_ranked_with_higher_priority``
        * ``confidence_rationale``
    """
    if config is None:
        config = PipelineConfig()

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.ball_aware_candidate_confidence_enabled:
        original = _extract_candidate_confidence(candidate)
        return _disabled_result(original)

    if not event_ball_results:
        original = _extract_candidate_confidence(candidate)
        return _no_evidence_result(original)

    # ── Extract inputs ─────────────────────────────────────────────────
    original_confidence = _extract_candidate_confidence(candidate)

    # ── Aggregate ball evidence across events ──────────────────────────
    ball_support_scores = [
        float(r.get("ball_support_score", 0.0) or 0.0)
        for r in event_ball_results
    ]
    avg_ball_support = (
        sum(ball_support_scores) / len(ball_support_scores)
        if ball_support_scores
        else 0.0
    )

    strong_count = sum(
        1 for r in event_ball_results
        if r.get("ball_context_label") == "strong_ball_presence"
    )
    moderate_count = sum(
        1 for r in event_ball_results
        if r.get("ball_context_label") == "moderate_ball_presence"
    )
    weak_count = sum(
        1 for r in event_ball_results
        if r.get("ball_context_label") == "weak_ball_presence"
    )
    missing_count = sum(
        1 for r in event_ball_results
        if r.get("ball_context_label") in ("ball_missing_or_unclear",
                                            "ball_aware_event_quality_disabled")
    )

    total_events = len(event_ball_results)
    strong_ratio = strong_count / max(total_events, 1)
    missing_ratio = missing_count / max(total_events, 1)

    # ── Adjustment ─────────────────────────────────────────────────────
    adjustment, rationale = _compute_confidence_adjustment(
        avg_ball_support=avg_ball_support,
        strong_ratio=strong_ratio,
        missing_ratio=missing_ratio,
        strong_count=strong_count,
        missing_count=missing_count,
        total_events=total_events,
        config=config,
    )

    # ── Final confidence ───────────────────────────────────────────────
    adjusted = _clamp(original_confidence + adjustment)

    # ── Status impact ──────────────────────────────────────────────────
    status_impact, downstream_effect = _determine_candidate_status_impact(
        original_confidence, adjusted, config=config,
    )

    return {
        "original_refined_candidate_confidence": round(original_confidence, 4),
        "ball_support_score": round(avg_ball_support, 4),
        "strong_ball_event_count": strong_count,
        "moderate_ball_event_count": moderate_count,
        "weak_ball_event_count": weak_count,
        "missing_ball_event_count": missing_count,
        "ball_confidence_adjustment": round(adjustment, 4),
        "ball_aware_refined_candidate_confidence": round(adjusted, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream_effect,
        "confidence_rationale": rationale,
    }


def apply_ball_aware_candidate_confidence_batch(
    *,
    candidates: list[dict[str, Any]],
    candidate_event_ball_results: dict[str, list[dict[str, Any]]],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Batch version.

    Parameters
    ----------
    candidates : list[dict]
        Each candidate must have a ``representative_candidate_key``.
    candidate_event_ball_results : dict
        Maps candidate key → list of event ball-aware quality results.
    config : PipelineConfig, optional
    """
    if config is None:
        config = PipelineConfig()

    results: list[dict[str, Any]] = []
    for candidate in candidates:
        key = str(candidate.get("representative_candidate_key") or "")
        event_results = candidate_event_ball_results.get(key, [])
        result = apply_ball_aware_candidate_confidence(
            candidate=candidate,
            event_ball_results=event_results,
            config=config,
        )
        results.append({
            "representative_candidate_key": key,
            **result,
        })

    # Sort by ball-aware confidence descending
    results.sort(
        key=lambda r: (
            -float(r.get("ball_aware_refined_candidate_confidence", 0.0) or 0.0),
            str(r.get("representative_candidate_key") or ""),
        )
    )

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    already_below = sum(1 for r in results if r["status_impact"] == "already_below")

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
            "already_below": already_below,
            "ball_adjusted_candidate_count": boosted + ranked_lower + suppressed + already_below,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_candidate_confidence(candidate: dict[str, Any]) -> float:
    """Pull the best available confidence from a candidate dict."""
    # Prefer already-refined confidence
    refined = candidate.get("refined_candidate_confidence")
    if refined is not None:
        return float(refined)

    # Fall back to original upstream scores
    upstream = candidate.get("original_upstream_scores", {})
    final = upstream.get("final_score")
    if final is not None:
        return float(final)

    # Last resort
    return float(candidate.get("final_score", 0.0) or 0.0)


def _compute_confidence_adjustment(
    *,
    avg_ball_support: float,
    strong_ratio: float,
    missing_ratio: float,
    strong_count: int,
    missing_count: int,
    total_events: int,
    config: PipelineConfig,
) -> tuple[float, str]:
    """
    Adjustment rules:
        Strong support (avg_ball_support >= 0.55) → boost up to +0.10
        Mixed (0.40 <= avg_ball_support < 0.55)   → neutral
        Weak / Missing heavy (avg_ball_support < 0.40) → penalty up to -0.20

    HARD RULE:
        If missing_ball_events > 50% → force negative adjustment
    """
    max_boost = config.ball_confidence_adjustment_max_boost       # 0.10
    max_penalty = config.ball_confidence_adjustment_max_penalty   # 0.20
    min_support_positive = config.minimum_ball_support_for_positive_adjustment   # 0.55
    min_support_neutral = config.minimum_ball_support_for_confidence_neutral     # 0.40

    # ── HARD RULE: >50% missing → force penalty ────────────────────────
    if missing_ratio > 0.50:
        penalty = max_penalty * missing_ratio
        penalty = min(penalty, max_penalty)
        rationale = (
            f"HARD RULE: {missing_count}/{total_events} events ({missing_ratio:.0%}) "
            f"have missing ball evidence. "
            f"Forced penalty −{penalty:.3f}."
        )
        return round(-penalty, 4), rationale

    # ── Normal rules ───────────────────────────────────────────────────
    if avg_ball_support >= min_support_positive:
        # Strong support — boost scaled by how strong
        excess = avg_ball_support - min_support_positive
        scale = excess / (1.0 - min_support_positive)
        boost = max_boost * scale
        rationale = (
            f"Strong ball support (avg={avg_ball_support:.3f}, "
            f"strong_ratio={strong_ratio:.0%}). "
            f"Boost +{boost:.3f}."
        )
        return round(boost, 4), rationale

    elif avg_ball_support >= min_support_neutral:
        # Mixed — neutral to very slight boost
        slight = 0.02 * (avg_ball_support - min_support_neutral) / (min_support_positive - min_support_neutral)
        rationale = (
            f"Mixed ball support (avg={avg_ball_support:.3f}). "
            f"Neutral/slight boost +{slight:.3f}."
        )
        return round(slight, 4), rationale

    else:
        # Weak / missing heavy — penalty
        deficit = min_support_neutral - avg_ball_support
        penalty = max_penalty * deficit / min_support_neutral
        penalty = min(penalty, max_penalty)
        rationale = (
            f"Weak ball support (avg={avg_ball_support:.3f}, "
            f"missing_ratio={missing_ratio:.0%}). "
            f"Penalty −{penalty:.3f}."
        )
        return round(-penalty, 4), rationale


def _determine_candidate_status_impact(
    original: float,
    adjusted: float,
    *,
    config: PipelineConfig,
) -> tuple[str, str]:
    """Determine status impact and downstream effect."""
    min_confidence = float(config.minimum_refined_candidate_confidence or 0.0)
    tolerance = 0.005

    if adjusted > original + tolerance:
        status = "boosted"
        downstream = "re_ranked_with_higher_priority"
    elif abs(adjusted - original) <= tolerance:
        status = "unchanged"
        downstream = "none"
    else:
        # adjusted < original
        if adjusted < min_confidence:
            status = "suppressed"
            downstream = "excluded_from_shortlist"
        elif original < min_confidence and adjusted < min_confidence:
            status = "already_below"
            downstream = "remains_excluded"
        else:
            status = "ranked_lower"
            downstream = "re_ranked_with_lower_priority"

    # If config says confidence affects export
    if config.candidate_confidence_affects_final_export:
        if downstream in ("excluded_from_shortlist", "remains_excluded"):
            downstream = f"export_affected_{downstream}"

    return status, downstream


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _disabled_result(original: float) -> dict[str, Any]:
    return {
        "original_refined_candidate_confidence": round(original, 4),
        "ball_support_score": None,
        "strong_ball_event_count": 0,
        "moderate_ball_event_count": 0,
        "weak_ball_event_count": 0,
        "missing_ball_event_count": 0,
        "ball_confidence_adjustment": 0.0,
        "ball_aware_refined_candidate_confidence": round(original, 4),
        "status_impact": "unchanged",
        "downstream_effect": "none",
        "confidence_rationale": "Ball-aware candidate confidence is disabled.",
    }


def _no_evidence_result(original: float) -> dict[str, Any]:
    return {
        "original_refined_candidate_confidence": round(original, 4),
        "ball_support_score": None,
        "strong_ball_event_count": 0,
        "moderate_ball_event_count": 0,
        "weak_ball_event_count": 0,
        "missing_ball_event_count": 0,
        "ball_confidence_adjustment": 0.0,
        "ball_aware_refined_candidate_confidence": round(original, 4),
        "status_impact": "unchanged",
        "downstream_effect": "none",
        "confidence_rationale": "No event ball evidence available for adjustment.",
    }
