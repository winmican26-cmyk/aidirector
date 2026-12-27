"""
Football Event Typing Layer — Batch FI-11

Infers the most likely football action type for each candidate event using
the existing FI stack outputs. Uses a label affinity system to distinguish
between different football action shapes.

Labels:
  likely_shot_like_action
  likely_cross_like_delivery
  likely_cutback_or_final_pass
  likely_dribble_breakthrough
  likely_scramble_box_action
  likely_save_like_aftermath
  likely_clearance_or_reset_touch
  unresolved_or_ambiguous_action

This is NOT semantic event recognition.
This is NOT shot/pass/save detection.
This is NOT xG or tactical understanding.
It uses terminal shape, delivery shape, carry progression, aftermath
confirmation, and play-state alignment proxies.
"""
from __future__ import annotations
import math
from typing import Any
from .config import PipelineConfig


def infer_event_type_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    decisive_action_summary: dict[str, Any] | None = None,
    terminal_outcome_summary: dict[str, Any] | None = None,
    broadcast_payoff_summary: dict[str, Any] | None = None,
    scoreboard_state_summary: dict[str, Any] | None = None,
    play_state_summary: dict[str, Any] | None = None,
    ball_tracking_upgrade_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Infer football action type for a batch of events."""
    if config is None: config = PipelineConfig()
    if ball_context_summary is None: ball_context_summary = {}
    if key_moment_summary is None: key_moment_summary = {}
    if attacking_phase_summary is None: attacking_phase_summary = {}
    if decisive_action_summary is None: decisive_action_summary = {}
    if terminal_outcome_summary is None: terminal_outcome_summary = {}
    if broadcast_payoff_summary is None: broadcast_payoff_summary = {}
    if scoreboard_state_summary is None: scoreboard_state_summary = {}
    if play_state_summary is None: play_state_summary = {}
    if ball_tracking_upgrade_summary is None: ball_tracking_upgrade_summary = {}

    if not config.event_typing_inference_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])
    da_events = decisive_action_summary.get("events", [])
    to_events = terminal_outcome_summary.get("events", [])
    bp_events = broadcast_payoff_summary.get("events", [])
    sb_events = scoreboard_state_summary.get("events", [])
    ps_events = play_state_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}
        da = da_events[idx] if idx < len(da_events) else {}
        to = to_events[idx] if idx < len(to_events) else {}
        bp = bp_events[idx] if idx < len(bp_events) else {}
        sb = sb_events[idx] if idx < len(sb_events) else {}
        ps = ps_events[idx] if idx < len(ps_events) else {}

        result = _infer_event_type_for_event(
            event=event, ball_context=bc, key_moment=km, attacking_phase=ap,
            decisive_action=da, terminal_outcome=to, broadcast_payoff=bp,
            scoreboard_state=sb, play_state=ps, config=config)
        results.append(result)

    # Aggregate
    label_counts = {}
    for label in _ALL_LABELS:
        label_counts[label] = sum(1 for r in results if r["event_type_label"] == label)

    scores = [r["event_type_score"] for r in results]
    avg_s = sum(scores) / len(scores) if scores else 0.0
    max_s = max(scores) if scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {"total_events": len(results), **label_counts,
            "avg_event_type_score": round(avg_s, 4),
            "max_event_type_score": round(max_s, 4),
            "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"event_typing_inference_enabled": config.event_typing_inference_enabled},
        "blockers": [],
    }


_ALL_LABELS = [
    "likely_shot_like_action", "likely_cross_like_delivery",
    "likely_cutback_or_final_pass", "likely_dribble_breakthrough",
    "likely_scramble_box_action", "likely_save_like_aftermath",
    "likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action",
]


def _infer_event_type_for_event(
    *, event: dict[str, Any], ball_context: dict[str, Any], key_moment: dict[str, Any],
    attacking_phase: dict[str, Any], decisive_action: dict[str, Any],
    terminal_outcome: dict[str, Any], broadcast_payoff: dict[str, Any],
    scoreboard_state: dict[str, Any], play_state: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    original_event_score = float(event.get("final_score", 0.0) or 0.0)

    # Extract context from upstream layers
    to_score = float(terminal_outcome.get("terminal_outcome_score", 0.0) or 0.0)
    to_label = str(terminal_outcome.get("terminal_outcome_label", "unresolved_or_ambiguous"))
    to_bd = terminal_outcome.get("terminal_outcome_signal_breakdown", {})
    if not isinstance(to_bd, dict): to_bd = {}

    da_score = float(decisive_action.get("decisive_action_score", 0.0) or 0.0)
    da_label = str(decisive_action.get("decisive_action_label", "non_decisive_or_unclear"))
    da_bd = decisive_action.get("decisive_action_breakdown", {})
    if not isinstance(da_bd, dict): da_bd = {}

    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)
    ap_label = str(attacking_phase.get("attacking_phase_label", "non_attacking_or_unclear"))

    bp_score = float(broadcast_payoff.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    bp_label = str(broadcast_payoff.get("broadcast_payoff_confirmation_label", "no_meaningful_broadcast_confirmation"))

    sb_score = float(scoreboard_state.get("scoreboard_state_confirmation_score", 0.0) or 0.0)

    ps_score = float(play_state.get("play_state_score", 0.0) or 0.0)
    ps_label = str(play_state.get("play_state_label", "unclear_play_state"))

    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)

    bc_label = str(ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear"))
    ball_motion = float(ball_context.get("ball_context", ball_context).get("ball_motion_intensity", 0.0) or 0.0)
    ball_direction = float(ball_context.get("ball_context", ball_context).get("ball_motion_direction_consistency", 0.0) or 0.0)
    ball_coverage = float(ball_context.get("ball_context", ball_context).get("coverage_ratio", 0.0) or 0.0)
    ball_positions = ball_context.get("ball_positions", [])

    # ── 8 Shared Positive Signals ─────────────────────────────────────
    terminal_speed = _terminal_speed_commit_signal(to_score, to_label, to_bd, da_score, da_bd, ball_motion, config)
    terminal_direction = _terminal_direction_commit_signal(to_bd, ball_direction, ball_positions, config)
    delivery_shape = _delivery_shape_signal(to_label, to_bd, ball_motion, ball_direction, config)
    carry_and_break = _carry_and_break_signal(ap_score, ap_label, ball_coverage, ball_direction, ball_positions, ps_score, ps_label, config)
    danger_arrival = _danger_arrival_signal(ap_score, da_score, to_score, config)
    aftermath_confirmation = _aftermath_confirmation_signal(bp_score, bp_label, sb_score, to_label, config)
    defensive_resolution = _defensive_resolution_proxy_signal(ap_score, da_score, to_score, bp_score, sb_score, ps_label, config)
    unresolved_ambiguity = _unresolved_ambiguity_signal(to_score, da_score, ap_score, bp_score, ps_score, ball_coverage, config)

    # ── 5 Penalties ───────────────────────────────────────────────────
    missing_ball_penalty = 0.0
    if bc_label in ("ball_missing_or_unclear", "weak_ball_presence"):
        missing_ball_penalty = config.event_typing_missing_ball_penalty_max * (0.5 if bc_label == "weak_ball_presence" else 1.0)

    weak_open_play_penalty = 0.0
    if ps_label in ("set_piece_or_restart_like_sequence", "stalled_or_reset_phase"):
        weak_open_play_penalty = config.event_typing_weak_open_play_penalty_max

    weak_terminal_penalty = 0.0
    if to_score < 0.30 or da_score < 0.25:
        weak_terminal_penalty = config.event_typing_weak_terminal_penalty_max * (1.0 - max(to_score, da_score) / 0.30)

    fake_aftermath_penalty = 0.0
    if bp_score >= 0.50 and to_score < 0.25 and da_score < 0.25:
        fake_aftermath_penalty = config.event_typing_fake_aftermath_penalty_max

    chaotic_non_action_penalty = 0.0
    if ball_motion > 0.30 and ball_direction < 0.20:
        chaotic_non_action_penalty = config.event_typing_chaotic_non_action_penalty_max

    # ── Label Affinity System ─────────────────────────────────────────
    affinities = {}

    # 1. likely_shot_like_action
    affinities["likely_shot_like_action"] = _clamp(
        0.30 * terminal_speed +
        0.25 * terminal_direction +
        0.15 * danger_arrival +
        0.15 * aftermath_confirmation +
        0.10 * (1.0 - delivery_shape) +
        0.05 * (1.0 - defensive_resolution)
    )

    # 2. likely_cross_like_delivery
    affinities["likely_cross_like_delivery"] = _clamp(
        0.35 * delivery_shape +
        0.20 * danger_arrival +
        0.15 * terminal_direction +
        0.15 * aftermath_confirmation +
        0.10 * terminal_speed +
        0.05 * (1.0 - affinities["likely_shot_like_action"])
    )

    # 3. likely_cutback_or_final_pass
    affinities["likely_cutback_or_final_pass"] = _clamp(
        0.30 * delivery_shape +
        0.25 * danger_arrival +
        0.20 * (1.0 - terminal_speed * 0.5) +  # less strike-like
        0.15 * aftermath_confirmation +
        0.10 * terminal_direction
    )

    # 4. likely_dribble_breakthrough
    affinities["likely_dribble_breakthrough"] = _clamp(
        0.35 * carry_and_break +
        0.25 * (1.0 if ps_label == "clear_open_play_attacking_sequence" else 0.3) +
        0.20 * terminal_direction +
        0.10 * danger_arrival +
        0.10 * (1.0 - defensive_resolution)
    )

    # 5. likely_scramble_box_action
    affinities["likely_scramble_box_action"] = _clamp(
        0.30 * danger_arrival +
        0.25 * aftermath_confirmation +
        0.20 * (1.0 - chaotic_non_action_penalty / max(config.event_typing_chaotic_non_action_penalty_max, 0.01)) +
        0.15 * terminal_speed +
        0.10 * (1.0 - delivery_shape)
    )

    # 6. likely_save_like_aftermath
    affinities["likely_save_like_aftermath"] = _clamp(
        0.35 * aftermath_confirmation +
        0.25 * danger_arrival +
        0.20 * terminal_speed +
        0.10 * (1.0 - max(affinities["likely_shot_like_action"], affinities["likely_cross_like_delivery"], affinities["likely_cutback_or_final_pass"])) +
        0.10 * terminal_direction
    )

    # 7. likely_clearance_or_reset_touch
    affinities["likely_clearance_or_reset_touch"] = _clamp(
        0.35 * defensive_resolution +
        0.25 * (1.0 - ap_score) +
        0.15 * (1.0 - aftermath_confirmation) +
        0.15 * (1.0 - sb_score) +
        0.10 * (1.0 - ball_coverage)
    )

    # 8. unresolved_or_ambiguous_action
    affinities["unresolved_or_ambiguous_action"] = _clamp(
        0.30 * unresolved_ambiguity +
        0.20 * (missing_ball_penalty / max(config.event_typing_missing_ball_penalty_max, 0.01)) +
        0.20 * (weak_terminal_penalty / max(config.event_typing_weak_terminal_penalty_max, 0.01)) +
        0.15 * (fake_aftermath_penalty / max(config.event_typing_fake_aftermath_penalty_max, 0.01)) +
        0.15 * (chaotic_non_action_penalty / max(config.event_typing_chaotic_non_action_penalty_max, 0.01))
    )

    # ── Apply penalties to all affinities ─────────────────────────────
    total_penalty = (missing_ball_penalty + weak_open_play_penalty + weak_terminal_penalty +
                     fake_aftermath_penalty + chaotic_non_action_penalty)
    for label in _ALL_LABELS:
        affinities[label] = _clamp(affinities[label] - total_penalty * 0.2)

    # ── Select dominant label ─────────────────────────────────────────
    dominant_label = max(affinities, key=affinities.get)
    dominant_score = affinities[dominant_label]

    # ── Status impact ─────────────────────────────────────────────────
    status = _compute_event_type_status_impact(dominant_label, dominant_score, original_event_score, config)

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_event_type_rationale(
        event_id, event_type, dominant_label, dominant_score, affinities,
        missing_ball_penalty, weak_open_play_penalty, weak_terminal_penalty,
        fake_aftermath_penalty, chaotic_non_action_penalty, bc_label)

    breakdown = {
        "terminal_speed_commit_signal": round(terminal_speed, 4),
        "terminal_direction_commit_signal": round(terminal_direction, 4),
        "delivery_shape_signal": round(delivery_shape, 4),
        "carry_and_break_signal": round(carry_and_break, 4),
        "danger_arrival_signal": round(danger_arrival, 4),
        "aftermath_confirmation_signal": round(aftermath_confirmation, 4),
        "defensive_resolution_proxy_signal": round(defensive_resolution, 4),
        "unresolved_ambiguity_signal": round(unresolved_ambiguity, 4),
    }
    penalties = {
        "missing_ball_penalty": round(missing_ball_penalty, 4),
        "weak_open_play_penalty": round(weak_open_play_penalty, 4),
        "weak_terminal_penalty": round(weak_terminal_penalty, 4),
        "fake_aftermath_penalty": round(fake_aftermath_penalty, 4),
        "chaotic_non_action_penalty": round(chaotic_non_action_penalty, 4),
    }

    return {
        "event_id": event_id, "candidate_key": candidate_key, "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "event_type_score": round(dominant_score, 4),
        "event_type_label": dominant_label,
        "event_type_affinity_breakdown": {k: round(v, 4) for k, v in affinities.items()},
        "event_type_signal_breakdown": breakdown,
        "event_type_penalty_breakdown": penalties,
        "status_impact": status,
        "event_type_rationale": rationale,
    }


# ---------------------------------------------------------------------------
# 8 Shared Positive Signals
# ---------------------------------------------------------------------------

def _terminal_speed_commit_signal(to_score, to_label, to_bd, da_score, da_bd, ball_motion, config):
    """Strong late ball-speed commitment. Useful for shot, cross, cutback, clearance."""
    signals = []
    to_speed = float(to_bd.get("terminal_ball_speed_signal", 0.0) or 0.0)
    if to_speed > 0.3:
        signals.append(to_speed * 0.6)
    if da_score >= 0.40:
        signals.append(da_score * 0.4)
    if ball_motion >= 0.40:
        signals.append(ball_motion * 0.3)
    return _clamp(max(signals)) if signals else 0.0

def _terminal_direction_commit_signal(to_bd, ball_direction, ball_positions, config):
    """Coherent late ball direction. Useful for shot, cross, cutback, dribble-breakthrough."""
    to_dir = float(to_bd.get("terminal_direction_change_signal", 0.0) or 0.0)
    signals = []
    if to_dir > 0.2:
        signals.append(to_dir * 0.5)
    if ball_direction > 0.3:
        signals.append(ball_direction * 0.5)
    return _clamp(max(signals)) if signals else 0.0

def _delivery_shape_signal(to_label, to_bd, ball_motion, ball_direction, config):
    """Movement shape resembling delivered ball vs direct strike. Useful for cross, cutback."""
    signals = []
    # Delivery shape from FI-6
    if to_label in ("likely_cross_like_delivery", "likely_cutback_or_final_pass"):
        signals.append(0.6)
    # Moderate motion with good direction = delivery-like
    if 0.20 <= ball_motion <= 0.50 and ball_direction >= 0.30:
        signals.append(0.4)
    return _clamp(max(signals)) if signals else 0.0

def _carry_and_break_signal(ap_score, ap_label, ball_coverage, ball_direction, ball_positions, ps_score, ps_label, config):
    """Ball stays under controlled progression before terminal breakthrough. Useful for dribble-breakthrough."""
    signals = []
    if ap_score >= 0.40 and ball_coverage >= 0.35 and ball_direction >= 0.30:
        signals.append((ap_score + ball_coverage + ball_direction) / 3.0 * 0.7)
    if ps_label == "clear_open_play_attacking_sequence":
        signals.append(0.4)
    return _clamp(max(signals)) if signals else 0.0

def _danger_arrival_signal(ap_score, da_score, to_score, config):
    """Event reaches dangerous final phase. Useful across many labels."""
    signals = []
    if ap_score >= 0.40 and da_score >= 0.30:
        signals.append((ap_score + da_score) / 2.0 * 0.6)
    if to_score >= 0.30:
        signals.append(to_score * 0.4)
    return _clamp(max(signals)) if signals else 0.0

def _aftermath_confirmation_signal(bp_score, bp_label, sb_score, to_label, config):
    """Broadcast aftermath looks like something real happened. Useful for shot, scramble, save."""
    signals = []
    if bp_score >= 0.30:
        signals.append(bp_score * 0.5)
    if sb_score >= 0.20:
        signals.append(sb_score * 0.3)
    if to_label in ("likely_shot_like_action", "likely_scramble_or_loose_box_resolution"):
        signals.append(0.3)
    return _clamp(max(signals)) if signals else 0.0

def _defensive_resolution_proxy_signal(ap_score, da_score, to_score, bp_score, sb_score, ps_label, config):
    """Terminal movement looks more like clearance/reset than attacking highlight."""
    signals = []
    if ap_score < 0.25 and da_score < 0.20 and to_score < 0.20:
        signals.append(0.6)
    if bp_score < 0.20 and sb_score < 0.15:
        signals.append(0.4)
    if ps_label in ("stalled_or_reset_phase", "set_piece_or_restart_like_sequence"):
        signals.append(0.3)
    return _clamp(max(signals)) if signals else 0.0

def _unresolved_ambiguity_signal(to_score, da_score, ap_score, bp_score, ps_score, ball_coverage, config):
    """Weak or conflicting evidence across labels. Useful for unresolved/ambiguous."""
    signals = []
    avg_evidence = (to_score + da_score + ap_score + bp_score + ps_score + ball_coverage) / 6.0
    if avg_evidence < 0.25:
        signals.append((0.25 - avg_evidence) / 0.25)
    # Conflicting evidence: high variance across signals
    scores = [to_score, da_score, ap_score, bp_score, ps_score, ball_coverage]
    mean_s = sum(scores) / len(scores)
    variance = sum((s - mean_s) ** 2 for s in scores) / len(scores)
    if variance > 0.05:
        signals.append(min(1.0, variance * 5.0) * 0.5)
    return _clamp(max(signals)) if signals else 0.0


# ---------------------------------------------------------------------------
# Status impact
# ---------------------------------------------------------------------------

def _compute_event_type_status_impact(label, score, original_event_score, config):
    highlight_positive = {"likely_shot_like_action", "likely_cross_like_delivery",
                           "likely_cutback_or_final_pass", "likely_dribble_breakthrough",
                           "likely_scramble_box_action", "likely_save_like_aftermath"}
    if label in highlight_positive and score >= 0.40:
        return "boosted"
    if label in ("likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action"):
        if original_event_score < 0.30:
            return "already_below"
        return "ranked_lower"
    return "unchanged"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------

def _build_event_type_rationale(event_id, event_type, label, score, affinities,
                                 missing_ball_p, weak_open_p, weak_term_p, fake_after_p, chaotic_p, bc_label):
    parts = [f"Event {event_id} ({event_type}): event_type_score={score:.3f}, label={label}"]
    top_affinities = sorted(affinities.items(), key=lambda x: -x[1])[:3]
    parts.append("Top affinities: " + ", ".join(f"{k}={v:.3f}" for k, v in top_affinities))
    pens = []
    if missing_ball_p > 0.01: pens.append(f"missing_ball={missing_ball_p:.3f}")
    if weak_open_p > 0.01: pens.append(f"weak_open_play={weak_open_p:.3f}")
    if weak_term_p > 0.01: pens.append(f"weak_terminal={weak_term_p:.3f}")
    if fake_after_p > 0.01: pens.append(f"fake_aftermath={fake_after_p:.3f}")
    if chaotic_p > 0.01: pens.append(f"chaotic_non_action={chaotic_p:.3f}")
    if pens: parts.append("Penalties: " + ", ".join(pens))
    parts.append(f"Ball context: {bc_label}")
    parts.append("Note: This is heuristic event typing using terminal shape, delivery shape, "
                  "carry progression, aftermath confirmation, and play-state alignment proxies. "
                  "It is not true event semantics, shot/pass/save detection, xG, or tactical understanding.")
    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Disabled result
# ---------------------------------------------------------------------------

def _disabled_batch_result(events):
    results = []
    for e in events:
        eid = str(e.get("event_id", "")); etype = str(e.get("event_type", ""))
        orig = float(e.get("final_score", 0.0) or 0.0)
        affinities = {l: 0.0 for l in _ALL_LABELS}
        affinities["unresolved_or_ambiguous_action"] = 0.0
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "event_type": etype, "original_event_score": round(orig, 4),
            "event_type_score": 0.0, "event_type_label": "unresolved_or_ambiguous_action",
            "event_type_affinity_breakdown": affinities,
            "event_type_signal_breakdown": {s: 0.0 for s in [
                "terminal_speed_commit_signal", "terminal_direction_commit_signal",
                "delivery_shape_signal", "carry_and_break_signal", "danger_arrival_signal",
                "aftermath_confirmation_signal", "defensive_resolution_proxy_signal",
                "unresolved_ambiguity_signal"]},
            "event_type_penalty_breakdown": {p: 0.0 for p in [
                "missing_ball_penalty", "weak_open_play_penalty", "weak_terminal_penalty",
                "fake_aftermath_penalty", "chaotic_non_action_penalty"]},
            "status_impact": "unchanged",
            "event_type_rationale": f"Event {eid} ({etype}): event typing disabled. All signals 0.0.",
        })
    return {"events": results,
        "summary": {"total_events": len(results), **{l: 0 for l in _ALL_LABELS},
            "avg_event_type_score": 0.0, "max_event_type_score": 0.0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
        "config_used": {"event_typing_inference_enabled": False},
        "blockers": [{"reason": "event_typing_inference_disabled"}]}


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
