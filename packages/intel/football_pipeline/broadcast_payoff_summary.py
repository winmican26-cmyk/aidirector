"""
Broadcast Payoff Summary — Batch FI-7

Aggregates per-event broadcast payoff confirmation into candidate-level support
with 4 hard rules for confidence adjustment.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_broadcast_payoff_inference(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("broadcast_payoff_confirmation_score", 0.0), reverse=True)
    top_events = [{"event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
                    "broadcast_payoff_confirmation_score": ev.get("broadcast_payoff_confirmation_score", 0.0),
                    "broadcast_payoff_confirmation_label": ev.get("broadcast_payoff_confirmation_label", ""),
                    "status_impact": ev.get("status_impact", "")} for ev in sorted_events[:10]]
    return {"total_events": summary.get("total_events", len(events)),
        "strong_broadcast_payoff_confirmation_count": summary.get("strong_broadcast_payoff_confirmation_count", 0),
        "moderate_broadcast_payoff_confirmation_count": summary.get("moderate_broadcast_payoff_confirmation_count", 0),
        "weak_broadcast_payoff_confirmation_count": summary.get("weak_broadcast_payoff_confirmation_count", 0),
        "possible_hidden_payoff_without_clear_broadcast_support_count": summary.get("possible_hidden_payoff_without_clear_broadcast_support_count", 0),
        "no_meaningful_broadcast_confirmation_count": summary.get("no_meaningful_broadcast_confirmation_count", 0),
        "avg_broadcast_payoff_confirmation_score": summary.get("avg_broadcast_payoff_confirmation_score", 0.0),
        "max_broadcast_payoff_confirmation_score": summary.get("max_broadcast_payoff_confirmation_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", [])}


def summarize_candidate_broadcast_payoff_support(
    candidates: list[dict[str, Any]],
    broadcast_payoff_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.broadcast_payoff_affects_candidate_confidence:
        return _disabled_result(candidates)
    bp_events = broadcast_payoff_summary.get("events", [])
    if not bp_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in bp_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in bp_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(bp_events)
        results.append(_compute_candidate_bp(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support = sum(1 for r in results if r.get("strong_broadcast_payoff_confirmation_count", 0) > 0)

    return {"candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_strong_broadcast_payoff_support": clear_support,
                     "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"broadcast_payoff_affects_candidate_confidence": config.broadcast_payoff_affects_candidate_confidence,
            "broadcast_payoff_adjustment_max_boost": config.broadcast_payoff_adjustment_max_boost,
            "broadcast_payoff_adjustment_max_penalty": config.broadcast_payoff_adjustment_max_penalty},
        "blockers": []}


def _compute_candidate_bp(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
            "terminal_outcome_aware_candidate_confidence_before_broadcast_payoff": round(orig, 4),
            "candidate_broadcast_payoff_support_score": 0.0,
            "strong_broadcast_payoff_confirmation_count": 0, "moderate_broadcast_payoff_confirmation_count": 0,
            "weak_broadcast_payoff_confirmation_count": 0,
            "possible_hidden_payoff_without_clear_broadcast_support_count": 0,
            "no_meaningful_broadcast_confirmation_count": 0,
            "dominant_broadcast_payoff_label": "no_meaningful_broadcast_confirmation",
            "broadcast_payoff_confidence_adjustment": 0.0,
            "broadcast_payoff_aware_candidate_confidence": round(orig, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {ck}: no broadcast payoff events linked. Confidence unchanged."}

    bp_scores = [float(e.get("broadcast_payoff_confirmation_score", 0.0) or 0.0) for e in ce]
    avg_bp = sum(bp_scores) / len(bp_scores)
    top_bp = max(bp_scores)

    strong_c = sum(1 for e in ce if e.get("broadcast_payoff_confirmation_label") == "strong_broadcast_payoff_confirmation")
    moderate_c = sum(1 for e in ce if e.get("broadcast_payoff_confirmation_label") == "moderate_broadcast_payoff_confirmation")
    weak_c = sum(1 for e in ce if e.get("broadcast_payoff_confirmation_label") == "weak_broadcast_payoff_confirmation")
    hidden_c = sum(1 for e in ce if e.get("broadcast_payoff_confirmation_label") == "possible_hidden_payoff_without_clear_broadcast_support")
    none_c = sum(1 for e in ce if e.get("broadcast_payoff_confirmation_label") == "no_meaningful_broadcast_confirmation")
    total = len(ce)

    label_counts = {"strong_broadcast_payoff_confirmation": strong_c, "moderate_broadcast_payoff_confirmation": moderate_c,
                     "weak_broadcast_payoff_confirmation": weak_c,
                     "possible_hidden_payoff_without_clear_broadcast_support": hidden_c,
                     "no_meaningful_broadcast_confirmation": none_c}
    dominant_label = max(label_counts, key=label_counts.get)

    # Formula
    positive_labels = {"strong_broadcast_payoff_confirmation", "moderate_broadcast_payoff_confirmation",
                        "weak_broadcast_payoff_confirmation"}
    strong_ratio = strong_c / total
    moderate_ratio = moderate_c / total
    terminal_alignment_ratio = avg_bp  # proxy for FI-6 alignment
    aftermath_consistency_ratio = (strong_c + moderate_c + weak_c) / total

    support_score = _clamp(
        0.30 * avg_bp + 0.25 * top_bp + 0.20 * strong_ratio + 0.10 * moderate_ratio +
        0.10 * terminal_alignment_ratio + 0.05 * aftermath_consistency_ratio)

    # Adjustment with hard rules
    adjustment = 0.0
    to_events = ce  # candidate events from terminal outcome context

    # Hard Rule 1: >50% none/hidden → penalty
    if (none_c + hidden_c) > total * 0.5:
        penalty = config.broadcast_payoff_adjustment_max_penalty * (1.0 - support_score)
        adjustment = round(-penalty, 4)
    # Hard Rule 2: strong confirmation + strong FI-6 → boost
    elif strong_c >= 1 and support_score >= 0.50:
        adjustment = round(config.broadcast_payoff_adjustment_max_boost * support_score, 4)
    # Hard Rule 3: strong FI-4/5/6 but weak FI-7 → demote
    elif support_score < 0.35 and avg_bp < 0.30:
        adjustment = round(-config.broadcast_payoff_adjustment_max_penalty * 0.6, 4)
    elif support_score >= 0.55:
        adjustment = round(config.broadcast_payoff_adjustment_max_boost * support_score * 0.7, 4)
    # Hard Rule 4: mostly shot/scramble but no replay/reaction → extra penalty
    elif (none_c + weak_c) > total * 0.5 and support_score < 0.40:
        adjustment = round(-config.broadcast_payoff_adjustment_max_penalty * 0.8, 4)

    new_conf = _clamp(orig + adjustment)

    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_weak_broadcast_confirmation"
    else:
        status_impact, downstream = "unchanged", "none"

    parts = [
        f"Candidate {ck}: {total} event(s), avg_bp={avg_bp:.3f}, top_bp={top_bp:.3f}, "
        f"strong={strong_c}, moderate={moderate_c}, weak={weak_c}, hidden={hidden_c}, none={none_c}",
        f"candidate_broadcast_payoff_support_score={support_score:.3f}, dominant_label={dominant_label}",
    ]
    if adjustment > 0: parts.append(f"Boost +{adjustment:.4f} due to strong broadcast payoff confirmation")
    elif adjustment < 0: parts.append(f"Penalty {adjustment:.4f} due to weak broadcast payoff confirmation")
    else: parts.append("No confidence adjustment — broadcast payoff support is neutral")
    parts.append(f"Confidence: {orig:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "terminal_outcome_aware_candidate_confidence_before_broadcast_payoff": round(orig, 4),
        "candidate_broadcast_payoff_support_score": round(support_score, 4),
        "strong_broadcast_payoff_confirmation_count": strong_c,
        "moderate_broadcast_payoff_confirmation_count": moderate_c,
        "weak_broadcast_payoff_confirmation_count": weak_c,
        "possible_hidden_payoff_without_clear_broadcast_support_count": hidden_c,
        "no_meaningful_broadcast_confirmation_count": none_c,
        "dominant_broadcast_payoff_label": dominant_label,
        "broadcast_payoff_confidence_adjustment": adjustment,
        "broadcast_payoff_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "terminal_outcome_aware_candidate_confidence_before_broadcast_payoff": round(conf, 4),
            "candidate_broadcast_payoff_support_score": 0.0,
            "strong_broadcast_payoff_confirmation_count": 0, "moderate_broadcast_payoff_confirmation_count": 0,
            "weak_broadcast_payoff_confirmation_count": 0,
            "possible_hidden_payoff_without_clear_broadcast_support_count": 0,
            "no_meaningful_broadcast_confirmation_count": 0,
            "dominant_broadcast_payoff_label": "no_meaningful_broadcast_confirmation",
            "broadcast_payoff_confidence_adjustment": 0.0,
            "broadcast_payoff_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: broadcast payoff confirmation disabled. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_strong_broadcast_payoff_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"broadcast_payoff_affects_candidate_confidence": False},
            "blockers": [{"reason": "broadcast_payoff_confirmation_disabled"}]}


def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "terminal_outcome_aware_candidate_confidence_before_broadcast_payoff": round(conf, 4),
            "candidate_broadcast_payoff_support_score": 0.0,
            "strong_broadcast_payoff_confirmation_count": 0, "moderate_broadcast_payoff_confirmation_count": 0,
            "weak_broadcast_payoff_confirmation_count": 0,
            "possible_hidden_payoff_without_clear_broadcast_support_count": 0,
            "no_meaningful_broadcast_confirmation_count": 0,
            "dominant_broadcast_payoff_label": "no_meaningful_broadcast_confirmation",
            "broadcast_payoff_confidence_adjustment": 0.0,
            "broadcast_payoff_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: no broadcast payoff data. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_strong_broadcast_payoff_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"broadcast_payoff_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_broadcast_payoff_events_to_aggregate"}]}


def _extract_conf(c):
    for k in ("broadcast_payoff_aware_candidate_confidence", "terminal_outcome_aware_candidate_confidence",
              "decisive_aware_candidate_confidence", "attacking_aware_candidate_confidence",
              "key_moment_aware_candidate_confidence", "ball_aware_refined_candidate_confidence",
              "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
