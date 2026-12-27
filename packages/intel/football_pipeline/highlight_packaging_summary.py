"""
Highlight Packaging Summary — Batch FI-12

Aggregates per-event clip packaging into candidate-level support
with packaging confidence adjustment.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_highlight_packaging(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    return {
        "total_events": summary.get("total_events", len(events)),
        "avg_clip_duration_sec": summary.get("avg_clip_duration_sec", 0.0),
        "avg_packaging_quality_score": summary.get("avg_packaging_quality_score", 0.0),
        "clips_within_duration_bounds": summary.get("clips_within_duration_bounds", 0),
        "boosted_count": summary.get("boosted", 0),
        "unchanged_count": summary.get("unchanged", 0),
        "penalized_count": summary.get("penalized", 0),
        "top_events": sorted(events, key=lambda e: e.get("packaging_quality_score", 0.0), reverse=True)[:10],
        "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", []),
    }


def summarize_candidate_packaging(
    candidates: list[dict[str, Any]],
    packaging_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.packaging_affects_candidate_confidence:
        return _disabled_result(candidates)
    pkg_events = packaging_summary.get("events", [])
    if not pkg_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in pkg_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in pkg_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(pkg_events)
        results.append(_compute_candidate_pkg(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_high_packaging_quality":
                     sum(1 for r in results if r["avg_packaging_quality_score"] >= 0.70),
                     "boosted": boosted, "unchanged": unchanged, "penalized": penalized},
        "config_used": {"packaging_affects_candidate_confidence": config.packaging_affects_candidate_confidence,
                        "packaging_adjustment_max_boost": config.packaging_adjustment_max_boost,
                        "packaging_adjustment_max_penalty": config.packaging_adjustment_max_penalty},
        "blockers": [],
    }


def _compute_candidate_pkg(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
                "event_type_aware_candidate_confidence_before_packaging": round(orig, 4),
                "candidate_packaging_support_score": 0.0, "avg_packaging_quality_score": 0.0,
                "packaging_confidence_adjustment": 0.0,
                "packaging_aware_candidate_confidence": round(orig, 4),
                "status_impact": "unchanged", "downstream_effect": "none",
                "confidence_rationale": f"Candidate {ck}: no packaging events linked."}

    pkg_scores = [float(e.get("packaging_quality_score", 0.0) or 0.0) for e in ce]
    avg_pkg = sum(pkg_scores) / len(pkg_scores)
    top_pkg = max(pkg_scores)

    # Formula
    support_score = _clamp(0.60 * avg_pkg + 0.40 * top_pkg)

    # Confidence adjustment
    adjustment = 0.0
    if support_score >= 0.70:
        adjustment = round(config.packaging_adjustment_max_boost * support_score, 4)
    elif support_score < 0.40:
        adjustment = round(-config.packaging_adjustment_max_penalty * (1.0 - support_score), 4)

    new_conf = _clamp(orig + adjustment)
    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_poor_clip_packaging"
    else:
        status_impact, downstream = "unchanged", "none"

    rationale_parts = [
        f"Candidate {ck}: {len(ce)} clip(s), avg_pkg={avg_pkg:.3f}, top_pkg={top_pkg:.3f}, "
        f"support_score={support_score:.3f}",
    ]
    if adjustment > 0: rationale_parts.append(f"Boost +{adjustment:.4f} for well-packaged clips")
    elif adjustment < 0: rationale_parts.append(f"Penalty {adjustment:.4f} for poor packaging")
    else: rationale_parts.append("Neutral packaging support")
    rationale_parts.append(f"Confidence: {orig:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "event_type_aware_candidate_confidence_before_packaging": round(orig, 4),
        "candidate_packaging_support_score": round(support_score, 4),
        "avg_packaging_quality_score": round(avg_pkg, 4),
        "packaging_confidence_adjustment": adjustment,
        "packaging_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
                        "event_type_aware_candidate_confidence_before_packaging": round(conf, 4),
                        "candidate_packaging_support_score": 0.0, "avg_packaging_quality_score": 0.0,
                        "packaging_confidence_adjustment": 0.0, "packaging_aware_candidate_confidence": round(conf, 4),
                        "status_impact": "unchanged", "downstream_effect": "none",
                        "confidence_rationale": f"Candidate {k}: packaging disabled."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_high_packaging_quality": 0,
            "boosted": 0, "unchanged": len(results), "penalized": 0},
            "config_used": {"packaging_affects_candidate_confidence": False},
            "blockers": [{"reason": "packaging_disabled"}]}

def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
                        "event_type_aware_candidate_confidence_before_packaging": round(conf, 4),
                        "candidate_packaging_support_score": 0.0, "avg_packaging_quality_score": 0.0,
                        "packaging_confidence_adjustment": 0.0, "packaging_aware_candidate_confidence": round(conf, 4),
                        "status_impact": "unchanged", "downstream_effect": "none",
                        "confidence_rationale": f"Candidate {k}: no packaging data."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_high_packaging_quality": 0,
            "boosted": 0, "unchanged": len(results), "penalized": 0},
            "config_used": {"packaging_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_packaging_events"}]}


def _extract_conf(c):
    for k in ("packaging_aware_candidate_confidence", "event_type_aware_candidate_confidence",
              "play_state_aware_candidate_confidence", "scoreboard_aware_candidate_confidence",
              "broadcast_payoff_aware_candidate_confidence", "terminal_outcome_aware_candidate_confidence",
              "decisive_aware_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0

def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
