"""
Event Typing Summary — Batch FI-11

Aggregates per-event football action type inference into candidate-level
support with 5 hard rules for confidence adjustment.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_event_type_inference(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("event_type_score", 0.0), reverse=True)
    top_events = [{"event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
                    "event_type_score": ev.get("event_type_score", 0.0),
                    "event_type_label": ev.get("event_type_label", ""),
                    "status_impact": ev.get("status_impact", "")} for ev in sorted_events[:10]]
    return {"total_events": summary.get("total_events", len(events)),
        "likely_shot_like_action_count": summary.get("likely_shot_like_action_count", 0),
        "likely_cross_like_delivery_count": summary.get("likely_cross_like_delivery_count", 0),
        "likely_cutback_or_final_pass_count": summary.get("likely_cutback_or_final_pass_count", 0),
        "likely_dribble_breakthrough_count": summary.get("likely_dribble_breakthrough_count", 0),
        "likely_scramble_box_action_count": summary.get("likely_scramble_box_action_count", 0),
        "likely_save_like_aftermath_count": summary.get("likely_save_like_aftermath_count", 0),
        "likely_clearance_or_reset_touch_count": summary.get("likely_clearance_or_reset_touch_count", 0),
        "unresolved_or_ambiguous_action_count": summary.get("unresolved_or_ambiguous_action_count", 0),
        "avg_event_type_score": summary.get("avg_event_type_score", 0.0),
        "max_event_type_score": summary.get("max_event_type_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", [])}


def summarize_candidate_event_type_support(
    candidates: list[dict[str, Any]],
    event_type_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.event_typing_affects_candidate_confidence:
        return _disabled_result(candidates)
    et_events = event_type_summary.get("events", [])
    if not et_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in et_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in et_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(et_events)
        results.append(_compute_candidate_et(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support = sum(1 for r in results if r.get("likely_shot_like_action_count", 0) > 0 or
                         r.get("likely_cutback_or_final_pass_count", 0) > 0)

    return {"candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_positive_event_type_support": clear_support,
                     "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"event_typing_affects_candidate_confidence": config.event_typing_affects_candidate_confidence,
            "event_type_adjustment_max_boost": config.event_type_adjustment_max_boost,
            "event_type_adjustment_max_penalty": config.event_type_adjustment_max_penalty},
        "blockers": []}


def _compute_candidate_et(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
            "play_state_aware_candidate_confidence_before_event_type": round(orig, 4),
            "candidate_event_type_support_score": 0.0,
            "dominant_candidate_event_type_label": "unresolved_or_ambiguous_action",
            "likely_shot_like_action_count": 0, "likely_cross_like_delivery_count": 0,
            "likely_cutback_or_final_pass_count": 0, "likely_dribble_breakthrough_count": 0,
            "likely_scramble_box_action_count": 0, "likely_save_like_aftermath_count": 0,
            "likely_clearance_or_reset_touch_count": 0, "unresolved_or_ambiguous_action_count": 0,
            "type_consistency_ratio": 0.0, "highlight_positive_type_ratio": 0.0,
            "event_type_confidence_adjustment": 0.0,
            "event_type_aware_candidate_confidence": round(orig, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {ck}: no event type events linked. Confidence unchanged."}

    scores = [float(e.get("event_type_score", 0.0) or 0.0) for e in ce]
    avg_score = sum(scores) / len(scores)
    top_score = max(scores)

    label_counts = {}
    for label in ["likely_shot_like_action", "likely_cross_like_delivery", "likely_cutback_or_final_pass",
                   "likely_dribble_breakthrough", "likely_scramble_box_action", "likely_save_like_aftermath",
                   "likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"]:
        label_counts[label] = sum(1 for e in ce if e.get("event_type_label") == label)

    total = len(ce)
    dominant_label = max(label_counts, key=label_counts.get)

    highlight_positive_types = {"likely_shot_like_action", "likely_cross_like_delivery",
                                 "likely_cutback_or_final_pass", "likely_dribble_breakthrough",
                                 "likely_scramble_box_action", "likely_save_like_aftermath"}
    highlight_positive_ratio = sum(label_counts.get(l, 0) for l in highlight_positive_types) / total if total > 0 else 0.0

    # Type consistency: how concentrated is the dominant label?
    type_consistency = label_counts[dominant_label] / total if total > 0 else 0.0

    # Open-play compatibility ratio
    open_play_compatible = sum(label_counts.get(l, 0) for l in highlight_positive_types if l != "likely_save_like_aftermath") / total if total > 0 else 0.0

    # Aftermath confirmed positive ratio
    aftermath_positive = (label_counts.get("likely_shot_like_action", 0) + label_counts.get("likely_scramble_box_action", 0) +
                           label_counts.get("likely_save_like_aftermath", 0)) / total if total > 0 else 0.0

    # Formula
    support_score = _clamp(
        0.25 * avg_score + 0.20 * top_score + 0.20 * highlight_positive_ratio +
        0.15 * type_consistency + 0.10 * open_play_compatible + 0.10 * aftermath_positive)

    # ── 5 Hard Rules ──────────────────────────────────────────────────
    adjustment = 0.0

    # HR1: >50% clearance/unresolved → meaningful penalty
    clearance_unresolved = label_counts.get("likely_clearance_or_reset_touch", 0) + label_counts.get("unresolved_or_ambiguous_action", 0)
    if clearance_unresolved > total * 0.5:
        penalty = config.event_type_adjustment_max_penalty * (1.0 - support_score)
        adjustment = round(-penalty, 4)
    # HR2: strong shot-like + strong downstream → strong boost
    elif label_counts.get("likely_shot_like_action", 0) >= 1 and support_score >= 0.50:
        adjustment = round(config.event_type_adjustment_max_boost * support_score, 4)
    # HR3: dominated by dribble-breakthrough with decent open-play → positive
    elif label_counts.get("likely_dribble_breakthrough", 0) > total * 0.3:
        adjustment = round(config.event_type_adjustment_max_boost * support_score * 0.6, 4)
    # HR4: strong downstream but mostly clearance → demote
    elif support_score < 0.25 and clearance_unresolved > total * 0.3:
        adjustment = round(-config.event_type_adjustment_max_penalty * 0.7, 4)
    # HR5: mixed but meaningful positive diversity → moderated support
    elif highlight_positive_ratio > 0.30 and type_consistency > 0.15:
        adjustment = round(config.event_type_adjustment_max_boost * support_score * 0.4, 4)
    elif support_score >= 0.50:
        adjustment = round(config.event_type_adjustment_max_boost * support_score * 0.3, 4)

    new_conf = _clamp(orig + adjustment)

    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_low_value_event_types"
    else:
        status_impact, downstream = "unchanged", "none"

    parts = [
        f"Candidate {ck}: {total} event(s), avg_score={avg_score:.3f}, top_score={top_score:.3f}, "
        f"shot={label_counts.get('likely_shot_like_action', 0)}, "
        f"cross={label_counts.get('likely_cross_like_delivery', 0)}, "
        f"cutback={label_counts.get('likely_cutback_or_final_pass', 0)}, "
        f"dribble={label_counts.get('likely_dribble_breakthrough', 0)}, "
        f"scramble={label_counts.get('likely_scramble_box_action', 0)}, "
        f"save={label_counts.get('likely_save_like_aftermath', 0)}, "
        f"clearance={label_counts.get('likely_clearance_or_reset_touch', 0)}, "
        f"unresolved={label_counts.get('unresolved_or_ambiguous_action', 0)}",
        f"candidate_event_type_support_score={support_score:.3f}, dominant_label={dominant_label}",
    ]
    if adjustment > 0: parts.append(f"Boost +{adjustment:.4f} due to positive event type support")
    elif adjustment < 0: parts.append(f"Penalty {adjustment:.4f} due to low-value or ambiguous event types")
    else: parts.append("No confidence adjustment — event type support is neutral")
    parts.append(f"Confidence: {orig:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "play_state_aware_candidate_confidence_before_event_type": round(orig, 4),
        "candidate_event_type_support_score": round(support_score, 4),
        "dominant_candidate_event_type_label": dominant_label,
        "likely_shot_like_action_count": label_counts.get("likely_shot_like_action", 0),
        "likely_cross_like_delivery_count": label_counts.get("likely_cross_like_delivery", 0),
        "likely_cutback_or_final_pass_count": label_counts.get("likely_cutback_or_final_pass", 0),
        "likely_dribble_breakthrough_count": label_counts.get("likely_dribble_breakthrough", 0),
        "likely_scramble_box_action_count": label_counts.get("likely_scramble_box_action", 0),
        "likely_save_like_aftermath_count": label_counts.get("likely_save_like_aftermath", 0),
        "likely_clearance_or_reset_touch_count": label_counts.get("likely_clearance_or_reset_touch", 0),
        "unresolved_or_ambiguous_action_count": label_counts.get("unresolved_or_ambiguous_action", 0),
        "type_consistency_ratio": round(type_consistency, 4),
        "highlight_positive_type_ratio": round(highlight_positive_ratio, 4),
        "event_type_confidence_adjustment": adjustment,
        "event_type_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "play_state_aware_candidate_confidence_before_event_type": round(conf, 4),
            "candidate_event_type_support_score": 0.0,
            "dominant_candidate_event_type_label": "unresolved_or_ambiguous_action",
            "likely_shot_like_action_count": 0, "likely_cross_like_delivery_count": 0,
            "likely_cutback_or_final_pass_count": 0, "likely_dribble_breakthrough_count": 0,
            "likely_scramble_box_action_count": 0, "likely_save_like_aftermath_count": 0,
            "likely_clearance_or_reset_touch_count": 0, "unresolved_or_ambiguous_action_count": 0,
            "type_consistency_ratio": 0.0, "highlight_positive_type_ratio": 0.0,
            "event_type_confidence_adjustment": 0.0, "event_type_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: event typing disabled. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_positive_event_type_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"event_typing_affects_candidate_confidence": False},
            "blockers": [{"reason": "event_typing_inference_disabled"}]}

def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "play_state_aware_candidate_confidence_before_event_type": round(conf, 4),
            "candidate_event_type_support_score": 0.0,
            "dominant_candidate_event_type_label": "unresolved_or_ambiguous_action",
            "likely_shot_like_action_count": 0, "likely_cross_like_delivery_count": 0,
            "likely_cutback_or_final_pass_count": 0, "likely_dribble_breakthrough_count": 0,
            "likely_scramble_box_action_count": 0, "likely_save_like_aftermath_count": 0,
            "likely_clearance_or_reset_touch_count": 0, "unresolved_or_ambiguous_action_count": 0,
            "type_consistency_ratio": 0.0, "highlight_positive_type_ratio": 0.0,
            "event_type_confidence_adjustment": 0.0, "event_type_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: no event type data. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_positive_event_type_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"event_typing_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_event_type_events_to_aggregate"}]}


def _extract_conf(c):
    for k in ("event_type_aware_candidate_confidence", "play_state_aware_candidate_confidence",
              "scoreboard_aware_candidate_confidence", "broadcast_payoff_aware_candidate_confidence",
              "terminal_outcome_aware_candidate_confidence", "decisive_aware_candidate_confidence",
              "attacking_aware_candidate_confidence", "key_moment_aware_candidate_confidence",
              "ball_aware_refined_candidate_confidence", "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0

def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
