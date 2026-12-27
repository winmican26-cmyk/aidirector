"""
Play State Summary — Batch FI-9

Aggregates per-event play-state inference into candidate-level support
with 5 hard rules for confidence adjustment.
"""
from __future__ import annotations
from typing import Any
from .config import PipelineConfig


def summarize_play_state_inference(result: dict[str, Any]) -> dict[str, Any]:
    events = result.get("events", [])
    summary = result.get("summary", {})
    sorted_events = sorted(events, key=lambda e: e.get("play_state_score", 0.0), reverse=True)
    top_events = [{"event_id": ev.get("event_id", ""), "event_type": ev.get("event_type", ""),
                    "play_state_score": ev.get("play_state_score", 0.0),
                    "play_state_label": ev.get("play_state_label", ""),
                    "status_impact": ev.get("status_impact", "")} for ev in sorted_events[:10]]
    return {"total_events": summary.get("total_events", len(events)),
        "clear_open_play_attacking_sequence_count": summary.get("clear_open_play_attacking_sequence_count", 0),
        "transition_from_restart_into_open_play_count": summary.get("transition_from_restart_into_open_play_count", 0),
        "set_piece_or_restart_like_sequence_count": summary.get("set_piece_or_restart_like_sequence_count", 0),
        "stalled_or_reset_phase_count": summary.get("stalled_or_reset_phase_count", 0),
        "unclear_play_state_count": summary.get("unclear_play_state_count", 0),
        "avg_play_state_score": summary.get("avg_play_state_score", 0.0),
        "max_play_state_score": summary.get("max_play_state_score", 0.0),
        "boosted_count": summary.get("boosted", 0), "unchanged_count": summary.get("unchanged", 0),
        "ranked_lower_count": summary.get("ranked_lower", 0), "suppressed_count": summary.get("suppressed", 0),
        "top_events": top_events, "config_used": result.get("config_used", {}),
        "blockers": result.get("blockers", [])}


def summarize_candidate_play_state_support(
    candidates: list[dict[str, Any]],
    play_state_summary: dict[str, Any],
    *, config: PipelineConfig | None = None,
) -> dict[str, Any]:
    if config is None: config = PipelineConfig()
    if not config.play_state_affects_candidate_confidence:
        return _disabled_result(candidates)
    ps_events = play_state_summary.get("events", [])
    if not ps_events:
        return _no_evidence_result(candidates)

    has_linking = any(str(e.get("candidate_key", "")) for e in ps_events)
    results = []
    for candidate in candidates:
        ck = str(candidate.get("representative_candidate_key", ""))
        if has_linking:
            ce = [e for e in ps_events if str(e.get("candidate_key", "")) == ck]
        else:
            ce = list(ps_events)
        results.append(_compute_candidate_ps(candidate, ce, config))

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")
    clear_support = sum(1 for r in results if r.get("clear_open_play_attacking_sequence_count", 0) > 0)

    return {"candidates": results,
        "summary": {"total_candidates": len(results), "candidates_with_clear_open_play_support": clear_support,
                     "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"play_state_affects_candidate_confidence": config.play_state_affects_candidate_confidence,
            "play_state_adjustment_max_boost": config.play_state_adjustment_max_boost,
            "play_state_adjustment_max_penalty": config.play_state_adjustment_max_penalty},
        "blockers": []}


def _compute_candidate_ps(candidate: dict[str, Any], ce: list[dict[str, Any]], config: PipelineConfig) -> dict[str, Any]:
    ck = str(candidate.get("representative_candidate_key", ""))
    cl = str(candidate.get("representative_candidate_label", ck))
    orig = _extract_conf(candidate)

    if not ce:
        return {"representative_candidate_key": ck, "representative_candidate_label": cl,
            "scoreboard_aware_candidate_confidence_before_play_state": round(orig, 4),
            "candidate_play_state_support_score": 0.0,
            "clear_open_play_attacking_sequence_count": 0,
            "transition_from_restart_into_open_play_count": 0,
            "set_piece_or_restart_like_sequence_count": 0,
            "stalled_or_reset_phase_count": 0, "unclear_play_state_count": 0,
            "dominant_play_state_label": "unclear_play_state",
            "play_state_confidence_adjustment": 0.0,
            "play_state_aware_candidate_confidence": round(orig, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {ck}: no play-state events linked. Confidence unchanged."}

    ps_scores = [float(e.get("play_state_score", 0.0) or 0.0) for e in ce]
    avg_ps = sum(ps_scores) / len(ps_scores)
    top_ps = max(ps_scores)

    clear_c = sum(1 for e in ce if e.get("play_state_label") == "clear_open_play_attacking_sequence")
    transition_c = sum(1 for e in ce if e.get("play_state_label") == "transition_from_restart_into_open_play")
    restart_c = sum(1 for e in ce if e.get("play_state_label") == "set_piece_or_restart_like_sequence")
    stalled_c = sum(1 for e in ce if e.get("play_state_label") == "stalled_or_reset_phase")
    unclear_c = sum(1 for e in ce if e.get("play_state_label") == "unclear_play_state")
    total = len(ce)

    label_counts = {"clear_open_play_attacking_sequence": clear_c,
                     "transition_from_restart_into_open_play": transition_c,
                     "set_piece_or_restart_like_sequence": restart_c,
                     "stalled_or_reset_phase": stalled_c, "unclear_play_state": unclear_c}
    dominant = max(label_counts, key=label_counts.get)

    # Formula
    clear_ratio = clear_c / total
    transition_ratio = transition_c / total
    open_play_consensus = (clear_c + transition_c) / total if total > 0 else 0.0

    # Terminal followthrough compatibility ratio (proxy from play_state_score distribution)
    terminal_compat_ratio = avg_ps  # higher play_state_score implies better terminal compatibility

    support_score = _clamp(
        0.30 * avg_ps + 0.25 * top_ps + 0.20 * clear_ratio + 0.10 * transition_ratio +
        0.10 * open_play_consensus + 0.05 * terminal_compat_ratio)

    # ── 5 Hard Rules ──────────────────────────────────────────────────
    adjustment = 0.0

    # HR1: >50% restart/stalled → meaningful penalty
    if (restart_c + stalled_c) > total * 0.5:
        penalty = config.play_state_adjustment_max_penalty * (1.0 - support_score)
        adjustment = round(-penalty, 4)
    # HR2: clear open play + strong downstream → strong boost
    elif clear_c >= 1 and support_score >= 0.50:
        adjustment = round(config.play_state_adjustment_max_boost * support_score, 4)
    # HR3: mostly transition + strong downstream → moderate positive
    elif transition_c > total * 0.4 and transition_c >= 1:
        adjustment = round(config.play_state_adjustment_max_boost * support_score * 0.6, 4)
    # HR4: strong downstream but mostly restart/stalled → demote
    elif support_score < 0.30 and (restart_c + stalled_c) > total * 0.3:
        adjustment = round(-config.play_state_adjustment_max_penalty * 0.7, 4)
    # HR5: mixed but open-play rising + strong terminal → moderated penalty only
    elif support_score < 0.40 and open_play_consensus > 0.2:
        adjustment = round(-config.play_state_adjustment_max_penalty * 0.3, 4)
    elif support_score >= 0.55:
        adjustment = round(config.play_state_adjustment_max_boost * support_score * 0.5, 4)

    new_conf = _clamp(orig + adjustment)

    if adjustment > 0.001:
        status_impact, downstream = "boosted", "re_ranked_with_higher_priority"
    elif adjustment < -0.001:
        status_impact, downstream = "ranked_lower", "re_ranked_lower_due_to_restart_like_play_state"
    else:
        status_impact, downstream = "unchanged", "none"

    parts = [
        f"Candidate {ck}: {total} event(s), avg_ps={avg_ps:.3f}, top_ps={top_ps:.3f}, "
        f"clear_open_play={clear_c}, transition={transition_c}, restart={restart_c}, "
        f"stalled={stalled_c}, unclear={unclear_c}",
        f"candidate_play_state_support_score={support_score:.3f}, dominant_label={dominant}",
    ]
    if adjustment > 0: parts.append(f"Boost +{adjustment:.4f} due to strong open-play state support")
    elif adjustment < 0: parts.append(f"Penalty {adjustment:.4f} due to restart/stalled play-state pattern")
    else: parts.append("No confidence adjustment — play-state support is neutral")
    parts.append(f"Confidence: {orig:.4f} → {new_conf:.4f}")

    return {
        "representative_candidate_key": ck, "representative_candidate_label": cl,
        "scoreboard_aware_candidate_confidence_before_play_state": round(orig, 4),
        "candidate_play_state_support_score": round(support_score, 4),
        "clear_open_play_attacking_sequence_count": clear_c,
        "transition_from_restart_into_open_play_count": transition_c,
        "set_piece_or_restart_like_sequence_count": restart_c,
        "stalled_or_reset_phase_count": stalled_c, "unclear_play_state_count": unclear_c,
        "dominant_play_state_label": dominant,
        "play_state_confidence_adjustment": adjustment,
        "play_state_aware_candidate_confidence": round(new_conf, 4),
        "status_impact": status_impact, "downstream_effect": downstream,
        "confidence_rationale": "; ".join(parts),
    }


def _disabled_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "scoreboard_aware_candidate_confidence_before_play_state": round(conf, 4),
            "candidate_play_state_support_score": 0.0,
            "clear_open_play_attacking_sequence_count": 0,
            "transition_from_restart_into_open_play_count": 0,
            "set_piece_or_restart_like_sequence_count": 0,
            "stalled_or_reset_phase_count": 0, "unclear_play_state_count": 0,
            "dominant_play_state_label": "unclear_play_state",
            "play_state_confidence_adjustment": 0.0, "play_state_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: play-state inference disabled. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_clear_open_play_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"play_state_affects_candidate_confidence": False},
            "blockers": [{"reason": "play_state_inference_disabled"}]}

def _no_evidence_result(candidates):
    results = []
    for c in candidates:
        k = str(c.get("representative_candidate_key", ""))
        conf = _extract_conf(c)
        results.append({"representative_candidate_key": k, "representative_candidate_label": str(c.get("representative_candidate_label", k)),
            "scoreboard_aware_candidate_confidence_before_play_state": round(conf, 4),
            "candidate_play_state_support_score": 0.0,
            "clear_open_play_attacking_sequence_count": 0,
            "transition_from_restart_into_open_play_count": 0,
            "set_piece_or_restart_like_sequence_count": 0,
            "stalled_or_reset_phase_count": 0, "unclear_play_state_count": 0,
            "dominant_play_state_label": "unclear_play_state",
            "play_state_confidence_adjustment": 0.0, "play_state_aware_candidate_confidence": round(conf, 4),
            "status_impact": "unchanged", "downstream_effect": "none",
            "confidence_rationale": f"Candidate {k}: no play-state data. Confidence unchanged."})
    return {"candidates": results, "summary": {"total_candidates": len(results), "candidates_with_clear_open_play_support": 0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
            "config_used": {"play_state_affects_candidate_confidence": True},
            "blockers": [{"reason": "no_play_state_events_to_aggregate"}]}


def _extract_conf(c):
    for k in ("play_state_aware_candidate_confidence", "scoreboard_aware_candidate_confidence",
              "broadcast_payoff_aware_candidate_confidence", "terminal_outcome_aware_candidate_confidence",
              "decisive_aware_candidate_confidence", "attacking_aware_candidate_confidence",
              "key_moment_aware_candidate_confidence", "ball_aware_refined_candidate_confidence",
              "refined_candidate_confidence", "final_score"):
        v = c.get(k)
        if v is not None: return float(v)
    return 0.0

def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
