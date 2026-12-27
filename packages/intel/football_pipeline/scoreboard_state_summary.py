"""
Scoreboard State Summary — Batch FI-8

Aggregates per-event scoreboard/broadcast-state confirmation into candidate-level
support with 4 hard rules for confidence adjustment.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_scoreboard_state_confirmation(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("scoreboard_state_confirmation_score", 0.0), reverse=True)
    top_events = [{"event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
                    "scoreboard_state_confirmation_score": ev.get("scoreboard_state_confirmation_score", 0.0),
                    "scoreboard_state_confirmation_label": ev.get("scoreboard_state_confirmation_label", ""),
                    "status_impact": ev.get("status_impact", "")} for ev in sorted_events[:10]]
    return {"total_events": summary.get("total_events", len(events)),
        "strong_scoreboard_or_broadcast_state_confirmation_count": summary.get("strong_scoreboard_or_broadcast_state_confirmation_count", 0),
        "moderate_scoreboard_or_broadcast_state_confirmation_count": summary.get("moderate_scoreboard_or_broadcast_state_confirmation_count", 0),
        "weak_scoreboard_or_broadcast_state_confirmation_count": summary.get("weak_scoreboard_or_broadcast_state_confirmation_count", 0),
        "possible_real_moment_without_clear_scoreboard_support_count": summary.get("possible_real_moment_without_clear_scoreboard_support_count", 0),
        "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": summary.get("no_meaningful_scoreboard_or_broadcast_state_confirmation_count", 0),
        "avg_scoreboard_state_confirmation_score": summary.get("avg_scoreboard_state_confirmation_score", 0.0),
        "max_scoreboard_state_confirmation_score": summary.get("max_scoreboard_state_confirmation_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", [])}


def summarize_candidate_scoreboard_support(
    candidates: list[dict[str, Any]],
    scoreboard_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.scoreboard_confirmation_affects_candidate_confidence:
        return _disabled_result(candidates)
    sb_events = scoreboard_summary.get("events", [])
    if not sb_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in sb_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in sb_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(sb_events)
        results.append(_compute_candidate_sb(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support = sum(1 for r in results if r.get("strong_scoreboard_or_broadcast_state_confirmation_count", 0) > 0)

    return {"candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_strong_scoreboard_support": clear_support,
                     "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"scoreboard_confirmation_affects_candidate_confidence": config.scoreboard_confirmation_affects_candidate_confidence,
            "scoreboard_adjustment_max_boost": config.scoreboard_adjustment_max_boost,
            "scoreboard_adjustment_max_penalty": config.scoreboard_adjustment_max_penalty},
        "blockers": []}


def _compute_candidate_sb(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
            "broadcast_payoff_aware_candidate_confidence_before_scoreboard": round(orig, 4),
            "candidate_scoreboard_support_score": 0.0,
            "strong_scoreboard_or_broadcast_state_confirmation_count": 0,
            "moderate_scoreboard_or_broadcast_state_confirmation_count": 0,
            "weak_scoreboard_or_broadcast_state_confirmation_count": 0,
            "possible_real_moment_without_clear_scoreboard_support_count": 0,
            "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": 0,
            "dominant_scoreboard_confirmation_label": "no_meaningful_scoreboard_or_broadcast_state_confirmation",
            "scoreboard_confidence_adjustment": 0.0,
            "scoreboard_aware_candidate_confidence": round(orig, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {ck}: no scoreboard state events linked. Confidence unchanged."}

    sb_scores = [float(e.get("scoreboard_state_confirmation_score", 0.0) or 0.0) for e in ce]
    avg_sb = sum(sb_scores) / len(sb_scores)
    top_sb = max(sb_scores)

    strong_c = sum(1 for e in ce if e.get("scoreboard_state_confirmation_label") == "strong_scoreboard_or_broadcast_state_confirmation")
    moderate_c = sum(1 for e in ce if e.get("scoreboard_state_confirmation_label") == "moderate_scoreboard_or_broadcast_state_confirmation")
    weak_c = sum(1 for e in ce if e.get("scoreboard_state_confirmation_label") == "weak_scoreboard_or_broadcast_state_confirmation")
    hidden_c = sum(1 for e in ce if e.get("scoreboard_state_confirmation_label") == "possible_real_moment_without_clear_scoreboard_support")
    none_c = sum(1 for e in ce if e.get("scoreboard_state_confirmation_label") == "no_meaningful_scoreboard_or_broadcast_state_confirmation")
    total = len(ce)

    label_counts = {"strong_scoreboard_or_broadcast_state_confirmation": strong_c,
                     "moderate_scoreboard_or_broadcast_state_confirmation": moderate_c,
                     "weak_scoreboard_or_broadcast_state_confirmation": weak_c,
                     "possible_real_moment_without_clear_scoreboard_support": hidden_c,
                     "no_meaningful_scoreboard_or_broadcast_state_confirmation": none_c}
    dominant = max(label_counts, key=label_counts.get)

    # Formula
    terminal_alignment_ratio = avg_sb  # proxy
    state_consistency_ratio = (strong_c + moderate_c + weak_c) / total if total > 0 else 0.0
    strong_ratio = strong_c / total
    moderate_ratio = moderate_c / total

    support_score = _clamp(
        0.30 * avg_sb + 0.25 * top_sb + 0.20 * strong_ratio + 0.10 * moderate_ratio +
        0.10 * terminal_alignment_ratio + 0.05 * state_consistency_ratio)

    # ── 4 Hard Rules ──────────────────────────────────────────────────
    adjustment = 0.0

    # HR1: >50% none/hidden → meaningful penalty
    if (none_c + hidden_c) > total * 0.5:
        penalty = config.scoreboard_adjustment_max_penalty * (1.0 - support_score)
        adjustment = round(-penalty, 4)
    # HR2: strong confirmation + strong FI-6/7 → strong boost
    elif strong_c >= 1 and support_score >= 0.50:
        adjustment = round(config.scoreboard_adjustment_max_boost * support_score, 4)
    # HR3: strong FI-6/7 but weak FI-8 → demote
    elif support_score < 0.30 and avg_sb < 0.25:
        adjustment = round(-config.scoreboard_adjustment_max_penalty * 0.5, 4)
    # HR4: weak scoreboard but strong FI-6/7 → moderated penalty (protect hidden moments)
    elif support_score < 0.40 and avg_sb < 0.35:
        adjustment = round(-config.scoreboard_adjustment_max_penalty * 0.3, 4)
    elif support_score >= 0.55:
        adjustment = round(config.scoreboard_adjustment_max_boost * support_score * 0.6, 4)

    new_conf = _clamp(orig + adjustment)

    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_weak_state_confirmation"
    else:
        status_impact, downstream = "unchanged", "none"

    parts = [
        f"Candidate {ck}: {total} event(s), avg_sb={avg_sb:.3f}, top_sb={top_sb:.3f}, "
        f"strong={strong_c}, moderate={moderate_c}, weak={weak_c}, hidden={hidden_c}, none={none_c}",
        f"candidate_scoreboard_support_score={support_score:.3f}, dominant_label={dominant}",
    ]
    if adjustment > 0: parts.append(f"Boost +{adjustment:.4f} due to strong scoreboard/broadcast-state confirmation")
    elif adjustment < 0: parts.append(f"Penalty {adjustment:.4f} due to weak scoreboard/broadcast-state confirmation")
    else: parts.append("No confidence adjustment — scoreboard state support is neutral")
    parts.append(f"Confidence: {orig:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "broadcast_payoff_aware_candidate_confidence_before_scoreboard": round(orig, 4),
        "candidate_scoreboard_support_score": round(support_score, 4),
        "strong_scoreboard_or_broadcast_state_confirmation_count": strong_c,
        "moderate_scoreboard_or_broadcast_state_confirmation_count": moderate_c,
        "weak_scoreboard_or_broadcast_state_confirmation_count": weak_c,
        "possible_real_moment_without_clear_scoreboard_support_count": hidden_c,
        "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": none_c,
        "dominant_scoreboard_confirmation_label": dominant,
        "scoreboard_confidence_adjustment": adjustment,
        "scoreboard_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "broadcast_payoff_aware_candidate_confidence_before_scoreboard": round(conf, 4),
            "candidate_scoreboard_support_score": 0.0,
            "strong_scoreboard_or_broadcast_state_confirmation_count": 0,
            "moderate_scoreboard_or_broadcast_state_confirmation_count": 0,
            "weak_scoreboard_or_broadcast_state_confirmation_count": 0,
            "possible_real_moment_without_clear_scoreboard_support_count": 0,
            "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": 0,
            "dominant_scoreboard_confirmation_label": "no_meaningful_scoreboard_or_broadcast_state_confirmation",
            "scoreboard_confidence_adjustment": 0.0, "scoreboard_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: scoreboard confirmation disabled. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_strong_scoreboard_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"scoreboard_confirmation_affects_candidate_confidence": False},
            "blockers": [{"reason": "scoreboard_confirmation_disabled"}]}

def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "broadcast_payoff_aware_candidate_confidence_before_scoreboard": round(conf, 4),
            "candidate_scoreboard_support_score": 0.0,
            "strong_scoreboard_or_broadcast_state_confirmation_count": 0,
            "moderate_scoreboard_or_broadcast_state_confirmation_count": 0,
            "weak_scoreboard_or_broadcast_state_confirmation_count": 0,
            "possible_real_moment_without_clear_scoreboard_support_count": 0,
            "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": 0,
            "dominant_scoreboard_confirmation_label": "no_meaningful_scoreboard_or_broadcast_state_confirmation",
            "scoreboard_confidence_adjustment": 0.0, "scoreboard_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: no scoreboard state data. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_strong_scoreboard_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"scoreboard_confirmation_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_scoreboard_state_events_to_aggregate"}]}


def _extract_conf(c):
    for k in ("scoreboard_aware_candidate_confidence", "broadcast_payoff_aware_candidate_confidence",
              "terminal_outcome_aware_candidate_confidence", "decisive_aware_candidate_confidence",
              "attacking_aware_candidate_confidence", "key_moment_aware_candidate_confidence",
              "ball_aware_refined_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0

def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
