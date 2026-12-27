"""
Render Composition Summary / Candidate-Level Render Support — Batch RG-1

Aggregates per-event render composition into candidate-level render support
with render confidence adjustment.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def summarize_render_composition(result: dict[str, Any]) -> dict[str, Any]:
    """Produce compact summary from render composition output."""
    events = result.get("events", [])
    summary = result.get("summary", {})
    blockers = result.get("blockers", [])
    honest_limits = result.get("honest_limits", "")

    return {
        "total_events": summary.get("total_events", len(events)),
        "avg_render_stability_score": summary.get("avg_render_stability_score", 0.0),
        "avg_render_readability_score": summary.get("avg_render_readability_score", 0.0),
        "avg_render_quality_score": summary.get("avg_render_quality_score", 0.0),
        "max_render_quality_score": summary.get("max_render_quality_score", 0.0),
        "high_render_quality_count": summary.get("high_render_quality_count", 0),
        "low_render_quality_count": summary.get("low_render_quality_count", 0),
        "strategy_distribution": summary.get("strategy_distribution", {}),
        "top_events": sorted(events, key=lambda e: e.get("render_quality_score", 0.0), reverse=True)[:10],
        "config_used": result.get("config_used", {}),
        "blockers": blockers,
        "honest_limits": honest_limits,
    }


def summarize_candidate_render_composition_support(
    candidates: list[dict[str, Any]],
    render_composition_summary: dict[str, Any],
    *,
    smart_crop_summary: dict[str, Any] | None = None,
    highlight_packaging_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level render composition support.

    Applies candidate hard rules:
    Rule 1: >50% poor render quality or unsafe text → penalty
    Rule 2: high-quality renderable positive action → allow boost
    Rule 3: dribble/shot with strong render stability → protect
    Rule 4: clearance/unresolved + poor render → suppress harder
    Rule 5: mixed render but one strong publishable clip → moderated support
    """
    if config is None:
        config = PipelineConfig()

    if not config.render_composition_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    rc_events = render_composition_summary.get("events", [])
    if not rc_events:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(e.get("candidate_key", "")) for e in rc_events)

    # Build lookup maps
    sc_map: dict[str, float] = {}
    if smart_crop_summary:
        for ev in smart_crop_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            sc_map[ck] = float(ev.get("framing_quality_score", 0.0) or 0.0)

    pkg_map: dict[str, float] = {}
    if highlight_packaging_summary:
        for ev in highlight_packaging_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            pkg_map[ck] = float(ev.get("packaging_quality_score", 0.0) or 0.0)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in rc_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(rc_events)

        result = _compute_candidate_render_support(candidate, ce, sc_map, pkg_map, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))
    high_quality = sum(1 for r in results
                       if r["average_render_quality_score"] >= config.render_high_quality_threshold)

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_high_render_quality": high_quality,
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "render_composition_affects_candidate_confidence": config.render_composition_affects_candidate_confidence,
            "render_composition_boost_cap": config.render_composition_boost_cap,
            "render_composition_penalty_cap": config.render_composition_penalty_cap,
            "render_high_quality_threshold": config.render_high_quality_threshold,
            "render_low_quality_threshold": config.render_low_quality_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_render_support(
    candidate: dict[str, Any],
    render_events: list[dict[str, Any]],
    smart_crop_map: dict[str, float],
    packaging_map: dict[str, float],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level render support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)
    sc_conf = _extract_smart_crop_confidence(candidate)

    if not render_events:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "average_render_quality_score": 0.0,
            "top_render_quality_score": 0.0,
            "average_render_stability_score": 0.0,
            "average_render_readability_score": 0.0,
            "average_render_balance_score": 0.0,
            "average_render_safety_score": 0.0,
            "dominant_composition_strategy_label": "unknown",
            "high_render_quality_ratio": 0.0,
            "render_confidence_adjustment": 0.0,
            "smart_crop_confidence_before_render": round(sc_conf, 4),
            "render_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "render_rationale": f"Candidate {ck}: no render composition events linked.",
        }

    # Aggregate scores
    quality_scores = [float(e.get("render_quality_score", 0.0) or 0.0) for e in render_events]
    stability_scores = [float(e.get("render_stability_score", 0.0) or 0.0) for e in render_events]
    readability_scores = [float(e.get("render_readability_score", 0.0) or 0.0) for e in render_events]
    balance_scores = [float(e.get("render_balance_score", 0.0) or 0.0) for e in render_events]
    safety_scores = [float(e.get("render_safety_score", 0.0) or 0.0) for e in render_events]

    avg_quality = _safe_mean(quality_scores)
    top_quality = max(quality_scores) if quality_scores else 0.0
    avg_stability = _safe_mean(stability_scores)
    avg_readability = _safe_mean(readability_scores)
    avg_balance = _safe_mean(balance_scores)
    avg_safety = _safe_mean(safety_scores)

    # Dominant strategy
    strategy_counts: dict[str, int] = {}
    for e in render_events:
        s = e.get("composition_strategy_label", "unknown")
        strategy_counts[s] = strategy_counts.get(s, 0) + 1
    dominant_strategy = max(strategy_counts, key=strategy_counts.get) if strategy_counts else "unknown"

    # High quality ratio
    high_quality_count = sum(1 for s in quality_scores
                             if s >= config.render_high_quality_threshold)
    high_quality_ratio = high_quality_count / max(len(quality_scores), 1)

    # Candidate render support score
    candidate_render_support_score = _clamp(
        0.30 * avg_quality +
        0.20 * top_quality +
        0.15 * avg_stability +
        0.15 * avg_readability +
        0.10 * avg_safety +
        0.10 * high_quality_ratio
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: >50% poor render quality or unsafe text layout → penalty
    low_quality_count = sum(1 for s in quality_scores
                            if s < config.render_low_quality_threshold)
    unsafe_text_count = sum(1 for e in render_events
                            if e.get("text_recommended_region", {}).get(
                                "recommended_text_region_label", "") == "text_not_recommended")
    poor_render_ratio = max(low_quality_count, unsafe_text_count) / max(len(render_events), 1)
    rule1_penalty = poor_render_ratio > 0.50

    # Rule 2: high-quality renderable positive action → allow boost
    positive_labels = {
        "likely_shot_like_action", "likely_cross_like_delivery",
        "likely_cutback_or_final_pass", "likely_dribble_breakthrough",
        "likely_scramble_box_action", "likely_save_like_aftermath",
    }
    has_high_quality_positive = any(
        e.get("render_quality_score", 0.0) >= config.render_high_quality_threshold
        and e.get("composition_strategy_label", "") not in ("fallback_safe_composition",)
        for e in render_events
    )

    # Rule 3: dribble/shot with strong render stability + safe action protection → protect
    has_protected_dribble_or_shot = any(
        e.get("composition_strategy_label") in (
            "dribble_lane_preserving_composition",
            "shot_aftermath_centered_composition",
            "balanced_action_first_composition",
        )
        and e.get("render_stability_score", 0.0) >= config.render_text_stability_threshold
        and e.get("render_safety_score", 0.0) >= 0.50
        for e in render_events
    )

    # Rule 4: clearance/unresolved + poor render → suppress harder
    clearance_count = sum(1 for e in render_events
                          if e.get("composition_strategy_label") in (
                              "fallback_safe_composition",))
    rule4_suppress = (clearance_count / max(len(render_events), 1) > 0.50
                      and avg_quality < config.render_low_quality_threshold)

    # Rule 5: mixed render but one strong publishable clip → moderated support
    has_one_strong_clip = top_quality >= config.render_high_quality_threshold
    rule5_moderated = has_one_strong_clip and avg_quality < config.render_high_quality_threshold

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not rule5_moderated:
        penalty_strength = (poor_render_ratio - 0.50) * 2.0
        adjustment = -config.render_composition_penalty_cap * penalty_strength
    elif rule4_suppress:
        adjustment = -config.render_composition_penalty_cap * 1.2
    elif has_protected_dribble_or_shot:
        adjustment = min(config.render_composition_boost_cap * 0.5,
                         config.render_composition_boost_cap * candidate_render_support_score)
    elif has_high_quality_positive and candidate_render_support_score >= 0.55:
        adjustment = config.render_composition_boost_cap * candidate_render_support_score
    elif candidate_render_support_score >= config.render_high_quality_threshold:
        adjustment = config.render_composition_boost_cap * 0.5
    elif candidate_render_support_score < config.render_low_quality_threshold:
        adjustment = -config.render_composition_penalty_cap * 0.5

    if rule5_moderated:
        adjustment = max(adjustment, -config.render_composition_penalty_cap * 0.20)

    adjustment = round(_clamp(adjustment, -config.render_composition_penalty_cap,
                              config.render_composition_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_render_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_poor_render_quality"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(render_events)} event(s), avg_render={avg_quality:.3f}, "
        f"top_render={top_quality:.3f}, support_score={candidate_render_support_score:.3f}, "
        f"dominant_strategy={dominant_strategy}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: {poor_render_ratio:.0%} poor render/unsafe text → penalty")
    if has_high_quality_positive:
        rationale_parts.append("Rule 2: high-quality renderable positive event → boost eligible")
    if has_protected_dribble_or_shot:
        rationale_parts.append("Rule 3: dribble/shot with strong render stability → protected")
    if rule4_suppress:
        rationale_parts.append("Rule 4: clearance/unresolved + poor render → suppressed harder")
    if rule5_moderated:
        rationale_parts.append("Rule 5: one strong publishable clip → moderated support")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f} for quality render composition")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f} for poor render quality")
    else:
        rationale_parts.append("Neutral render support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "average_render_quality_score": round(avg_quality, 4),
        "top_render_quality_score": round(top_quality, 4),
        "average_render_stability_score": round(avg_stability, 4),
        "average_render_readability_score": round(avg_readability, 4),
        "average_render_balance_score": round(avg_balance, 4),
        "average_render_safety_score": round(avg_safety, 4),
        "dominant_composition_strategy_label": dominant_strategy,
        "high_render_quality_ratio": round(high_quality_ratio, 4),
        "render_confidence_adjustment": adjustment,
        "smart_crop_confidence_before_render": round(sc_conf, 4),
        "render_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "render_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        sc_conf = _extract_smart_crop_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_render_quality_score": 0.0,
            "top_render_quality_score": 0.0,
            "average_render_stability_score": 0.0,
            "average_render_readability_score": 0.0,
            "average_render_balance_score": 0.0,
            "average_render_safety_score": 0.0,
            "dominant_composition_strategy_label": "unknown",
            "high_render_quality_ratio": 0.0,
            "render_confidence_adjustment": 0.0,
            "smart_crop_confidence_before_render": round(sc_conf, 4),
            "render_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "render_rationale": f"Candidate {k}: render composition disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_render_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"render_composition_affects_candidate_confidence": False},
        "blockers": [{"reason": "render_composition_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        sc_conf = _extract_smart_crop_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_render_quality_score": 0.0,
            "top_render_quality_score": 0.0,
            "average_render_stability_score": 0.0,
            "average_render_readability_score": 0.0,
            "average_render_balance_score": 0.0,
            "average_render_safety_score": 0.0,
            "dominant_composition_strategy_label": "unknown",
            "high_render_quality_ratio": 0.0,
            "render_confidence_adjustment": 0.0,
            "smart_crop_confidence_before_render": round(sc_conf, 4),
            "render_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "render_rationale": f"Candidate {k}: no render composition data.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_render_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"render_composition_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_render_composition_events"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("render_aware_candidate_confidence",
              "framing_aware_candidate_confidence",
              "highlight_packaging_aware_candidate_confidence",
              "event_type_aware_candidate_confidence",
              "refined_candidate_confidence",
              "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _extract_smart_crop_confidence(c: dict) -> float:
    for k in ("framing_aware_candidate_confidence",
              "highlight_packaging_aware_candidate_confidence",
              "event_type_aware_candidate_confidence",
              "refined_candidate_confidence",
              "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _safe_mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))
