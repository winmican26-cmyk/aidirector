"""
Key Moment Summary — Batch FI-3

Aggregates per-event key moment detection results into:
1. Event-level summary stats
2. Candidate-level key moment support (aggregation across events)
3. Candidate confidence adjustment based on key moment support
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API — event summary
# ---------------------------------------------------------------------------


def summarize_key_moment_detection(result: dict[str, Any]) -> dict[str, Any]:
    """Produce a compact summary from key moment detection output.

    Parameters
    ----------
    result : dict
        Output of detect_key_moment_batch().

    Returns
    -------
    dict
        Summary with counts, averages, top events, and config snapshot.
    """
    events = result.get("events", [])
    summary = result.get("summary", {})

    # Find top events by key_moment_score
    sorted_events = sorted(events, key=lambda e: e.get("key_moment_score", 0.0), reverse=True)
    top_events = []
    for ev in sorted_events[:10]:
        top_events.append({
            "event_id": ev.get("event_id", ""),
            "event_type": ev.get("event_type", ""),
            "key_moment_score": ev.get("key_moment_score", 0.0),
            "key_moment_label": ev.get("key_moment_label", "not_key_moment"),
            "status_impact": ev.get("status_impact", "unchanged"),
        })

    return {
        "total_events": summary.get("total_events", len(events)),
        "strong_key_moment_count": summary.get("strong_key_moment_count", 0),
        "moderate_key_moment_count": summary.get("moderate_key_moment_count", 0),
        "weak_key_moment_count": summary.get("weak_key_moment_count", 0),
        "not_key_moment_count": summary.get("not_key_moment_count", 0),
        "avg_key_moment_score": summary.get("avg_key_moment_score", 0.0),
        "max_key_moment_score": summary.get("max_key_moment_score", 0.0),
        "min_key_moment_score": summary.get("min_key_moment_score", 0.0),
        "boosted_count": summary.get("boosted", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0),
        "suppressed_count": summary.get("suppressed", 0),
        "unchanged_count": summary.get("unchanged", 0),
        "top_events": top_events,
        "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", []),
    }


# ---------------------------------------------------------------------------
# Public API — candidate-level key moment support
# ---------------------------------------------------------------------------


def summarize_candidate_key_moment_support(
    candidates: list[dict[str, Any]],
    key_moment_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Aggregate key moment evidence per candidate and adjust confidence.

    Parameters
    ----------
    candidates : list[dict]
        Candidate dicts, each with at minimum:
        - representative_candidate_key
        - refined_candidate_confidence (or final_score)
        - included_event_types (optional)
    key_moment_summary : dict
        Output of summarize_key_moment_detection(), containing at least
        the "events" list from detect_key_moment_batch().
    config : PipelineConfig, optional

    Returns
    -------
    dict
        Per-candidate key moment support results with confidence
        adjustments.
    """
    if config is None:
        config = PipelineConfig()

    if not config.candidate_key_moment_support_enabled:
        return _disabled_candidate_result(candidates)

    key_moment_events = key_moment_summary.get("events", [])
    if not key_moment_events:
        # No key moment data — pass through candidates unchanged
        return _no_evidence_candidate_result(candidates)

    # Build a simple mapping: we link events to candidates by candidate_key.
    # If events have explicit candidate_key, use only those; otherwise
    # attach all events to all candidates (conservative fallback).

    # Check if ANY event has a candidate_key
    has_any_linking = any(
        str(e.get("candidate_key", "")) for e in key_moment_events
    )

    results: list[dict[str, Any]] = []

    for candidate in candidates:
        cand_key = str(candidate.get("representative_candidate_key", ""))

        if has_any_linking:
            # Only use events explicitly linked to this candidate
            candidate_events = [
                evt for evt in key_moment_events
                if str(evt.get("candidate_key", "")) == cand_key
            ]
        else:
            # No linking info — attach all events to all candidates
            candidate_events = list(key_moment_events)

        result = _compute_candidate_key_moment_support(
            candidate=candidate,
            candidate_events=candidate_events,
            config=config,
        )
        results.append(result)

    # Summary stats
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    strong_support = sum(
        1 for r in results if r["strong_key_moment_event_count"] > 0
    )

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_strong_key_moment_support": strong_support,
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "candidate_key_moment_support_enabled": config.candidate_key_moment_support_enabled,
            "candidate_key_moment_support_boost_max": config.candidate_key_moment_support_boost_max,
            "candidate_key_moment_support_penalty_max": config.candidate_key_moment_support_penalty_max,
            "key_moment_affects_candidate_confidence": config.key_moment_affects_candidate_confidence,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Candidate-level computation
# ---------------------------------------------------------------------------


def _compute_candidate_key_moment_support(
    *,
    candidate: dict[str, Any],
    candidate_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute key moment support for a single candidate."""
    cand_key = str(candidate.get("representative_candidate_key", ""))
    original_confidence = _extract_candidate_confidence(candidate)

    if not candidate_events:
        return {
            "representative_candidate_key": cand_key,
            "original_refined_candidate_confidence": round(original_confidence, 4),
            "avg_key_moment_score": 0.0,
            "top_key_moment_score": 0.0,
            "strong_key_moment_event_count": 0,
            "moderate_key_moment_event_count": 0,
            "weak_key_moment_event_count": 0,
            "not_key_moment_event_count": 0,
            "key_moment_support_score": 0.0,
            "key_moment_confidence_adjustment": 0.0,
            "key_moment_aware_candidate_confidence": round(original_confidence, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {cand_key}: no key moment events linked. "
                f"Confidence unchanged at {original_confidence:.4f}."
            ),
        }

    # Aggregate key moment scores
    km_scores = [
        float(e.get("key_moment_score", 0.0) or 0.0)
        for e in candidate_events
    ]
    avg_km = sum(km_scores) / len(km_scores) if km_scores else 0.0
    top_km = max(km_scores) if km_scores else 0.0

    strong_count = sum(
        1 for e in candidate_events
        if e.get("key_moment_label") == "strong_key_moment"
    )
    moderate_count = sum(
        1 for e in candidate_events
        if e.get("key_moment_label") == "moderate_key_moment"
    )
    weak_count = sum(
        1 for e in candidate_events
        if e.get("key_moment_label") == "weak_key_moment"
    )
    not_count = sum(
        1 for e in candidate_events
        if e.get("key_moment_label") == "not_key_moment"
    )
    total = len(candidate_events)

    # Key moment support score
    strong_ratio = strong_count / total if total > 0 else 0.0
    moderate_ratio = moderate_count / total if total > 0 else 0.0

    key_moment_support_score = (
        0.40 * avg_km +
        0.30 * top_km +
        0.20 * strong_ratio +
        0.10 * moderate_ratio
    )
    key_moment_support_score = _clamp(key_moment_support_score)

    # Confidence adjustment
    adjustment = 0.0
    if config.key_moment_affects_candidate_confidence:
        if key_moment_support_score >= 0.70:
            # Strong support → boost
            boost = config.candidate_key_moment_support_boost_max * key_moment_support_score
            adjustment = round(boost, 4)
        elif key_moment_support_score < 0.25 and not_count > total * 0.5:
            # Mostly not_key_moment → penalty
            penalty = config.candidate_key_moment_support_penalty_max * (1.0 - key_moment_support_score)
            adjustment = round(-penalty, 4)

    new_confidence = _clamp(original_confidence + adjustment)

    # Status impact
    if adjustment > 0.001:
        status_impact = "boosted"
        downstream_effect = "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream_effect = "re_ranked_lower"
    else:
        status_impact = "unchanged"
        downstream_effect = "none"

    # Rationale
    rationale_parts: list[str] = []
    rationale_parts.append(
        f"Candidate {cand_key}: "
        f"{total} event(s), avg_km={avg_km:.3f}, top_km={top_km:.3f}, "
        f"strong={strong_count}, moderate={moderate_count}, "
        f"weak={weak_count}, not={not_count}"
    )
    rationale_parts.append(
        f"key_moment_support_score={key_moment_support_score:.3f}"
    )
    if adjustment > 0:
        rationale_parts.append(
            f"Boost +{adjustment:.4f} due to strong key moment support"
        )
    elif adjustment < 0:
        rationale_parts.append(
            f"Penalty {adjustment:.4f} due to weak key moment support"
        )
    else:
        rationale_parts.append(
            "No confidence adjustment — key moment support is neutral"
        )
    rationale_parts.append(
        f"Confidence: {original_confidence:.4f} → {new_confidence:.4f}"
    )

    return {
        "representative_candidate_key": cand_key,
        "original_refined_candidate_confidence": round(original_confidence, 4),
        "avg_key_moment_score": round(avg_km, 4),
        "top_key_moment_score": round(top_km, 4),
        "strong_key_moment_event_count": strong_count,
        "moderate_key_moment_event_count": moderate_count,
        "weak_key_moment_event_count": weak_count,
        "not_key_moment_event_count": not_count,
        "key_moment_support_score": round(key_moment_support_score, 4),
        "key_moment_confidence_adjustment": adjustment,
        "key_moment_aware_candidate_confidence": round(new_confidence, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream_effect,
        "confidence_rationale": "; ".join(rationale_parts),
    }


# ---------------------------------------------------------------------------
# Disabled / no-evidence helpers
# ---------------------------------------------------------------------------


def _disabled_candidate_result(
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return disabled-mode candidate result."""
    results = []
    for c in candidates:
        key = str(c.get("representative_candidate_key", ""))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "original_refined_candidate_confidence": round(conf, 4),
            "avg_key_moment_score": 0.0,
            "top_key_moment_score": 0.0,
            "strong_key_moment_event_count": 0,
            "moderate_key_moment_event_count": 0,
            "weak_key_moment_event_count": 0,
            "not_key_moment_event_count": 0,
            "key_moment_support_score": 0.0,
            "key_moment_confidence_adjustment": 0.0,
            "key_moment_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: candidate key moment support is "
                f"disabled (candidate_key_moment_support_enabled=False). "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_strong_key_moment_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "candidate_key_moment_support_enabled": False,
            "candidate_key_moment_support_boost_max": 0.0,
            "candidate_key_moment_support_penalty_max": 0.0,
            "key_moment_affects_candidate_confidence": False,
        },
        "blockers": [{"reason": "candidate_key_moment_support_disabled"}],
    }


def _no_evidence_candidate_result(
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return no-evidence candidate result (no key moment data)."""
    results = []
    for c in candidates:
        key = str(c.get("representative_candidate_key", ""))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "original_refined_candidate_confidence": round(conf, 4),
            "avg_key_moment_score": 0.0,
            "top_key_moment_score": 0.0,
            "strong_key_moment_event_count": 0,
            "moderate_key_moment_event_count": 0,
            "weak_key_moment_event_count": 0,
            "not_key_moment_event_count": 0,
            "key_moment_support_score": 0.0,
            "key_moment_confidence_adjustment": 0.0,
            "key_moment_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: no key moment event data available. "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_strong_key_moment_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "candidate_key_moment_support_enabled": True,
            "candidate_key_moment_support_boost_max": 0.0,
            "candidate_key_moment_support_penalty_max": 0.0,
            "key_moment_affects_candidate_confidence": True,
        },
        "blockers": [{"reason": "no_key_moment_events_to_aggregate"}],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_candidate_confidence(candidate: dict[str, Any]) -> float:
    """Extract candidate confidence from available fields."""
    # Try refined_candidate_confidence first
    val = candidate.get("refined_candidate_confidence")
    if val is not None:
        return float(val)

    # Try key_moment_aware_candidate_confidence (if already adjusted)
    val = candidate.get("key_moment_aware_candidate_confidence")
    if val is not None:
        return float(val)

    # Try ball_aware_candidate_confidence
    val = candidate.get("ball_aware_refined_candidate_confidence")
    if val is not None:
        return float(val)

    # Try final_score
    val = candidate.get("final_score")
    if val is not None:
        return float(val)

    # Try original_upstream_scores
    upstream = candidate.get("original_upstream_scores", {})
    if isinstance(upstream, dict):
        val = upstream.get("final_score", 0.0)
        if val is not None:
            return float(val)

    return 0.0


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))
