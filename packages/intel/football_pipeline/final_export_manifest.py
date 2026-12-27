"""
Final Export Manifest / Candidate-Level Export Support — Batch RG-3

Produces master export manifest and candidate-level export support.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def build_final_export_manifest(
    render_plan_result: dict[str, Any],
    *,
    job_id: str = "default_job",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Produce one master export manifest for the whole job.

    Includes all render plans, exportable clips, blocked/suppressed clips,
    top export candidates, and summary stats.
    """
    if config is None:
        config = PipelineConfig()

    all_plans = render_plan_result.get("render_plans", [])
    summary = render_plan_result.get("summary", {})

    # Categorize plans
    ready_plans = [p for p in all_plans if p["export_status"] == "ready_for_export"]
    warning_plans = [p for p in all_plans if p["export_status"] == "ready_for_export_with_warnings"]
    blocked_plans = [p for p in all_plans if p["export_status"] == "blocked_from_export"]
    suppressed_plans = [p for p in all_plans if p["export_status"] == "suppressed_from_export"]

    # Top export candidates (already sorted by priority in render plan result)
    top_candidates = []
    exportable = ready_plans + warning_plans
    exportable.sort(key=lambda x: -x["export_priority_score"])
    top_candidates = exportable[:config.top_export_candidates_cap]

    return {
        "job_id": job_id,
        "export_manifest_version": config.export_manifest_version,
        "total_render_plans": len(all_plans),
        "ready_for_export_count": len(ready_plans),
        "ready_with_warnings_count": len(warning_plans),
        "blocked_count": len(blocked_plans),
        "suppressed_count": len(suppressed_plans),
        "top_export_candidates": [
            {
                "render_plan_id": p["render_plan_id"],
                "candidate_key": p["candidate_key"],
                "export_priority_score": p["export_priority_score"],
                "render_readiness_score": p["render_readiness_score"],
                "export_status": p["export_status"],
            }
            for p in top_candidates
        ],
        "render_plans": [p for p in ready_plans + warning_plans],
        "blocked_render_plans": blocked_plans,
        "suppressed_render_plans": suppressed_plans,
        "summary_stats": summary,
        "blockers": render_plan_result.get("blockers", []),
        "honest_limits": render_plan_result.get("honest_limits", ""),
    }


def summarize_candidate_render_export_support(
    candidates: list[dict[str, Any]],
    render_plan_result: dict[str, Any],
    *,
    caption_generation_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build candidate-level export support.

    Applies candidate hard rules:
    Rule 1: Most clips blocked/suppressed → meaningful penalty
    Rule 2: At least one highly render-ready, high-quality clip → strong boost
    Rule 3: Visually/textually clean with one warning-only clip → moderated support
    Rule 4: Dominated by low-value/blocked content → suppress harder
    Rule 5: One clip clearly publishable → top-clip protection
    """
    if config is None:
        config = PipelineConfig()

    if not config.final_render_export_affects_candidate_confidence:
        return _disabled_result(candidates, config)

    all_plans = render_plan_result.get("render_plans", [])
    if not all_plans:
        return _no_evidence_result(candidates, config)

    has_linking = any(str(p.get("candidate_key", "")) for p in all_plans)

    # Build caption quality lookup
    cg_map: dict[str, float] = {}
    if caption_generation_summary:
        for ev in caption_generation_summary.get("events", []):
            ck = str(ev.get("candidate_key", ""))
            cg_map[ck] = float(ev.get("caption_quality_score", 0.0) or 0.0)

    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [p for p in all_plans if str(p.get("candidate_key", "")) == ck]
        else:
            ce = list(all_plans)

        result = _compute_candidate_export_support(candidate, ce, cg_map, config)
        results.append(result)

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "candidates": results,
        "summary": {
            "total_candidates": len(results),
            "candidates_with_high_export_readiness": sum(
                1 for r in results if r["average_render_readiness_score"] >= config.minimum_render_readiness_threshold),
            "boosted": boosted,
            "unchanged": unchanged,
            "penalized": penalized,
        },
        "config_used": {
            "final_render_export_affects_candidate_confidence": config.final_render_export_affects_candidate_confidence,
            "render_export_boost_cap": config.render_export_boost_cap,
            "render_export_penalty_cap": config.render_export_penalty_cap,
            "minimum_render_readiness_threshold": config.minimum_render_readiness_threshold,
        },
        "blockers": [],
    }


def _compute_candidate_export_support(
    candidate: dict[str, Any],
    render_plans: list[dict[str, Any]],
    caption_quality_map: dict[str, float],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Compute candidate-level export support."""
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_confidence(candidate)
    caption_conf = _extract_caption_confidence(candidate)

    if not render_plans:
        return {
            "representative_candidate_key": ck,
            "representative_candidate_label": cl,
            "average_render_readiness_score": 0.0,
            "top_render_readiness_score": 0.0,
            "export_ready_clip_ratio": 0.0,
            "blocked_clip_ratio": 0.0,
            "suppressed_clip_ratio": 1.0,
            "render_export_confidence_adjustment": 0.0,
            "caption_aware_candidate_confidence_before_export": round(caption_conf, 4),
            "render_export_aware_candidate_confidence": round(orig_conf, 4),
            "status_impact": "unchanged",
            "downstream_effect": "none",
            "export_rationale": f"Candidate {ck}: no render plans linked.",
        }

    # Aggregate scores
    readiness_scores = [float(p.get("render_readiness_score", 0.0) or 0.0) for p in render_plans]
    avg_readiness = _safe_mean(readiness_scores)
    top_readiness = max(readiness_scores) if readiness_scores else 0.0

    # Status ratios
    total = max(len(render_plans), 1)
    ready_count = sum(1 for p in render_plans
                      if p["export_status"] in ("ready_for_export", "ready_for_export_with_warnings"))
    blocked_count = sum(1 for p in render_plans if p["export_status"] == "blocked_from_export")
    suppressed_count = sum(1 for p in render_plans if p["export_status"] == "suppressed_from_export")

    export_ready_ratio = ready_count / total
    blocked_ratio = blocked_count / total
    suppressed_ratio = suppressed_count / total

    # Quality consistency (low variance = consistent)
    if len(readiness_scores) > 1:
        mean_r = avg_readiness
        variance = sum((s - mean_r) ** 2 for s in readiness_scores) / len(readiness_scores)
        quality_consistency = max(0.0, 1.0 - variance * 5.0)
    else:
        quality_consistency = 0.7

    # Candidate export support score
    candidate_export_support_score = _clamp(
        0.35 * avg_readiness +
        0.20 * top_readiness +
        0.20 * export_ready_ratio +
        0.10 * (1.0 - blocked_ratio) +
        0.10 * (1.0 - suppressed_ratio) +
        0.05 * quality_consistency
    )

    # ── Candidate Hard Rules ─────────────────────────────────────────────

    # Rule 1: Most clips blocked/suppressed → penalty
    rule1_penalty = (blocked_ratio + suppressed_ratio) > 0.50

    # Rule 2: At least one highly render-ready, high-quality clip → strong boost
    has_strong_clip = top_readiness >= config.minimum_render_readiness_threshold and ready_count >= 1

    # Rule 3: Visually/textually clean but one warning-only clip → moderated support
    warning_count = sum(1 for p in render_plans if p["export_status"] == "ready_for_export_with_warnings")
    rule3_moderated = warning_count == 1 and blocked_count == 0 and suppressed_count == 0 and ready_count >= 1

    # Rule 4: Dominated by low-value/blocked content → suppress harder
    low_value_types = {"suppressed_from_export": 0, "blocked_from_export": 0}
    rule4_suppress = (blocked_count + suppressed_count) / total > 0.70

    # Rule 5: One clip clearly publishable → top-clip protection
    has_publishable_winner = top_readiness >= config.minimum_render_readiness_threshold and ready_count == 1

    # ── Confidence adjustment ────────────────────────────────────────────
    adjustment = 0.0

    if rule4_suppress and not has_strong_clip:
        adjustment = -config.render_export_penalty_cap * 1.2
    elif rule1_penalty and not has_strong_clip:
        penalty_strength = (blocked_ratio + suppressed_ratio - 0.50) * 2.0
        adjustment = -config.render_export_penalty_cap * penalty_strength
    elif has_strong_clip and candidate_export_support_score >= 0.55:
        adjustment = config.render_export_boost_cap * candidate_export_support_score
    elif has_publishable_winner:
        adjustment = config.render_export_boost_cap * 0.5
    elif rule3_moderated:
        adjustment = config.render_export_boost_cap * 0.3
    elif candidate_export_support_score >= config.minimum_render_readiness_threshold:
        adjustment = config.render_export_boost_cap * 0.3
    elif candidate_export_support_score < config.suppression_render_readiness_threshold:
        adjustment = -config.render_export_penalty_cap * 0.5

    adjustment = round(_clamp(adjustment, -config.render_export_penalty_cap,
                              config.render_export_boost_cap), 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact = "boosted"
        downstream = "re_ranked_with_higher_export_priority"
    elif adjustment < -0.001:
        status_impact = "ranked_lower"
        downstream = "re_ranked_lower_due_to_export_readiness"
    else:
        status_impact = "unchanged"
        downstream = "none"

    rationale_parts = [
        f"Candidate {ck}: {len(render_plans)} plan(s), avg_readiness={avg_readiness:.3f}, "
        f"top_readiness={top_readiness:.3f}, export_ratio={export_ready_ratio:.2f}, "
        f"support_score={candidate_export_support_score:.3f}",
    ]
    if rule1_penalty:
        rationale_parts.append(f"Rule 1: {blocked_ratio + suppressed_ratio:.0%} blocked/suppressed → penalty")
    if has_strong_clip:
        rationale_parts.append("Rule 2: highly render-ready clip → strong boost eligible")
    if rule3_moderated:
        rationale_parts.append("Rule 3: clean with one warning-only clip → moderated support")
    if rule4_suppress:
        rationale_parts.append("Rule 4: dominated by blocked/low-value content → suppressed harder")
    if has_publishable_winner:
        rationale_parts.append("Rule 5: one clearly publishable clip → top-clip protection")
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f} for strong export readiness")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f} for poor export readiness")
    else:
        rationale_parts.append("Neutral export support")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck,
        "representative_candidate_label": cl,
        "average_render_readiness_score": round(avg_readiness, 4),
        "top_render_readiness_score": round(top_readiness, 4),
        "export_ready_clip_ratio": round(export_ready_ratio, 4),
        "blocked_clip_ratio": round(blocked_ratio, 4),
        "suppressed_clip_ratio": round(suppressed_ratio, 4),
        "render_export_confidence_adjustment": adjustment,
        "caption_aware_candidate_confidence_before_export": round(caption_conf, 4),
        "render_export_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact,
        "downstream_effect": downstream,
        "export_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        caption_conf = _extract_caption_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_render_readiness_score": 0.0, "top_render_readiness_score": 0.0,
            "export_ready_clip_ratio": 0.0, "blocked_clip_ratio": 0.0, "suppressed_clip_ratio": 1.0,
            "render_export_confidence_adjustment": 0.0,
            "caption_aware_candidate_confidence_before_export": round(caption_conf, 4),
            "render_export_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "export_rationale": f"Candidate {k}: final render export is disabled.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_export_readiness": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"final_render_export_affects_candidate_confidence": False},
        "blockers": [{"reason": "final_render_export_disabled"}],
    }


def _no_evidence_result(candidates: list[dict], config: PipelineConfig) -> dict[str, Any]:
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_confidence(c)
        caption_conf = _extract_caption_confidence(c)
        results.append({
            "representative_candidate_key": k,
            "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "average_render_readiness_score": 0.0, "top_render_readiness_score": 0.0,
            "export_ready_clip_ratio": 0.0, "blocked_clip_ratio": 0.0, "suppressed_clip_ratio": 1.0,
            "render_export_confidence_adjustment": 0.0,
            "caption_aware_candidate_confidence_before_export": round(caption_conf, 4),
            "render_export_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "export_rationale": f"Candidate {k}: no render plan data.",
        })
    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_export_readiness": 0,
                     "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"final_render_export_affects_candidate_confidence": True},
        "blockers": [{"reason": "no_render_plan_data"}],
    }


def _extract_confidence(c: dict) -> float:
    for k in ("render_export_aware_candidate_confidence", "caption_aware_candidate_confidence",
              "framing_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None:
            return float(v)
    return 0.0


def _extract_caption_confidence(c: dict) -> float:
    for k in ("caption_aware_candidate_confidence", "render_aware_candidate_confidence",
              "framing_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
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
