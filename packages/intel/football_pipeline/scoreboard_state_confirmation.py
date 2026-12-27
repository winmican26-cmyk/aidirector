"""
Scoreboard / Broadcast State Confirmation — Batch FI-8

Answers: "Did this event receive meaningful support from scoreboard and
broadcast-state cues?"

Uses FI-3 through FI-7 outputs plus available scoreboard/broadcast-state
observations to improve candidate trust, ranking, and shortlist quality.

This is NOT OCR-confirmed score change detection.
This is NOT true scoreboard reading.
This is NOT game-state semantics.
This is NOT goal confirmation.
It uses visibility/stability/change proxies and broadcast-state alignment.
Deterministic, heuristic, explainable, brutally honest.
"""
from __future__ import annotations
import math
from typing import Any
from .config import PipelineConfig


def infer_scoreboard_state_confirmation_batch(
    events: list[dict[str, Any]],
    *,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    decisive_action_summary: dict[str, Any] | None = None,
    terminal_outcome_summary: dict[str, Any] | None = None,
    broadcast_payoff_summary: dict[str, Any] | None = None,
    scoreboard_observations: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Infer scoreboard/broadcast-state confirmation for a batch of events."""
    if config is None: config = PipelineConfig()
    if key_moment_summary is None: key_moment_summary = {}
    if attacking_phase_summary is None: attacking_phase_summary = {}
    if decisive_action_summary is None: decisive_action_summary = {}
    if terminal_outcome_summary is None: terminal_outcome_summary = {}
    if broadcast_payoff_summary is None: broadcast_payoff_summary = {}
    if scoreboard_observations is None: scoreboard_observations = []
    if replay_markers is None: replay_markers = []

    if not config.scoreboard_confirmation_enabled:
        return _disabled_batch_result(events)

    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])
    da_events = decisive_action_summary.get("events", [])
    to_events = terminal_outcome_summary.get("events", [])
    bp_events = broadcast_payoff_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}
        da = da_events[idx] if idx < len(da_events) else {}
        to = to_events[idx] if idx < len(to_events) else {}
        bp = bp_events[idx] if idx < len(bp_events) else {}

        result = _infer_scoreboard_state_for_event(
            event=event, key_moment=km, attacking_phase=ap, decisive_action=da,
            terminal_outcome=to, broadcast_payoff=bp,
            scoreboard_observations=scoreboard_observations,
            replay_markers=replay_markers, config=config)
        results.append(result)

    # Aggregate
    strong_c = sum(1 for r in results if r["scoreboard_state_confirmation_label"] == "strong_scoreboard_or_broadcast_state_confirmation")
    moderate_c = sum(1 for r in results if r["scoreboard_state_confirmation_label"] == "moderate_scoreboard_or_broadcast_state_confirmation")
    weak_c = sum(1 for r in results if r["scoreboard_state_confirmation_label"] == "weak_scoreboard_or_broadcast_state_confirmation")
    hidden_c = sum(1 for r in results if r["scoreboard_state_confirmation_label"] == "possible_real_moment_without_clear_scoreboard_support")
    none_c = sum(1 for r in results if r["scoreboard_state_confirmation_label"] == "no_meaningful_scoreboard_or_broadcast_state_confirmation")
    scores = [r["scoreboard_state_confirmation_score"] for r in results]
    avg_s = sum(scores) / len(scores) if scores else 0.0
    max_s = max(scores) if scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {"total_events": len(results),
            "strong_scoreboard_or_broadcast_state_confirmation_count": strong_c,
            "moderate_scoreboard_or_broadcast_state_confirmation_count": moderate_c,
            "weak_scoreboard_or_broadcast_state_confirmation_count": weak_c,
            "possible_real_moment_without_clear_scoreboard_support_count": hidden_c,
            "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": none_c,
            "avg_scoreboard_state_confirmation_score": round(avg_s, 4),
            "max_scoreboard_state_confirmation_score": round(max_s, 4),
            "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"scoreboard_confirmation_enabled": config.scoreboard_confirmation_enabled,
            "strong_scoreboard_confirmation_threshold": config.strong_scoreboard_confirmation_threshold,
            "moderate_scoreboard_confirmation_threshold": config.moderate_scoreboard_confirmation_threshold,
            "weak_scoreboard_confirmation_threshold": config.weak_scoreboard_confirmation_threshold},
        "blockers": [],
    }


def _infer_scoreboard_state_for_event(
    *, event: dict[str, Any], key_moment: dict[str, Any], attacking_phase: dict[str, Any],
    decisive_action: dict[str, Any], terminal_outcome: dict[str, Any], broadcast_payoff: dict[str, Any],
    scoreboard_observations: list[dict[str, Any]], replay_markers: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    original_event_score = float(event.get("final_score", 0.0) or 0.0)
    event_mid = (start_sec + end_sec) / 2.0

    # Extract context from upstream summaries
    km_score = float(key_moment.get("key_moment_score", 0.0) or 0.0)
    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)
    da_score = float(decisive_action.get("decisive_action_score", 0.0) or 0.0)
    da_label = str(decisive_action.get("decisive_action_label", "non_decisive_or_unclear"))
    to_score = float(terminal_outcome.get("terminal_outcome_score", 0.0) or 0.0)
    to_label = str(terminal_outcome.get("terminal_outcome_label", "unresolved_or_ambiguous"))
    bp_score = float(broadcast_payoff.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    bp_label = str(broadcast_payoff.get("broadcast_payoff_confirmation_label", "no_meaningful_broadcast_confirmation"))

    # Filter scoreboard observations near event window
    obs_window = [o for o in scoreboard_observations if start_sec - 2.0 <= o.get("time_sec", 0.0) <= end_sec + 8.0]

    # ── 7 Positive signals ────────────────────────────────────────────
    visibility = _scoreboard_visibility_signal(obs_window, start_sec, end_sec, event_mid, config)
    stability = _scoreboard_stability_signal(obs_window, config)
    change_proxy = _scoreboard_change_proxy_signal(obs_window, start_sec, end_sec, config)
    game_phase = _game_phase_context_signal(start_sec, obs_window, config)
    replay_state = _replay_state_alignment_signal(obs_window, event_end=end_sec, replay_markers=replay_markers, config=config)
    terminal_state = _terminal_state_alignment_signal(to_label, to_score, bp_label, bp_score, visibility, stability, config)
    aftermath_state = _aftermath_state_consistency_signal(obs_window, event_end=end_sec, replay_markers=replay_markers, config=config)

    # ── 4 Penalties ───────────────────────────────────────────────────
    missing_penalty = 0.0
    if len(obs_window) < 2:
        missing_penalty = config.scoreboard_missing_penalty_max * (1.0 - len(obs_window) / 2.0)

    unstable_penalty = 0.0
    if stability < 0.3:
        unstable_penalty = config.unstable_state_penalty_max * (1.0 - stability / 0.3)

    weak_terminal_penalty = 0.0
    if to_label in ("likely_clearance_or_deflection", "unresolved_or_ambiguous"):
        weak_terminal_penalty = config.weak_terminal_alignment_penalty_max

    false_confirmation_penalty = 0.0
    has_strong_replay_or_reaction = bp_label in ("strong_broadcast_payoff_confirmation", "moderate_broadcast_payoff_confirmation")
    if has_strong_replay_or_reaction and change_proxy < 0.2 and stability < 0.2:
        false_confirmation_penalty = config.false_confirmation_penalty_max

    # ── Combine ───────────────────────────────────────────────────────
    raw = (
        config.scoreboard_visibility_weight * visibility +
        config.scoreboard_stability_weight * stability +
        config.scoreboard_change_proxy_weight * change_proxy +
        config.game_phase_context_weight * game_phase +
        config.replay_state_alignment_weight * replay_state +
        config.terminal_state_alignment_weight * terminal_state +
        config.aftermath_state_consistency_weight * aftermath_state
    )
    final = _clamp(raw - missing_penalty - unstable_penalty - weak_terminal_penalty - false_confirmation_penalty)

    # ── Label ─────────────────────────────────────────────────────────
    label = _classify_scoreboard_state(
        score=final, to_score=to_score, bp_score=bp_score,
        to_label=to_label, config=config)

    # ── Status impact ─────────────────────────────────────────────────
    status = _compute_scoreboard_status_impact(final, label, original_event_score, config)

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_scoreboard_rationale(
        event_id, event_type, final, label, visibility, stability, change_proxy,
        game_phase, replay_state, terminal_state, aftermath_state,
        missing_penalty, unstable_penalty, weak_terminal_penalty, false_confirmation_penalty,
        len(obs_window))

    breakdown = {
        "scoreboard_visibility_signal": round(visibility, 4),
        "scoreboard_stability_signal": round(stability, 4),
        "scoreboard_change_proxy_signal": round(change_proxy, 4),
        "game_phase_context_signal": round(game_phase, 4),
        "replay_state_alignment_signal": round(replay_state, 4),
        "terminal_state_alignment_signal": round(terminal_state, 4),
        "aftermath_state_consistency_signal": round(aftermath_state, 4),
    }
    penalties = {
        "scoreboard_missing_penalty": round(missing_penalty, 4),
        "unstable_state_penalty": round(unstable_penalty, 4),
        "weak_terminal_alignment_penalty": round(weak_terminal_penalty, 4),
        "false_confirmation_penalty": round(false_confirmation_penalty, 4),
    }

    return {
        "event_id": event_id, "candidate_key": candidate_key, "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "scoreboard_state_confirmation_score": round(final, 4),
        "scoreboard_state_confirmation_label": label, "status_impact": status,
        "scoreboard_signal_breakdown": breakdown,
        "scoreboard_penalty_breakdown": penalties,
        "scoreboard_confirmation_rationale": rationale,
    }


# ---------------------------------------------------------------------------
# 7 Positive signals (proxy-based, graceful degradation)
# ---------------------------------------------------------------------------

def _scoreboard_visibility_signal(obs, start, end, mid, config):
    if not obs: return 0.0
    near = [o for o in obs if start <= o.get("time_sec", 0.0) <= end + 2.0]
    if not near: return 0.0
    vis_scores = [float(o.get("visibility_score", o.get("present", 0.0) or 0.0)) for o in near]
    return _clamp(sum(vis_scores) / len(vis_scores))

def _scoreboard_stability_signal(obs, config):
    if not obs: return 0.0
    stabs = [float(o.get("stability_score", o.get("stable", 0.0) or 0.0)) for o in obs]
    if not stabs: return 0.0
    avg = sum(stabs) / len(stabs)
    # Penalize high variance (flicker)
    if len(stabs) > 1:
        var = sum((s - avg)**2 for s in stabs) / len(stabs)
        stability = max(0.0, avg - var)
    else:
        stability = avg
    return _clamp(stability)

def _scoreboard_change_proxy_signal(obs, start, end, config):
    if not obs: return 0.0
    pre = [o for o in obs if o.get("time_sec", 0.0) < start]
    post = [o for o in obs if o.get("time_sec", 0.0) >= end - 1.0]
    if not pre or not post: return 0.0
    # Proxy: detect state shift via visibility/stability change or explicit change flag
    pre_state = sum(o.get("state_value", 0.0) for o in pre) / len(pre)
    post_state = sum(o.get("state_value", 0.0) for o in post) / len(post)
    state_shift = abs(post_state - pre_state)
    explicit_change = any(o.get("state_changed", o.get("disruption", False)) for o in obs)
    proxy = _clamp(state_shift * 0.5 + (1.0 if explicit_change else 0.0))
    return proxy

def _game_phase_context_signal(start, obs, config):
    # Proxy: late-game or high-pressure phase
    # If no explicit phase data, degrade to neutral (0.3 base)
    phase = 0.3
    if obs:
        phase_vals = [o.get("game_phase_context", 0.0) for o in obs if "game_phase_context" in o]
        if phase_vals:
            phase = sum(phase_vals) / len(phase_vals)
    # Bonus for late timing proxy
    if start > 2500.0:  # Roughly late second half
        phase = min(1.0, phase + 0.2)
    return _clamp(phase)

def _replay_state_alignment_signal(obs, event_end, replay_markers, config):
    if not obs or not replay_markers: return 0.0
    # Check if replay follows around time of scoreboard disruption/change
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 8.0:
            # Check if obs show change/disruption around event
            change_near = any(o.get("state_changed", o.get("disruption", False)) for o in obs if abs(o.get("time_sec", 0.0) - event_end) < 5.0)
            if change_near: return 0.8
            return 0.4  # Replay present, mild alignment
    return 0.0

def _terminal_state_alignment_signal(to_label, to_score, bp_label, bp_score, vis, stab, config):
    # Reward when strong terminal/broadcast payoff aligns with visible/stable state
    if to_label in ("likely_shot_like_action", "likely_scramble_or_loose_box_resolution") and to_score >= 0.5:
        if vis >= 0.3 and stab >= 0.3: return 0.7
        return 0.3
    if bp_label in ("strong_broadcast_payoff_confirmation", "moderate_broadcast_payoff_confirmation") and bp_score >= 0.4:
        if vis >= 0.3: return 0.6
        return 0.2
    # Penalize clearance/unresolved being treated as state-confirmed
    if to_label in ("likely_clearance_or_deflection", "unresolved_or_ambiguous"):
        return 0.0
    return _clamp((vis + stab) * 0.3)

def _aftermath_state_consistency_signal(obs, event_end, replay_markers, config):
    if not obs: return 0.0
    post = [o for o in obs if o.get("time_sec", 0.0) > event_end]
    if not post: return 0.0
    # Consistency: visibility/stability remain coherent, not random collapse
    vis_scores = [float(o.get("visibility_score", o.get("present", 0.0) or 0.0)) for o in post]
    stab_scores = [float(o.get("stability_score", o.get("stable", 0.0) or 0.0)) for o in post]
    if not vis_scores or not stab_scores: return 0.0
    avg_vis = sum(vis_scores) / len(vis_scores)
    avg_stab = sum(stab_scores) / len(stab_scores)
    # Replay presence improves aftermath consistency
    replay_boost = 0.2 if any(abs(rm.get("start_sec", 0.0) - event_end) < 8.0 for rm in replay_markers) else 0.0
    return _clamp((avg_vis * 0.4 + avg_stab * 0.4 + replay_boost))


# ---------------------------------------------------------------------------
# Classification & Status
# ---------------------------------------------------------------------------

def _classify_scoreboard_state(*, score, to_score, bp_score, to_label, config):
    if score >= config.strong_scoreboard_confirmation_threshold:
        return "strong_scoreboard_or_broadcast_state_confirmation"
    if score >= config.moderate_scoreboard_confirmation_threshold:
        return "moderate_scoreboard_or_broadcast_state_confirmation"
    if score >= config.weak_scoreboard_confirmation_threshold:
        return "weak_scoreboard_or_broadcast_state_confirmation"
    # Hidden moment protection
    if to_score >= 0.55 and bp_score >= 0.50 and score < config.weak_scoreboard_confirmation_threshold and score >= 0.15:
        return "possible_real_moment_without_clear_scoreboard_support"
    return "no_meaningful_scoreboard_or_broadcast_state_confirmation"

def _compute_scoreboard_status_impact(score, label, orig, config):
    if label == "strong_scoreboard_or_broadcast_state_confirmation": return "boosted"
    if label == "moderate_scoreboard_or_broadcast_state_confirmation": return "boosted"
    if label == "weak_scoreboard_or_broadcast_state_confirmation": return "unchanged"
    if label == "possible_real_moment_without_clear_scoreboard_support": return "unchanged"
    if orig < config.weak_scoreboard_confirmation_threshold: return "already_below"
    return "ranked_lower"

def _build_scoreboard_rationale(eid, etype, score, label, vis, stab, change, phase, replay_st, term_st, after_st, miss_p, unst_p, weak_term_p, false_p, obs_count):
    parts = [f"Event {eid} ({etype}): scoreboard_score={score:.3f}, label={label}"]
    tops = sorted([("visibility", vis), ("stability", stab), ("change_proxy", change),
                   ("game_phase", phase), ("replay_alignment", replay_st), ("terminal_alignment", term_st), ("aftermath_consistency", after_st)], key=lambda x: -x[1])[:2]
    parts.append("Top signals: " + ", ".join(f"{n}={v:.3f}" for n, v in tops))
    pns = []
    if miss_p > 0.01: pns.append(f"missing={miss_p:.3f}")
    if unst_p > 0.01: pns.append(f"unstable={unst_p:.3f}")
    if weak_term_p > 0.01: pns.append(f"weak_terminal={weak_term_p:.3f}")
    if false_p > 0.01: pns.append(f"false_confirmation={false_p:.3f}")
    if pns: parts.append("Penalties: " + ", ".join(pns))
    parts.append(f"Scoreboard observations near window: {obs_count}")
    if label in ("strong_scoreboard_or_broadcast_state_confirmation", "moderate_scoreboard_or_broadcast_state_confirmation"):
        parts.append("Note: This is heuristic broadcast-state confirmation, not OCR score reading, "
                      "true scoreboard detection, goal confirmation, or semantic game-state understanding.")
    elif label == "no_meaningful_scoreboard_or_broadcast_state_confirmation":
        parts.append("Note: Low score means available heuristic state proxies did not indicate meaningful "
                      "broadcast-state confirmation. Does not prove the event lacked football importance.")
    return "; ".join(parts)


def _disabled_batch_result(events):
    results = []
    for e in events:
        eid = str(e.get("event_id", "")); etype = str(e.get("event_type", ""))
        orig = float(e.get("final_score", 0.0) or 0.0)
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "event_type": etype, "original_event_score": round(orig, 4),
            "scoreboard_state_confirmation_score": 0.0,
            "scoreboard_state_confirmation_label": "no_meaningful_scoreboard_or_broadcast_state_confirmation",
            "status_impact": "unchanged",
            "scoreboard_signal_breakdown": {"scoreboard_visibility_signal": 0.0, "scoreboard_stability_signal": 0.0,
                "scoreboard_change_proxy_signal": 0.0, "game_phase_context_signal": 0.0,
                "replay_state_alignment_signal": 0.0, "terminal_state_alignment_signal": 0.0,
                "aftermath_state_consistency_signal": 0.0},
            "scoreboard_penalty_breakdown": {"scoreboard_missing_penalty": 0.0, "unstable_state_penalty": 0.0,
                "weak_terminal_alignment_penalty": 0.0, "false_confirmation_penalty": 0.0},
            "scoreboard_confirmation_rationale": f"Event {eid} ({etype}): scoreboard state confirmation disabled. All signals 0.0.",
        })
    return {"events": results,
        "summary": {"total_events": len(results), "strong_scoreboard_or_broadcast_state_confirmation_count": 0,
            "moderate_scoreboard_or_broadcast_state_confirmation_count": 0, "weak_scoreboard_or_broadcast_state_confirmation_count": 0,
            "possible_real_moment_without_clear_scoreboard_support_count": 0,
            "no_meaningful_scoreboard_or_broadcast_state_confirmation_count": len(results),
            "avg_scoreboard_state_confirmation_score": 0.0, "max_scoreboard_state_confirmation_score": 0.0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
        "config_used": {"scoreboard_confirmation_enabled": False},
        "blockers": [{"reason": "scoreboard_confirmation_disabled"}]}


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
