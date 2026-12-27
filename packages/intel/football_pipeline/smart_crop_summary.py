"""
Smart Crop Summary / Candidate-Level Framing Support — Batch FI-13

Aggregates per-event smart crop framing into candidate-level framing support
with framing confidence adjustment.

Each candidate outputs:
- candidate_key
- average_framing_quality_score
- top_framing_quality_score
- average_crop_stability_score
- average_crop_visibility_score
- average_crop_recovery_score
- dominant_crop_strategy_label
- high_quality_framing_ratio
- framing_confidence_adjustment
- highlight_packaging_confidence_before_framing
- framing_aware_candidate_confidence
- status_impact
- downstream_effect
- framing_rationale
"""
from __future__ import annotations

import math
from typing import Any
from .config import PipelineConfig


def summarize_smart_crop_framing(result: dict[str, Any]) -> dict[str, Any]:
    """Produce compact summary from smart crop framing output."""
    events = result.get("events", [])
    summary = result.get("summary", {})
    blockers = result.get("blockers", [])
    honest_limits = result.get("honest_limits", "")

    return {
        "total_events": summary.get("total_events", len(events)),
        "avg_crop_stability_score": summary.get("avg_crop_stability_score", 0.0),
        "avg_crop_visibility_score": summary.get("avg_crop_visibility_score", 0.0),
        "avg_framing_quality_score": summary.get("avg_framing_quality_score", 0.0),
        "max_framing_quality_score": summary.get("max_framing_quality_score", 0.0),
        "high_quality_framing_count": summary.get("high_quality_framing_count", 0),
        "low_quality_framing_count": summary.get("low_quality_framing_count", 0),
        "strategy_distribution": summary.get("strategy_distribution", {}),
        "top_events": sorted(events, key=lambda e: e.get("framing_quality_score", 0.0), reverse=True)[:10],
        "config_used": result.get("config_used", {}),
        "blockers": blockers,
        "honest_limits": honest_limits,
    }


def summarize_candidate_smart_crop_support(
    candidates: list[dict[str, Any]],
    smart_crop_summary: dict[str, Any],
    *,
    highlight_packaging_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level framing support from smart crop framing results.

    Applies candidate hard rules:
    Rule 1: >50% poor framing → meaningful penalty
    Rule 2: high-quality framed positive event → allow boost
    Rule 3: dribble-breakthrough + good follow crop → protect
    Rule 4: mostly clearance/unresolved + weak framing → suppress harder
    Rule 5: anchor loss but strong packaging → moderated penalty only
    """
    if config is None:
        config = PipelineConfig()

    if not config.smart_crop_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    sc_events = smart_crop_summary.get("events", [])
    if not sc_events:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(e.get("candidate_key", "")) for e in sc_events)

    # Build packaging lookup
    pkg_map: dict[str, float] = {}
    if highlight_packaging_summary:
        for ev in highlight_packaging_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            pkg_map[ck] = float(ev.get("packaging_quality_score", 0.0) or 0.0)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in sc_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(sc_events)

        result = _compute_candidate_framing_support(candidate, ce, pkg_map, config)
        results.append(result)

    # Summary
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))
    high_quality = sum(1 for r in results
                       if r["average_framing_quality_score"] >= config.smart_crop_high_quality_framing_threshold)

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_high_framing_quality": high_quality,
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "smart_crop_affects_candidate_confidence": config.smart_crop_affects_candidate_confidence,
            "smart_crop_framing_boost_cap": config.smart_crop_framing_boost_cap,
            "smart_crop_framing_penalty_cap": config.smart_crop_framing_penalty_cap,
            "smart_crop_high_quality_framing_threshold": config.smart_crop_high_quality_framing_threshold,
            "smart_crop_low_quality_framing_threshold": config.smart_crop_low_quality_framing_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_framing_support(
    candidate: dict[str, Any],
    framing_events: list[dict[str, Any]],
    packaging_map: dict[str, float],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level framing support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)

    # Get packaging confidence before framing
    pkg_conf = _extract_packaging_confidence(candidate)

    if not framing_events:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "average_framing_quality_score": 0.0,
            "top_framing_quality_score": 0.0,
            "average_crop_stability_score": 0.0,
            "average_crop_visibility_score": 0.0,
            "average_crop_recovery_score": 0.0,
            "dominant_crop_strategy_label": "unknown",
            "high_quality_framing_ratio": 0.0,
            "framing_confidence_adjustment": 0.0,
            "highlight_packaging_confidence_before_framing": round(pkg_conf, 4),
            "framing_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "framing_rationale": f"Candidate {ck}: no framing events linked.",
        }

    # Aggregate framing scores
    framing_scores = [float(e.get("framing_quality_score", 0.0) or 0.0) for e in framing_events]
    stability_scores = [float(e.get("crop_stability_score", 0.0) or 0.0) for e in framing_events]
    visibility_scores = [float(e.get("crop_visibility_score", 0.0) or 0.0) for e in framing_events]
    recovery_scores = [float(e.get("crop_recovery_score", 0.0) or 0.0) for e in framing_events]

    avg_framing = _safe_mean(framing_scores)
    top_framing = max(framing_scores) if framing_scores else 0.0
    avg_stability = _safe_mean(stability_scores)
    avg_visibility = _safe_mean(visibility_scores)
    avg_recovery = _safe_mean(recovery_scores)

    # Dominant crop strategy
    strategy_counts: dict[str, int] = {}
    for e in framing_events:
        s = e.get("crop_strategy_label", "unknown")
        strategy_counts[s] = strategy_counts.get(s, 0) + 1
    dominant_strategy = max(strategy_counts, key=strategy_counts.get) if strategy_counts else "unknown"

    # High quality framing ratio
    high_quality_count = sum(1 for s in framing_scores
                             if s >= config.smart_crop_high_quality_framing_threshold)
    high_quality_ratio = high_quality_count / max(len(framing_scores), 1)

    # Candidate framing support score (suggested formula)
    candidate_framing_support_score = _clamp(
        0.35 * avg_framing +
        0.20 * top_framing +
        0.20 * avg_stability +
        0.15 * avg_visibility +
        0.10 * high_quality_ratio
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: >50% poor framing → meaningful penalty
    low_quality_count = sum(1 for s in framing_scores
                            if s < config.smart_crop_low_quality_framing_threshold)
    poor_framing_ratio = low_quality_count / max(len(framing_scores), 1)
    rule1_penalty = poor_framing_ratio > 0.50

    # Rule 2: high-quality framed positive event → allow boost
    positive_event_types = {
        "likely_shot_like_action", "likely_cross_like_delivery",
        "likely_cutback_or_final_pass", "likely_dribble_breakthrough",
        "likely_scramble_box_action", "likely_save_like_aftermath",
    }
    has_high_quality_positive = any(
        e.get("framing_quality_score", 0.0) >= config.smart_crop_high_quality_framing_threshold
        and e.get("crop_strategy_label", "") not in ("fallback_stable_crop", "replay_resilient_crop")
        and e.get("event_id", "")  # has an event
        for e in framing_events
    )

    # Rule 3: dribble-breakthrough + good follow crop → protect
    has_protected_dribble = any(
        e.get("crop_strategy_label") == "dribble_carry_crop"
        and e.get("framing_quality_score", 0.0) >= 0.55
        for e in framing_events
    )

    # Rule 4: mostly clearance/unresolved + weak framing → suppress harder
    clearance_unresolved_count = sum(1 for e in framing_events
                                     if e.get("crop_strategy_label") in
                                     ("broadcast_safe_center_crop", "fallback_stable_crop"))
    rule4_suppress = (clearance_unresolved_count / max(len(framing_events), 1) > 0.50
                      and avg_framing < config.smart_crop_low_quality_framing_threshold)

    # Rule 5: anchor loss but strong packaging → moderated penalty only
    avg_recovery_score = avg_recovery
    has_strong_packaging = any(
        packaging_map.get(str(e.get("candidate_key", "")), 0.0) >= 0.65
        for e in framing_events
    )
    rule5_moderated = avg_recovery_score < 0.40 and has_strong_packaging

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not rule5_moderated:
        # Meaningful penalty
        penalty_strength = (poor_framing_ratio - 0.50) * 2.0  # 0.5-1.0 → 0.0-1.0
        adjustment = -config.smart_crop_framing_penalty_cap * penalty_strength
    elif rule4_suppress:
        # Suppress harder
        adjustment = -config.smart_crop_framing_penalty_cap * 1.2
    elif has_protected_dribble:
        # Protect — small boost or neutral
        adjustment = min(config.smart_crop_framing_boost_cap * 0.5,
                         config.smart_crop_framing_boost_cap * candidate_framing_support_score)
    elif has_high_quality_positive and candidate_framing_support_score >= 0.60:
        # Allow boost
        adjustment = config.smart_crop_framing_boost_cap * candidate_framing_support_score
    elif candidate_framing_support_score >= config.smart_crop_high_quality_framing_threshold:
        # Good framing — moderate boost
        adjustment = config.smart_crop_framing_boost_cap * 0.5
    elif candidate_framing_support_score < config.smart_crop_low_quality_framing_threshold:
        # Poor framing — penalty
        adjustment = -config.smart_crop_framing_penalty_cap * 0.5

    if rule5_moderated:
        # Moderated penalty only (don't double-penalize)
        adjustment = max(adjustment, -config.smart_crop_framing_penalty_cap * 0.25)

    adjustment = round(_clamp(adjustment, -config.smart_crop_framing_penalty_cap,
                              config.smart_crop_framing_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    # Status impact
    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_framing_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_poor_framing_quality"
    else:
        status_impact = "unchanged"
        downstream = "none"

    # Rationale
    rationale_parts = [
        f"Candidate {ck}: {len(framing_events)} event(s), avg_framing={avg_framing:.3f}, "
        f"top_framing={top_framing:.3f}, support_score={candidate_framing_support_score:.3f}, "
        f"dominant_strategy={dominant_strategy}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: {poor_framing_ratio:.0%} poor framing → penalty")
    if has_high_quality_positive:
        rationale_parts.append("Rule 2: high-quality positive event → boost eligible")
    if has_protected_dribble:
        rationale_parts.append("Rule 3: dribble-breakthrough with good follow → protected")
    if rule4_suppress:
        rationale_parts.append("Rule 4: mostly clearance/unresolved + weak framing → suppressed harder")
    if rule5_moderated:
        rationale_parts.append("Rule 5: anchor loss but strong packaging → moderated penalty")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f} for quality framing")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f} for poor framing")
    else:
        rationale_parts.append("Neutral framing support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "average_framing_quality_score": round(avg_framing, 4),
        "top_framing_quality_score": round(top_framing, 4),
        "average_crop_stability_score": round(avg_stability, 4),
        "average_crop_visibility_score": round(avg_visibility, 4),
        "average_crop_recovery_score": round(avg_recovery, 4),
        "dominant_crop_strategy_label": dominant_strategy,
        "high_quality_framing_ratio": round(high_quality_ratio, 4),
        "framing_confidence_adjustment": adjustment,
        "highlight_packaging_confidence_before_framing": round(pkg_conf, 4),
        "framing_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "framing_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        pkg_conf = _extract_packaging_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_framing_quality_score": 0.0,
            "top_framing_quality_score": 0.0,
            "average_crop_stability_score": 0.0,
            "average_crop_visibility_score": 0.0,
            "average_crop_recovery_score": 0.0,
            "dominant_crop_strategy_label": "unknown",
            "high_quality_framing_ratio": 0.0,
            "framing_confidence_adjustment": 0.0,
            "highlight_packaging_confidence_before_framing": round(pkg_conf, 4),
            "framing_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "framing_rationale": f"Candidate {k}: smart crop framing disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_framing_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"smart_crop_affects_candidate_confidence": False},
        "blockers": [{"reason": "smart_crop_framing_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        pkg_conf = _extract_packaging_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_framing_quality_score": 0.0,
            "top_framing_quality_score": 0.0,
            "average_crop_stability_score": 0.0,
            "average_crop_visibility_score": 0.0,
            "average_crop_recovery_score": 0.0,
            "dominant_crop_strategy_label": "unknown",
            "high_quality_framing_ratio": 0.0,
            "framing_confidence_adjustment": 0.0,
            "highlight_packaging_confidence_before_framing": round(pkg_conf, 4),
            "framing_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "framing_rationale": f"Candidate {k}: no framing data.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_framing_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"smart_crop_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_smart_crop_framing_events"}],
    }


def _extract_confidence(c: dict) -> float:
    """Extract latest candidate confidence from candidate dict."""
    for k in ("framing_aware_candidate_confidence",
              "highlight_packaging_aware_candidate_confidence",
              "event_type_aware_candidate_confidence",
              "play_state_aware_candidate_confidence",
              "scoreboard_aware_candidate_confidence",
              "broadcast_payoff_aware_candidate_confidence",
              "terminal_outcome_aware_candidate_confidence",
              "decisive_aware_candidate_confidence",
              "refined_candidate_confidence",
              "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _extract_packaging_confidence(c: dict) -> float:
    """Extract packaging confidence before framing."""
    for k in ("highlight_packaging_aware_candidate_confidence",
              "packaging_aware_candidate_confidence",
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
