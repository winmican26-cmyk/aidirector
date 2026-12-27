"""
Attacking Phase Summary — Batch FI-4

Aggregates per-event attacking phase inference into:
1. Event-level summary stats
2. Candidate-level attacking support aggregation
3. Candidate confidence adjustment based on attacking support
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API — event summary
# ---------------------------------------------------------------------------


def summarize_attacking_phase_inference(result: dict[str, Any]) -> dict[str, Any]:
    """Produce a compact summary from attacking phase inference output.

    Parameters
    ----------
    result : dict
        Output of infer_attacking_phase_batch().

    Returns
    -------
    dict
        Summary with label counts, averages, top events, config snapshot.
    """
    events = result.get("events", [])
    summary = result.get("summary", {})

    # Top attacking events
    sorted_events = sorted(
        events,
        key=lambda e: e.get("attacking_phase_score", 0.0),
        reverse=True,
    )
    top_events = []
    for ev in sorted_events[:10]:
        top_events.append({
            "event_id": ev.get("event_id", ""),
            "event_type": ev.get("event_type", ""),
            "attacking_phase_score": ev.get("attacking_phase_score", 0.0),
            "attacking_phase_label": ev.get("attacking_phase_label", ""),
            "attacking_phase_status_impact": ev.get("attacking_phase_status_impact", ""),
        })

    return {
        "total_events": summary.get("total_events", len(events)),
        "clear_attacking_phase_count": summary.get("clear_attacking_phase_count", 0),
        "developing_attack_count": summary.get("developing_attack_count", 0),
        "transition_attack_count": summary.get("transition_attack_count", 0),
        "low_danger_possession_count": summary.get("low_danger_possession_count", 0),
        "non_attacking_or_unclear_count": summary.get("non_attacking_or_unclear_count", 0),
        "avg_attacking_phase_score": summary.get("avg_attacking_phase_score", 0.0),
        "max_attacking_phase_score": summary.get("max_attacking_phase_score", 0.0),
        "boosted_count": summary.get("boosted", 0),
        "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0),
        "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events,
        "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", []),
    }


# ---------------------------------------------------------------------------
# Public API — candidate-level attacking support
# ---------------------------------------------------------------------------


def summarize_candidate_attacking_support(
    candidates: list[dict[str, Any]],
    attacking_phase_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Aggregate attacking phase evidence per candidate and adjust confidence.

    Parameters
    ----------
    candidates : list[dict]
        Candidate dicts with at least: representative_candidate_key,
        refined_candidate_confidence (or final_score).
    attacking_phase_summary : dict
        Output of summarize_attacking_phase_inference().
    config : PipelineConfig, optional

    Returns
    -------
    dict
        Per-candidate attacking support results with confidence adjustments.
    """
    if config is None:
        config = PipelineConfig()

    if not config.attacking_phase_affects_candidate_confidence:
        return _disabled_candidate_result(candidates)

    attacking_events = attacking_phase_summary.get("events", [])
    if not attacking_events:
        return _no_evidence_candidate_result(candidates)

    # Check if events have candidate_key linking
    has_any_linking = any(
        str(e.get("candidate_key", "")) for e in attacking_events
    )

    results: list[dict[str, Any]] = []

    for candidate in candidates:
        cand_key = str(candidate.get("representative_candidate_key", ""))

        if has_any_linking:
            candidate_events = [
                evt for evt in attacking_events
                if str(evt.get("candidate_key", "")) == cand_key
            ]
        else:
            candidate_events = list(attacking_events)

        result = _compute_candidate_attacking_support(
            candidate=candidate,
            candidate_events=candidate_events,
            config=config,
        )
        results.append(result)

    # Summary
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    clear_support_count = sum(
        1 for r in results if r.get("clear_attacking_phase_count", 0) > 0
    )

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_attacking_support": clear_support_count,
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "attacking_phase_affects_candidate_confidence": config.attacking_phase_affects_candidate_confidence,
            "attacking_phase_max_boost": config.attacking_phase_max_boost,
            "attacking_phase_max_penalty": config.attacking_phase_max_penalty,
            "minimum_attacking_support_for_positive_adjustment": config.minimum_attacking_support_for_positive_adjustment,
            "minimum_attacking_support_for_neutral_adjustment": config.minimum_attacking_support_for_neutral_adjustment,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Candidate-level computation
# ---------------------------------------------------------------------------


def _compute_candidate_attacking_support(
    *,
    candidate: dict[str, Any],
    candidate_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute attacking support for a single candidate."""
    cand_key = str(candidate.get("representative_candidate_key", ""))
    original_confidence = _extract_candidate_confidence(candidate)

    if not candidate_events:
        return {
            "representative_candidate_key": cand_key,
            "original_candidate_confidence": round(original_confidence, 4),
            "avg_attacking_phase_score": 0.0,
            "top_attacking_phase_score": 0.0,
            "clear_attacking_phase_count": 0,
            "developing_attack_count": 0,
            "transition_attack_count": 0,
            "low_danger_possession_count": 0,
            "non_attacking_or_unclear_count": 0,
            "clear_attack_ratio": 0.0,
            "developing_attack_ratio": 0.0,
            "transition_attack_ratio": 0.0,
            "attacking_support_score": 0.0,
            "attacking_confidence_adjustment": 0.0,
            "attacking_aware_candidate_confidence": round(original_confidence, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {cand_key}: no attacking phase events linked. "
                f"Confidence unchanged at {original_confidence:.4f}."
            ),
        }

    # Aggregate scores
    ap_scores = [
        float(e.get("attacking_phase_score", 0.0) or 0.0)
        for e in candidate_events
    ]
    avg_ap = sum(ap_scores) / len(ap_scores) if ap_scores else 0.0
    top_ap = max(ap_scores) if ap_scores else 0.0

    clear_count = sum(
        1 for e in candidate_events
        if e.get("attacking_phase_label") == "clear_attacking_phase"
    )
    developing_count = sum(
        1 for e in candidate_events
        if e.get("attacking_phase_label") == "developing_attack"
    )
    transition_count = sum(
        1 for e in candidate_events
        if e.get("attacking_phase_label") == "transition_attack"
    )
    low_danger_count = sum(
        1 for e in candidate_events
        if e.get("attacking_phase_label") == "low_danger_possession"
    )
    non_count = sum(
        1 for e in candidate_events
        if e.get("attacking_phase_label") == "non_attacking_or_unclear"
    )
    total = len(candidate_events)

    clear_ratio = clear_count / total if total > 0 else 0.0
    developing_ratio = developing_count / total if total > 0 else 0.0
    transition_ratio = transition_count / total if total > 0 else 0.0

    # Attacking support formula
    attacking_support_score = (
        0.35 * avg_ap +
        0.25 * top_ap +
        0.20 * clear_ratio +
        0.10 * developing_ratio +
        0.10 * transition_ratio
    )
    attacking_support_score = _clamp(attacking_support_score)

    # Confidence adjustment
    adjustment = 0.0
    if config.attacking_phase_affects_candidate_confidence:
        if attacking_support_score >= config.minimum_attacking_support_for_positive_adjustment:
            boost = config.attacking_phase_max_boost * attacking_support_score
            adjustment = round(boost, 4)
        elif attacking_support_score < config.minimum_attacking_support_for_neutral_adjustment and non_count > total * 0.5:
            penalty = config.attacking_phase_max_penalty * (1.0 - attacking_support_score)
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
        f"{total} event(s), avg_ap={avg_ap:.3f}, top_ap={top_ap:.3f}, "
        f"clear={clear_count}, developing={developing_count}, "
        f"transition={transition_count}, low_danger={low_danger_count}, "
        f"non={non_count}"
    )
    rationale_parts.append(
        f"attacking_support_score={attacking_support_score:.3f}"
    )
    if adjustment > 0:
        rationale_parts.append(
            f"Boost +{adjustment:.4f} due to strong attacking support"
        )
    elif adjustment < 0:
        rationale_parts.append(
            f"Penalty {adjustment:.4f} due to weak attacking support"
        )
    else:
        rationale_parts.append(
            "No confidence adjustment — attacking support is neutral"
        )
    rationale_parts.append(
        f"Confidence: {original_confidence:.4f} → {new_confidence:.4f}"
    )

    return {
        "representative_candidate_key": cand_key,
        "original_candidate_confidence": round(original_confidence, 4),
        "avg_attacking_phase_score": round(avg_ap, 4),
        "top_attacking_phase_score": round(top_ap, 4),
        "clear_attacking_phase_count": clear_count,
        "developing_attack_count": developing_count,
        "transition_attack_count": transition_count,
        "low_danger_possession_count": low_danger_count,
        "non_attacking_or_unclear_count": non_count,
        "clear_attack_ratio": round(clear_ratio, 4),
        "developing_attack_ratio": round(developing_ratio, 4),
        "transition_attack_ratio": round(transition_ratio, 4),
        "attacking_support_score": round(attacking_support_score, 4),
        "attacking_confidence_adjustment": adjustment,
        "attacking_aware_candidate_confidence": round(new_confidence, 4),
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
    results = []
    for c in candidates:
        key = str(c.get("representative_candidate_key", ""))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "original_candidate_confidence": round(conf, 4),
            "avg_attacking_phase_score": 0.0,
            "top_attacking_phase_score": 0.0,
            "clear_attacking_phase_count": 0,
            "developing_attack_count": 0,
            "transition_attack_count": 0,
            "low_danger_possession_count": 0,
            "non_attacking_or_unclear_count": 0,
            "clear_attack_ratio": 0.0,
            "developing_attack_ratio": 0.0,
            "transition_attack_ratio": 0.0,
            "attacking_support_score": 0.0,
            "attacking_confidence_adjustment": 0.0,
            "attacking_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: candidate attacking support is "
                f"disabled (attacking_phase_affects_candidate_confidence=False). "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_attacking_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "attacking_phase_affects_candidate_confidence": False,
            "attacking_phase_max_boost": 0.0,
            "attacking_phase_max_penalty": 0.0,
            "minimum_attacking_support_for_positive_adjustment": 0.0,
            "minimum_attacking_support_for_neutral_adjustment": 0.0,
        },
        "blockers": [{"reason": "attacking_phase_candidate_confidence_disabled"}],
    }


def _no_evidence_candidate_result(
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    results = []
    for c in candidates:
        key = str(c.get("representative_candidate_key", ""))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "original_candidate_confidence": round(conf, 4),
            "avg_attacking_phase_score": 0.0,
            "top_attacking_phase_score": 0.0,
            "clear_attacking_phase_count": 0,
            "developing_attack_count": 0,
            "transition_attack_count": 0,
            "low_danger_possession_count": 0,
            "non_attacking_or_unclear_count": 0,
            "clear_attack_ratio": 0.0,
            "developing_attack_ratio": 0.0,
            "transition_attack_ratio": 0.0,
            "attacking_support_score": 0.0,
            "attacking_confidence_adjustment": 0.0,
            "attacking_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: no attacking phase event data available. "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_attacking_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "attacking_phase_affects_candidate_confidence": True,
            "attacking_phase_max_boost": 0.0,
            "attacking_phase_max_penalty": 0.0,
            "minimum_attacking_support_for_positive_adjustment": 0.0,
            "minimum_attacking_support_for_neutral_adjustment": 0.0,
        },
        "blockers": [{"reason": "no_attacking_phase_events_to_aggregate"}],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_candidate_confidence(candidate: dict[str, Any]) -> float:
    val = candidate.get("attacking_aware_candidate_confidence")
    if val is not None:
        return float(val)
    val = candidate.get("key_moment_aware_candidate_confidence")
    if val is not None:
        return float(val)
    val = candidate.get("ball_aware_refined_candidate_confidence")
    if val is not None:
        return float(val)
    val = candidate.get("refined_candidate_confidence")
    if val is not None:
        return float(val)
    val = candidate.get("final_score")
    if val is not None:
        return float(val)
    return 0.0


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))
