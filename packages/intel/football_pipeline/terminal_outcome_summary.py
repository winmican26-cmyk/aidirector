"""
Terminal Outcome Summary — Batch FI-6

Aggregates per-event terminal outcome typing into:
1. Event-level summary stats
2. Candidate-level terminal outcome support with hard rules
3. Candidate confidence adjustment
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_terminal_outcome_inference(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("terminal_outcome_score", 0.0), reverse=True)
    top_events = []
    for ev in sorted_events[:10]:
        top_events.append({
            "event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
            "terminal_outcome_score": ev.get("terminal_outcome_score", 0.0),
            "terminal_outcome_label": ev.get("terminal_outcome_label", ""),
            "status_impact": ev.get("status_impact", ""),
        })
    return {
        "total_events": summary.get("total_events", len(events)),
        "likely_shot_like_action_count": summary.get("likely_shot_like_action_count", 0),
        "likely_cross_like_delivery_count": summary.get("likely_cross_like_delivery_count", 0),
        "likely_cutback_or_final_pass_count": summary.get("likely_cutback_or_final_pass_count", 0),
        "likely_scramble_or_loose_box_resolution_count": summary.get("likely_scramble_or_loose_box_resolution_count", 0),
        "likely_clearance_or_deflection_count": summary.get("likely_clearance_or_deflection_count", 0),
        "unresolved_or_ambiguous_count": summary.get("unresolved_or_ambiguous_count", 0),
        "avg_terminal_outcome_score": summary.get("avg_terminal_outcome_score", 0.0),
        "max_terminal_outcome_score": summary.get("max_terminal_outcome_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", []),
    }


def summarize_candidate_terminal_outcome_support(
    candidates: list[dict[str, Any]],
    terminal_outcome_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.terminal_outcome_affects_candidate_confidence:
        return _disabled_result(candidates)
    to_events = terminal_outcome_summary.get("events", [])
    if not to_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in to_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in to_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(to_events)
        results.append(_compute_candidate_to(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support = sum(1 for r in results if r.get("likely_shot_like_count", 0) > 0 or r.get("likely_cutback_or_final_pass_count", 0) > 0)

    return {
        "candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_clear_terminal_support": clear_support,
                     "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {
            "terminal_outcome_affects_candidate_confidence": config.terminal_outcome_affects_candidate_confidence,
            "terminal_outcome_adjustment_max_boost": config.terminal_outcome_adjustment_max_boost,
            "terminal_outcome_adjustment_max_penalty": config.terminal_outcome_adjustment_max_penalty,
        },
        "blockers": [],
    }


def _compute_candidate_to(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig_conf = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
                "ball_aware_refined_candidate_confidence_before_terminal_outcome": round(orig_conf, 4),
                "candidate_terminal_outcome_support_score": 0.0,
                "likely_shot_like_count": 0, "likely_cross_like_count": 0,
                "likely_cutback_or_final_pass_count": 0,
                "likely_scramble_or_loose_box_resolution_count": 0,
                "likely_clearance_or_deflection_count": 0, "unresolved_or_ambiguous_count": 0,
                "dominant_terminal_outcome_label": "unresolved_or_ambiguous",
                "terminal_outcome_confidence_adjustment": 0.0,
                "terminal_outcome_aware_candidate_confidence": round(orig_conf, 4),
                "status_impact": "unchanged", "downstream_effect": "none",
                "confidence_rationale": f"Candidate {ck}: no terminal outcome events linked. Confidence unchanged."}

    to_scores = [float(e.get("terminal_outcome_score", 0.0) or 0.0) for e in ce]
    avg_to = sum(to_scores) / len(to_scores)
    top_to = max(to_scores)

    shot_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "likely_shot_like_action")
    cross_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "likely_cross_like_delivery")
    cutback_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "likely_cutback_or_final_pass")
    scramble_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "likely_scramble_or_loose_box_resolution")
    clearance_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "likely_clearance_or_deflection")
    unresolved_c = sum(1 for e in ce if e.get("terminal_outcome_label") == "unresolved_or_ambiguous")
    total = len(ce)

    # Dominant label
    label_counts = {"likely_shot_like_action": shot_c, "likely_cross_like_delivery": cross_c,
                     "likely_cutback_or_final_pass": cutback_c,
                     "likely_scramble_or_loose_box_resolution": scramble_c,
                     "likely_clearance_or_deflection": clearance_c,
                     "unresolved_or_ambiguous": unresolved_c}
    dominant_label = max(label_counts, key=label_counts.get)

    # Formula
    positive_labels = {"likely_shot_like_action", "likely_cross_like_delivery",
                        "likely_cutback_or_final_pass", "likely_scramble_or_loose_box_resolution"}
    strong_positive_ratio = sum(1 for e in ce if e.get("terminal_outcome_label") in positive_labels) / total
    non_clearance_ratio = (shot_c + cross_c + cutback_c + scramble_c + unresolved_c) / total

    # Dominant outcome consistency: how concentrated is the dominant label?
    dominant_consistency = label_counts[dominant_label] / total if total > 0 else 0.0

    # Decisive alignment ratio (using FI-5 alignment proxy)
    decisive_alignment_ratio = avg_to  # terminal_outcome_score captures FI-5 alignment

    support_score = _clamp(
        0.30 * avg_to + 0.25 * top_to + 0.15 * strong_positive_ratio +
        0.15 * dominant_consistency + 0.10 * non_clearance_ratio + 0.05 * decisive_alignment_ratio
    )

    # Adjustment
    adjustment = 0.0
    if support_score >= 0.60:
        # Hard Rule 2: strong positive outcomes with consistency → strong boost
        if shot_c >= 1 or (strong_positive_ratio >= 0.5 and dominant_consistency >= 0.4):
            adjustment = round(config.terminal_outcome_adjustment_max_boost * support_score, 4)
        else:
            adjustment = round(config.terminal_outcome_adjustment_max_boost * support_score * 0.7, 4)
    elif support_score < 0.40:
        penalty = config.terminal_outcome_adjustment_max_penalty * (1.0 - support_score)
        # Hard Rule 1: >50% clearance/unresolved → extra penalty
        if (clearance_c + unresolved_c) > total * 0.5:
            penalty *= 1.3
        adjustment = round(-penalty, 4)

    # Hard Rule 3: strong attack support but mostly unresolved → demote
    if unresolved_c > total * 0.6 and adjustment >= 0:
        adjustment = round(-config.terminal_outcome_adjustment_max_penalty * 0.5, 4)

    new_conf = _clamp(orig_conf + adjustment)

    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_lack_of_terminal_resolution"
    else:
        status_impact, downstream = "unchanged", "none"

    rationale_parts = [
        f"Candidate {ck}: {total} event(s), avg_to={avg_to:.3f}, top_to={top_to:.3f}, "
        f"shot={shot_c}, cross={cross_c}, cutback={cutback_c}, scramble={scramble_c}, "
        f"clearance={clearance_c}, unresolved={unresolved_c}",
        f"candidate_terminal_outcome_support_score={support_score:.3f}, dominant_label={dominant_label}",
    ]
    if adjustment > 0:
        rationale_parts.append(f"Boost +{adjustment:.4f} due to strong terminal outcome support")
    elif adjustment < 0:
        rationale_parts.append(f"Penalty {adjustment:.4f} due to weak terminal outcome support")
    else:
        rationale_parts.append("No confidence adjustment — terminal outcome support is neutral")
    rationale_parts.append(f"Confidence: {orig_conf:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "ball_aware_refined_candidate_confidence_before_terminal_outcome": round(orig_conf, 4),
        "candidate_terminal_outcome_support_score": round(support_score, 4),
        "likely_shot_like_count": shot_c, "likely_cross_like_count": cross_c,
        "likely_cutback_or_final_pass_count": cutback_c,
        "likely_scramble_or_loose_box_resolution_count": scramble_c,
        "likely_clearance_or_deflection_count": clearance_c,
        "unresolved_or_ambiguous_count": unresolved_c,
        "dominant_terminal_outcome_label": dominant_label,
        "terminal_outcome_confidence_adjustment": adjustment,
        "terminal_outcome_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(rationale_parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({
            "representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "ball_aware_refined_candidate_confidence_before_terminal_outcome": round(conf, 4),
            "candidate_terminal_outcome_support_score": 0.0,
            "likely_shot_like_count": 0, "likely_cross_like_count": 0,
            "likely_cutback_or_final_pass_count": 0,
            "likely_scramble_or_loose_box_resolution_count": 0,
            "likely_clearance_or_deflection_count": 0, "unresolved_or_ambiguous_count": 0,
            "dominant_terminal_outcome_label": "unresolved_or_ambiguous",
            "terminal_outcome_confidence_adjustment": 0.0,
            "terminal_outcome_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: terminal outcome typing disabled. Confidence unchanged.",
        })
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_clear_terminal_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"terminal_outcome_affects_candidate_confidence": False},
            "blockers": [{"reason": "terminal_outcome_typing_disabled"}]}


def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({
            "representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "ball_aware_refined_candidate_confidence_before_terminal_outcome": round(conf, 4),
            "candidate_terminal_outcome_support_score": 0.0,
            "likely_shot_like_count": 0, "likely_cross_like_count": 0,
            "likely_cutback_or_final_pass_count": 0,
            "likely_scramble_or_loose_box_resolution_count": 0,
            "likely_clearance_or_deflection_count": 0, "unresolved_or_ambiguous_count": 0,
            "dominant_terminal_outcome_label": "unresolved_or_ambiguous",
            "terminal_outcome_confidence_adjustment": 0.0,
            "terminal_outcome_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: no terminal outcome data. Confidence unchanged.",
        })
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_clear_terminal_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"terminal_outcome_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_terminal_outcome_events_to_aggregate"}]}


def _extract_conf(c):
    for k in ("terminal_outcome_aware_candidate_confidence", "decisive_aware_candidate_confidence",
              "attacking_aware_candidate_confidence", "key_moment_aware_candidate_confidence",
              "ball_aware_refined_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0


def _clamp(value, lo=0.0, hi=1.0): return max(lo, min(hi, value))
