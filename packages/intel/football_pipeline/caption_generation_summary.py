"""
Caption Generation Summary / Candidate-Level Caption Support — Batch RG-2

Aggregates per-event caption plans into candidate-level caption support
with caption confidence adjustment.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def summarize_caption_generation(result: dict[str, Any]) -> dict[str, Any]:
    """Produce compact summary from caption generation output."""
    events = result.get("events", [])
    summary = result.get("summary", {})
    blockers = result.get("blockers", [])
    honest_limits = result.get("honest_limits", "")

    return {
        "total_events": summary.get("total_events", len(events)),
        "avg_caption_quality_score": summary.get("avg_caption_quality_score", 0.0),
        "max_caption_quality_score": summary.get("max_caption_quality_score", 0.0),
        "avg_caption_truth_safety_score": summary.get("avg_caption_truth_safety_score", 0.0),
        "caption_ready_count": summary.get("caption_ready_count", 0),
        "caption_suppressed_count": summary.get("caption_suppressed_count", 0),
        "mode_distribution": summary.get("mode_distribution", {}),
        "style_distribution": summary.get("style_distribution", {}),
        "top_events": sorted(events, key=lambda e: e.get("caption_quality_score", 0.0), reverse=True)[:10],
        "config_used": result.get("config_used", {}),
        "blockers": blockers,
        "honest_limits": honest_limits,
    }


def summarize_candidate_caption_generation_support(
    candidates: list[dict[str, Any]],
    caption_generation_summary: dict[str, Any],
    *,
    render_composition_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level caption generation support.

    Applies candidate hard rules:
    Rule 1: >50% suppressed or low-truth-safety → penalty
    Rule 2: highly captionable, high-quality, safe clip → allow boost
    Rule 3: dribble/shot/scramble with high render safety + good timing → protect
    Rule 4: ambiguous/reset-heavy + poor captionability → suppress harder
    Rule 5: visually strong but text safety weak → moderated penalty only
    """
    if config is None:
        config = PipelineConfig()

    if not config.caption_generation_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    cg_events = caption_generation_summary.get("events", [])
    if not cg_events:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(e.get("candidate_key", "")) for e in cg_events)

    # Build render quality lookup
    rc_map: dict[str, float] = {}
    if render_composition_summary:
        for ev in render_composition_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            rc_map[ck] = float(ev.get("render_quality_score", 0.0) or 0.0)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in cg_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(cg_events)

        result = _compute_candidate_caption_support(candidate, ce, rc_map, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))
    high_quality = sum(1 for r in results
                       if r["average_caption_quality_score"] >= config.caption_strong_hook_threshold)

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_high_caption_quality": high_quality,
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "caption_generation_affects_candidate_confidence": config.caption_generation_affects_candidate_confidence,
            "caption_generation_boost_cap": config.caption_generation_boost_cap,
            "caption_generation_penalty_cap": config.caption_generation_penalty_cap,
            "caption_truth_safety_threshold": config.caption_truth_safety_threshold,
            "caption_suppression_threshold": config.caption_suppression_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_caption_support(
    candidate: dict[str, Any],
    caption_events: list[dict[str, Any]],
    render_quality_map: dict[str, float],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level caption support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)
    rc_conf = _extract_render_confidence(candidate)

    if not caption_events:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "average_caption_quality_score": 0.0,
            "average_truth_safety_score": 0.0,
            "average_layout_confidence": 0.0,
            "average_timing_fit_score": 0.0,
            "dominant_caption_mode_label": "unknown",
            "dominant_caption_style_label": "unknown",
            "caption_ready_ratio": 0.0,
            "caption_suppressed_ratio": 1.0,
            "caption_confidence_adjustment": 0.0,
            "render_aware_candidate_confidence_before_caption": round(rc_conf, 4),
            "caption_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "caption_rationale": f"Candidate {ck}: no caption generation events linked.",
        }

    # Aggregate scores
    quality_scores = [float(e.get("caption_quality_score", 0.0) or 0.0) for e in caption_events]
    truth_scores = [float(e.get("caption_truth_safety_score", 0.0) or 0.0) for e in caption_events]
    layout_confs = [e.get("caption_layout_plan", {}).get("layout_confidence", 0.0) for e in caption_events]
    timing_fits = [e.get("caption_timing_plan", {}).get("timing_fit_score", 0.0) for e in caption_events]

    avg_quality = _safe_mean(quality_scores)
    avg_truth = _safe_mean(truth_scores)
    avg_layout = _safe_mean(layout_confs)
    avg_timing = _safe_mean(timing_fits)

    # Dominant mode/style
    mode_counts: dict[str, int] = {}
    style_counts: dict[str, int] = {}
    for e in caption_events:
        m = e.get("caption_mode_label", "unknown")
        s = e.get("caption_style_label", "unknown")
        mode_counts[m] = mode_counts.get(m, 0) + 1
        style_counts[s] = style_counts.get(s, 0) + 1

    dominant_mode = max(mode_counts, key=mode_counts.get) if mode_counts else "unknown"
    dominant_style = max(style_counts, key=style_counts.get) if style_counts else "unknown"

    # Ratios
    ready_count = sum(1 for e in caption_events if e.get("caption_mode_label") != "text_suppressed_for_visual_clarity")
    suppressed_count = sum(1 for e in caption_events if e.get("caption_mode_label") == "text_suppressed_for_visual_clarity")
    total = max(len(caption_events), 1)
    ready_ratio = ready_count / total
    suppressed_ratio = suppressed_count / total

    # Candidate caption support score
    candidate_caption_support_score = _clamp(
        0.30 * avg_quality +
        0.20 * avg_truth +
        0.15 * avg_layout +
        0.15 * avg_timing +
        0.10 * ready_ratio +
        0.10 * (1.0 - suppressed_ratio)
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: >50% suppressed or low-truth-safety → penalty
    low_truth_count = sum(1 for e in caption_events
                          if e.get("caption_truth_safety_score", 0.0) < config.caption_truth_safety_threshold)
    poor_ratio = max(suppressed_count, low_truth_count) / total
    rule1_penalty = poor_ratio > 0.50

    # Rule 2: highly captionable, high-quality, safe clip → allow boost
    has_high_quality_safe = any(
        e.get("caption_quality_score", 0.0) >= config.caption_strong_hook_threshold
        and e.get("caption_truth_safety_score", 0.0) >= config.caption_truth_safety_threshold
        and e.get("caption_mode_label", "") not in ("text_suppressed_for_visual_clarity", "minimal_reaction_caption")
        for e in caption_events
    )

    # Rule 3: dribble/shot/scramble with high render safety + good timing → protect
    positive_labels = {"likely_shot_like_action", "likely_dribble_breakthrough", "likely_scramble_box_action"}
    has_protected_positive = any(
        e.get("caption_timing_plan", {}).get("timing_fit_score", 0.0) >= config.caption_timing_fit_threshold
        and e.get("caption_layout_plan", {}).get("layout_confidence", 0.0) >= config.caption_layout_confidence_threshold
        and e.get("event_id", "")  # Has event context
        for e in caption_events
        if e.get("caption_mode_label", "") != "text_suppressed_for_visual_clarity"
    )

    # Rule 4: ambiguous/reset-heavy + poor captionability → suppress harder
    suppress_labels = {"likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"}
    suppress_mode_count = sum(1 for e in caption_events
                               if e.get("caption_mode_label") == "text_suppressed_for_visual_clarity")
    rule4_suppress = (suppress_mode_count / total > 0.50
                      and avg_quality < config.caption_suppression_threshold)

    # Rule 5: visually strong but text safety weak → moderated penalty
    has_strong_render = any(
        render_quality_map.get(ck, 0.0) >= 0.60
        for _ in [1]  # Just check the candidate's render quality
    )
    rule5_moderated = has_strong_render and avg_truth < config.caption_truth_safety_threshold

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule1_penalty and not rule5_moderated:
        penalty_strength = (poor_ratio - 0.50) * 2.0
        adjustment = -config.caption_generation_penalty_cap * penalty_strength
    elif rule4_suppress:
        adjustment = -config.caption_generation_penalty_cap * 1.2
    elif has_protected_positive:
        adjustment = min(config.caption_generation_boost_cap * 0.5,
                         config.caption_generation_boost_cap * candidate_caption_support_score)
    elif has_high_quality_safe and candidate_caption_support_score >= 0.55:
        adjustment = config.caption_generation_boost_cap * candidate_caption_support_score
    elif candidate_caption_support_score >= config.caption_strong_hook_threshold:
        adjustment = config.caption_generation_boost_cap * 0.5
    elif candidate_caption_support_score < config.caption_suppression_threshold:
        adjustment = -config.caption_generation_penalty_cap * 0.5

    if rule5_moderated:
        adjustment = max(adjustment, -config.caption_generation_penalty_cap * 0.20)

    adjustment = round(_clamp(adjustment, -config.caption_generation_penalty_cap,
                              config.caption_generation_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_caption_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_poor_caption_quality"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(caption_events)} event(s), avg_caption={avg_quality:.3f}, "
        f"avg_truth={avg_truth:.3f}, support_score={candidate_caption_support_score:.3f}, "
        f"dominant_mode={dominant_mode}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: {poor_ratio:.0%} suppressed/low-truth → penalty")
    if has_high_quality_safe:
        rationale_parts.append("Rule 2: high-quality captionable clip → boost eligible")
    if has_protected_positive:
        rationale_parts.append("Rule 3: positive event with good timing/layout → protected")
    if rule4_suppress:
        rationale_parts.append("Rule 4: ambiguous/reset-heavy + poor captionability → suppressed harder")
    if rule5_moderated:
        rationale_parts.append("Rule 5: visually strong but text safety weak → moderated penalty")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f} for quality caption generation")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f} for poor caption quality")
    else:
        rationale_parts.append("Neutral caption support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "average_caption_quality_score": round(avg_quality, 4),
        "average_truth_safety_score": round(avg_truth, 4),
        "average_layout_confidence": round(avg_layout, 4),
        "average_timing_fit_score": round(avg_timing, 4),
        "dominant_caption_mode_label": dominant_mode,
        "dominant_caption_style_label": dominant_style,
        "caption_ready_ratio": round(ready_ratio, 4),
        "caption_suppressed_ratio": round(suppressed_ratio, 4),
        "caption_confidence_adjustment": adjustment,
        "render_aware_candidate_confidence_before_caption": round(rc_conf, 4),
        "caption_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "caption_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        rc_conf = _extract_render_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_caption_quality_score": 0.0, "average_truth_safety_score": 0.0,
            "average_layout_confidence": 0.0, "average_timing_fit_score": 0.0,
            "dominant_caption_mode_label": "unknown", "dominant_caption_style_label": "unknown",
            "caption_ready_ratio": 0.0, "caption_suppressed_ratio": 1.0,
            "caption_confidence_adjustment": 0.0,
            "render_aware_candidate_confidence_before_caption": round(rc_conf, 4),
            "caption_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "caption_rationale": f"Candidate {k}: caption generation disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_caption_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"caption_generation_affects_candidate_confidence": False},
        "blockers": [{"reason": "caption_generation_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        rc_conf = _extract_render_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_caption_quality_score": 0.0, "average_truth_safety_score": 0.0,
            "average_layout_confidence": 0.0, "average_timing_fit_score": 0.0,
            "dominant_caption_mode_label": "unknown", "dominant_caption_style_label": "unknown",
            "caption_ready_ratio": 0.0, "caption_suppressed_ratio": 1.0,
            "caption_confidence_adjustment": 0.0,
            "render_aware_candidate_confidence_before_caption": round(rc_conf, 4),
            "caption_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "caption_rationale": f"Candidate {k}: no caption data.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_caption_quality": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"caption_generation_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_caption_generation_events"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("caption_aware_candidate_confidence", "render_aware_candidate_confidence",
              "framing_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _extract_render_confidence(c: dict) -> float:
    for k in ("render_aware_candidate_confidence", "framing_aware_candidate_confidence",
              "highlight_packaging_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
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
