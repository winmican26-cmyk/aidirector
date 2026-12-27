"""
Decisive Action Summary — Batch FI-5

Aggregates per-event decisive action inference into:
1. Event-level summary stats
2. Candidate-level decisive support aggregation
3. Candidate confidence adjustment based on decisive support
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API — event summary
# ---------------------------------------------------------------------------


def summarize_decisive_action_inference(result: dict[str, Any]) -> dict[str, Any]:
    """Produce a compact summary from decisive action inference output.

    Parameters
    ----------
    result : dict
        Output of infer_decisive_action_batch().

    Returns
    -------
    dict
        Summary with label counts, averages, top events, config snapshot.
    """
    events = result.get("events", [])
    summary = result.get("summary", {})

    sorted_events = sorted(
        events,
        key=lambda e: e.get("decisive_action_score", 0.0),
        reverse=True,
    )
    top_events = []
    for ev in sorted_events[:10]:
        top_events.append({
            "event_id": ev.get("event_id", ""),
            "event_type": ev.get("event_type", ""),
            "decisive_action_score": ev.get("decisive_action_score", 0.0),
            "decisive_action_label": ev.get("decisive_action_label", ""),
            "status_impact": ev.get("status_impact", ""),
        })

    return {
        "total_events": summary.get("total_events", len(events)),
        "clear_decisive_action_count": summary.get("clear_decisive_action_count", 0),
        "likely_decisive_action_count": summary.get("likely_decisive_action_count", 0),
        "possible_decisive_action_count": summary.get("possible_decisive_action_count", 0),
        "attack_without_clear_resolution_count": summary.get("attack_without_clear_resolution_count", 0),
        "non_decisive_or_unclear_count": summary.get("non_decisive_or_unclear_count", 0),
        "avg_decisive_action_score": summary.get("avg_decisive_action_score", 0.0),
        "max_decisive_action_score": summary.get("max_decisive_action_score", 0.0),
        "boosted_count": summary.get("boosted", 0),
        "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0),
        "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events,
        "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", []),
    }


# ---------------------------------------------------------------------------
# Public API — candidate-level decisive support
# ---------------------------------------------------------------------------


def summarize_candidate_decisive_support(
    candidates: list[dict[str, Any]],
    decisive_action_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Aggregate decisive action evidence per candidate and adjust confidence.

    Parameters
    ----------
    candidates : list[dict]
        Candidate dicts with at minimum: representative_candidate_key,
        refined_candidate_confidence (or final_score).
    decisive_action_summary : dict
        Output of summarize_decisive_action_inference().
    config : PipelineConfig, optional

    Returns
    -------
    dict
        Per-candidate decisive support results with confidence adjustments.
    """
    if config is None:
        config = PipelineConfig()

    if not config.candidate_decisive_support_enabled:
        return _disabled_candidate_result(candidates)

    decisive_events = decisive_action_summary.get("events", [])
    if not decisive_events:
        return _no_evidence_candidate_result(candidates)

    has_any_linking = any(
        str(e.get("candidate_key", "")) for e in decisive_events
    )

    results: list[dict[str, Any]] = []

    for candidate in candidates:
        cand_key = str(candidate.get("representative_candidate_key", ""))
        cand_label = str(candidate.get("representative_candidate_label", cand_key))

        if has_any_linking:
            candidate_events = [
                evt for evt in decisive_events
                if str(evt.get("candidate_key", "")) == cand_key
            ]
        else:
            candidate_events = list(decisive_events)

        result = _compute_candidate_decisive_support(
            candidate=candidate,
            candidate_events=candidate_events,
            config=config,
        )
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    clear_support_count = sum(
        1 for r in results if r.get("clear_decisive_action_count", 0) > 0
    )

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_decisive_support": clear_support_count,
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "candidate_decisive_support_enabled": config.candidate_decisive_support_enabled,
            "decisive_confidence_adjustment_max_boost": config.decisive_confidence_adjustment_max_boost,
            "decisive_confidence_adjustment_max_penalty": config.decisive_confidence_adjustment_max_penalty,
            "minimum_decisive_support_for_positive_adjustment": config.minimum_decisive_support_for_positive_adjustment,
            "minimum_decisive_support_for_confidence_neutral": config.minimum_decisive_support_for_confidence_neutral,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Candidate-level computation
# ---------------------------------------------------------------------------


def _compute_candidate_decisive_support(
    *,
    candidate: dict[str, Any],
    candidate_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute decisive support for a single candidate."""
    cand_key = str(candidate.get("representative_candidate_key", ""))
    cand_label = str(candidate.get("representative_candidate_label", cand_key))
    original_confidence = _extract_candidate_confidence(candidate)

    if not candidate_events:
        return {
            "representative_candidate_key": cand_key,
            "representative_candidate_label": cand_label,
            "original_refined_candidate_confidence": round(original_confidence, 4),
            "avg_decisive_action_score": 0.0,
            "top_decisive_action_score": 0.0,
            "candidate_decisive_support_score": 0.0,
            "clear_decisive_action_count": 0,
            "likely_decisive_action_count": 0,
            "possible_decisive_action_count": 0,
            "attack_without_clear_resolution_count": 0,
            "non_decisive_or_unclear_count": 0,
            "decisive_confidence_adjustment": 0.0,
            "decisive_aware_candidate_confidence": round(original_confidence, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {cand_key}: no decisive action events linked. "
                f"Confidence unchanged at {original_confidence:.4f}."
            ),
        }

    da_scores = [
        float(e.get("decisive_action_score", 0.0) or 0.0)
        for e in candidate_events
    ]
    avg_da = sum(da_scores) / len(da_scores) if da_scores else 0.0
    top_da = max(da_scores) if da_scores else 0.0

    clear_count = sum(
        1 for e in candidate_events
        if e.get("decisive_action_label") == "clear_decisive_action"
    )
    likely_count = sum(
        1 for e in candidate_events
        if e.get("decisive_action_label") == "likely_decisive_action"
    )
    possible_count = sum(
        1 for e in candidate_events
        if e.get("decisive_action_label") == "possible_decisive_action"
    )
    attack_no_res_count = sum(
        1 for e in candidate_events
        if e.get("decisive_action_label") == "attack_without_clear_resolution"
    )
    non_count = sum(
        1 for e in candidate_events
        if e.get("decisive_action_label") == "non_decisive_or_unclear"
    )
    total = len(candidate_events)

    clear_ratio = clear_count / total if total > 0 else 0.0
    likely_ratio = likely_count / total if total > 0 else 0.0
    possible_ratio = possible_count / total if total > 0 else 0.0

    # Candidate support formula
    candidate_decisive_support_score = (
        0.35 * avg_da +
        0.30 * top_da +
        0.20 * clear_ratio +
        0.10 * likely_ratio +
        0.05 * possible_ratio
    )
    candidate_decisive_support_score = _clamp(candidate_decisive_support_score)

    # Confidence adjustment
    adjustment = 0.0
    if config.candidate_decisive_support_enabled:
        if candidate_decisive_support_score >= config.minimum_decisive_support_for_positive_adjustment:
            boost = config.decisive_confidence_adjustment_max_boost * candidate_decisive_support_score
            adjustment = round(boost, 4)
        elif candidate_decisive_support_score < config.minimum_decisive_support_for_confidence_neutral:
            penalty = config.decisive_confidence_adjustment_max_penalty * (1.0 - candidate_decisive_support_score)

            # Extra hard rule: >50% non_decisive_or_unclear
            if non_count > total * 0.5:
                penalty *= 1.3

            adjustment = round(-penalty, 4)

    new_confidence = _clamp(original_confidence + adjustment)

    # Status impact
    if adjustment > 0.001:
        status_impact = "boosted"
        downstream_effect = "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream_effect = "re_ranked_lower_due_to_lack_of_decisive_support"
    else:
        status_impact = "unchanged"
        downstream_effect = "none"

    # Rationale
    rationale_parts: list[str] = []
    rationale_parts.append(
        f"Candidate {cand_key}: "
        f"{total} event(s), avg_da={avg_da:.3f}, top_da={top_da:.3f}, "
        f"clear={clear_count}, likely={likely_count}, "
        f"possible={possible_count}, attack_no_res={attack_no_res_count}, "
        f"non={non_count}"
    )
    rationale_parts.append(
        f"candidate_decisive_support_score={candidate_decisive_support_score:.3f}"
    )
    if adjustment > 0:
        rationale_parts.append(
            f"Boost +{adjustment:.4f} due to strong decisive-action support"
        )
    elif adjustment < 0:
        rationale_parts.append(
            f"Penalty {adjustment:.4f} due to weak decisive-action support"
        )
    else:
        rationale_parts.append(
            "No confidence adjustment — decisive support is neutral"
        )
    rationale_parts.append(
        f"Confidence: {original_confidence:.4f} → {new_confidence:.4f}"
    )

    return {
        "representative_candidate_key": cand_key,
        "representative_candidate_label": cand_label,
        "original_refined_candidate_confidence": round(original_confidence, 4),
        "avg_decisive_action_score": round(avg_da, 4),
        "top_decisive_action_score": round(top_da, 4),
        "candidate_decisive_support_score": round(candidate_decisive_support_score, 4),
        "clear_decisive_action_count": clear_count,
        "likely_decisive_action_count": likely_count,
        "possible_decisive_action_count": possible_count,
        "attack_without_clear_resolution_count": attack_no_res_count,
        "non_decisive_or_unclear_count": non_count,
        "decisive_confidence_adjustment": adjustment,
        "decisive_aware_candidate_confidence": round(new_confidence, 4),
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
        label = str(c.get("representative_candidate_label", key))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "original_refined_candidate_confidence": round(conf, 4),
            "avg_decisive_action_score": 0.0,
            "top_decisive_action_score": 0.0,
            "candidate_decisive_support_score": 0.0,
            "clear_decisive_action_count": 0,
            "likely_decisive_action_count": 0,
            "possible_decisive_action_count": 0,
            "attack_without_clear_resolution_count": 0,
            "non_decisive_or_unclear_count": 0,
            "decisive_confidence_adjustment": 0.0,
            "decisive_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: candidate decisive support is "
                f"disabled (candidate_decisive_support_enabled=False). "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_decisive_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "candidate_decisive_support_enabled": False,
            "decisive_confidence_adjustment_max_boost": 0.0,
            "decisive_confidence_adjustment_max_penalty": 0.0,
            "minimum_decisive_support_for_positive_adjustment": 0.0,
            "minimum_decisive_support_for_confidence_neutral": 0.0,
        },
        "blockers": [{"reason": "candidate_decisive_support_disabled"}],
    }


def _no_evidence_candidate_result(
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    results = []
    for c in candidates:
        key = str(c.get("representative_candidate_key", ""))
        label = str(c.get("representative_candidate_label", key))
        conf = _extract_candidate_confidence(c)
        results.append({
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "original_refined_candidate_confidence": round(conf, 4),
            "avg_decisive_action_score": 0.0,
            "top_decisive_action_score": 0.0,
            "candidate_decisive_support_score": 0.0,
            "clear_decisive_action_count": 0,
            "likely_decisive_action_count": 0,
            "possible_decisive_action_count": 0,
            "attack_without_clear_resolution_count": 0,
            "non_decisive_or_unclear_count": 0,
            "decisive_confidence_adjustment": 0.0,
            "decisive_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "confidence_rationale": (
                f"Candidate {key}: no decisive action event data available. "
                f"Confidence unchanged."
            ),
        })

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_clear_decisive_support": 0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "candidate_decisive_support_enabled": True,
            "decisive_confidence_adjustment_max_boost": 0.0,
            "decisive_confidence_adjustment_max_penalty": 0.0,
            "minimum_decisive_support_for_positive_adjustment": 0.0,
            "minimum_decisive_support_for_confidence_neutral": 0.0,
        },
        "blockers": [{"reason": "no_decisive_action_events_to_aggregate"}],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _extract_candidate_confidence(candidate: dict[str, Any]) -> float:
    val = candidate.get("decisive_aware_candidate_confidence")
    if val is not None:
        return float(val)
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
