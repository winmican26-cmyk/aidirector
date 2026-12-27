"""
Broadcast Payoff Confirmation and Aftermath Validation — Batch FI-7

Answers: "Was this terminal football action followed by enough broadcast-style
payoff confirmation to deserve stronger trust and shortlist priority?"

Sits on top of FI-1 through FI-6. Uses reaction, replay, aftermath, and
structure proxies to determine if something meaningful happened after the
terminal action.

This is NOT goal confirmation, replay understanding, commentary understanding,
or semantic broadcast intelligence. It is a heuristic, deterministic,
football-native confirmation layer.

Labels:
  strong_broadcast_payoff_confirmation
  moderate_broadcast_payoff_confirmation
  weak_broadcast_payoff_confirmation
  possible_hidden_payoff_without_clear_broadcast_support
  no_meaningful_broadcast_confirmation
"""
from __future__ import annotations
import math
from typing import Any
from .config import PipelineConfig


def infer_broadcast_payoff_confirmation_batch(
    events: list[dict[str, Any]],
    *,
    ball_context_summary: dict[str, Any] | None = None,
    key_moment_summary: dict[str, Any] | None = None,
    attacking_phase_summary: dict[str, Any] | None = None,
    decisive_action_summary: dict[str, Any] | None = None,
    terminal_outcome_summary: dict[str, Any] | None = None,
    audio_envelope: list[float] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Infer broadcast payoff confirmation for a batch of events."""
    if config is None: config = PipelineConfig()
    if ball_context_summary is None: ball_context_summary = {}
    if key_moment_summary is None: key_moment_summary = {}
    if attacking_phase_summary is None: attacking_phase_summary = {}
    if decisive_action_summary is None: decisive_action_summary = {}
    if terminal_outcome_summary is None: terminal_outcome_summary = {}
    if audio_envelope is None: audio_envelope = []
    if replay_markers is None: replay_markers = []

    if not config.broadcast_payoff_confirmation_enabled:
        return _disabled_batch_result(events)

    ball_contexts = ball_context_summary.get("event_contexts", [])
    km_events = key_moment_summary.get("events", [])
    ap_events = attacking_phase_summary.get("events", [])
    da_events = decisive_action_summary.get("events", [])
    to_events = terminal_outcome_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_contexts[idx] if idx < len(ball_contexts) else {}
        km = km_events[idx] if idx < len(km_events) else {}
        ap = ap_events[idx] if idx < len(ap_events) else {}
        da = da_events[idx] if idx < len(da_events) else {}
        to = to_events[idx] if idx < len(to_events) else {}

        result = _infer_broadcast_payoff_for_event(
            event=event, ball_context=bc, key_moment=km, attacking_phase=ap,
            decisive_action=da, terminal_outcome=to, audio_envelope=audio_envelope,
            replay_markers=replay_markers, config=config)
        results.append(result)

    # Aggregate
    strong_c = sum(1 for r in results if r["broadcast_payoff_confirmation_label"] == "strong_broadcast_payoff_confirmation")
    moderate_c = sum(1 for r in results if r["broadcast_payoff_confirmation_label"] == "moderate_broadcast_payoff_confirmation")
    weak_c = sum(1 for r in results if r["broadcast_payoff_confirmation_label"] == "weak_broadcast_payoff_confirmation")
    hidden_c = sum(1 for r in results if r["broadcast_payoff_confirmation_label"] == "possible_hidden_payoff_without_clear_broadcast_support")
    none_c = sum(1 for r in results if r["broadcast_payoff_confirmation_label"] == "no_meaningful_broadcast_confirmation")
    scores = [r["broadcast_payoff_confirmation_score"] for r in results]
    avg_s = sum(scores) / len(scores) if scores else 0.0
    max_s = max(scores) if scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {"total_events": len(results),
            "strong_broadcast_payoff_confirmation_count": strong_c,
            "moderate_broadcast_payoff_confirmation_count": moderate_c,
            "weak_broadcast_payoff_confirmation_count": weak_c,
            "possible_hidden_payoff_without_clear_broadcast_support_count": hidden_c,
            "no_meaningful_broadcast_confirmation_count": none_c,
            "avg_broadcast_payoff_confirmation_score": round(avg_s, 4),
            "max_broadcast_payoff_confirmation_score": round(max_s, 4),
            "boosted": boosted, "unchanged": unchanged, "ranked_lower": ranked_lower, "suppressed": suppressed},
        "config_used": {"broadcast_payoff_confirmation_enabled": config.broadcast_payoff_confirmation_enabled,
            "strong_broadcast_payoff_confirmation_threshold": config.strong_broadcast_payoff_confirmation_threshold,
            "moderate_broadcast_payoff_confirmation_threshold": config.moderate_broadcast_payoff_confirmation_threshold,
            "weak_broadcast_payoff_confirmation_threshold": config.weak_broadcast_payoff_confirmation_threshold},
        "blockers": [],
    }


def _infer_broadcast_payoff_for_event(
    *, event: dict[str, Any], ball_context: dict[str, Any], key_moment: dict[str, Any],
    attacking_phase: dict[str, Any], decisive_action: dict[str, Any], terminal_outcome: dict[str, Any],
    audio_envelope: list[float], replay_markers: list[dict[str, Any]], config: PipelineConfig,
) -> dict[str, Any]:
    event_id = str(event.get("event_id") or "")
    candidate_key = str(event.get("candidate_key", ""))
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec", event.get("window_start_sec", 0.0)))
    end_sec = float(event.get("end_sec", event.get("window_end_sec", 0.0)))
    original_event_score = float(event.get("final_score", 0.0) or 0.0)

    ball_context_label = str(ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear"))
    km_breakdown = key_moment.get("score_breakdown", {})
    if not isinstance(km_breakdown, dict): km_breakdown = {}
    da_score = float(decisive_action.get("decisive_action_score", 0.0) or 0.0)
    da_label = str(decisive_action.get("decisive_action_label", "non_decisive_or_unclear"))
    da_breakdown = decisive_action.get("decisive_action_breakdown", {})
    if not isinstance(da_breakdown, dict): da_breakdown = {}
    to_score = float(terminal_outcome.get("terminal_outcome_score", 0.0) or 0.0)
    to_label = str(terminal_outcome.get("terminal_outcome_label", "unresolved_or_ambiguous"))
    to_breakdown = terminal_outcome.get("terminal_outcome_signal_breakdown", {})
    if not isinstance(to_breakdown, dict): to_breakdown = {}
    ap_score = float(attacking_phase.get("attacking_phase_score", 0.0) or 0.0)

    # ── 7 Positive signals ────────────────────────────────────────────
    post_event_reaction = _post_event_reaction_signal(
        km_breakdown=km_breakdown, da_breakdown=da_breakdown,
        event_end=end_sec, audio_envelope=audio_envelope, event=event, config=config)

    replay_followthrough = _replay_followthrough_signal(
        event_end=end_sec, replay_markers=replay_markers, config=config)

    aftermath_linger = _aftermath_linger_signal(
        event_end=end_sec, replay_followthrough=replay_followthrough,
        post_event_reaction=post_event_reaction, replay_markers=replay_markers, config=config)

    terminal_to_payoff_alignment = _terminal_to_payoff_alignment_signal(
        to_label=to_label, to_score=to_score, da_score=da_score,
        post_event_reaction=post_event_reaction, replay_followthrough=replay_followthrough, config=config)

    danger_aftermath_confirmation = _danger_aftermath_confirmation_signal(
        ap_score=ap_score, da_score=da_score, to_score=to_score,
        post_event_reaction=post_event_reaction, replay_followthrough=replay_followthrough, config=config)

    audio_shape_confirmation = _audio_shape_confirmation_signal(
        event_end=end_sec, audio_envelope=audio_envelope, event=event, config=config)

    aftermath_consistency = _aftermath_consistency_signal(
        replay_followthrough=replay_followthrough, post_event_reaction=post_event_reaction,
        terminal_to_payoff_alignment=terminal_to_payoff_alignment, aftermath_linger=aftermath_linger,
        danger_aftermath_confirmation=danger_aftermath_confirmation, config=config)

    # ── 4 Penalties ───────────────────────────────────────────────────
    no_reaction_penalty = 0.0
    if post_event_reaction < 0.15:
        no_reaction_penalty = config.broadcast_payoff_no_reaction_penalty_max * (1.0 - post_event_reaction / 0.15)

    no_replay_penalty = 0.0
    replay_sensitivity = 1.0
    if to_label == "likely_shot_like_action":
        replay_sensitivity = config.broadcast_payoff_shot_like_replay_expectation_multiplier
    elif to_label == "likely_scramble_or_loose_box_resolution":
        replay_sensitivity = config.broadcast_payoff_scramble_replay_expectation_multiplier
    if replay_followthrough < 0.1 and replay_sensitivity > 0.5:
        no_replay_penalty = config.broadcast_payoff_no_replay_penalty_max * replay_sensitivity

    weak_terminal_outcome_penalty = 0.0
    if to_label in ("likely_clearance_or_deflection", "unresolved_or_ambiguous"):
        weak_terminal_outcome_penalty = config.broadcast_payoff_weak_terminal_outcome_penalty_max

    abrupt_reset_penalty = 0.0
    if aftermath_linger < 0.1 and replay_followthrough < 0.1 and post_event_reaction < 0.1:
        abrupt_reset_penalty = config.broadcast_payoff_abrupt_reset_penalty_max

    # ── Combine ───────────────────────────────────────────────────────
    raw_positive = (
        config.broadcast_payoff_post_event_reaction_weight * post_event_reaction +
        config.broadcast_payoff_replay_followthrough_weight * replay_followthrough +
        config.broadcast_payoff_aftermath_linger_weight * aftermath_linger +
        config.broadcast_payoff_terminal_to_payoff_alignment_weight * terminal_to_payoff_alignment +
        config.broadcast_payoff_danger_aftermath_confirmation_weight * danger_aftermath_confirmation +
        config.broadcast_payoff_audio_shape_confirmation_weight * audio_shape_confirmation +
        config.broadcast_payoff_aftermath_consistency_weight * aftermath_consistency
    )
    final_score = _clamp(raw_positive - no_reaction_penalty - no_replay_penalty -
                          weak_terminal_outcome_penalty - abrupt_reset_penalty)

    # ── Label ─────────────────────────────────────────────────────────
    label = _classify_broadcast_payoff(
        score=final_score, to_label=to_label, to_score=to_score,
        da_score=da_score, ap_score=ap_score, config=config)

    # ── Status impact ─────────────────────────────────────────────────
    status_impact = _compute_payoff_status_impact(final_score=final_score, label=label,
                                                    original_event_score=original_event_score, config=config)

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_payoff_rationale(
        event_id=event_id, event_type=event_type, score=final_score, label=label,
        post_event_reaction=post_event_reaction, replay_followthrough=replay_followthrough,
        aftermath_linger=aftermath_linger, terminal_to_payoff_alignment=terminal_to_payoff_alignment,
        danger_aftermath_confirmation=danger_aftermath_confirmation,
        audio_shape_confirmation=audio_shape_confirmation, aftermath_consistency=aftermath_consistency,
        no_reaction_penalty=no_reaction_penalty, no_replay_penalty=no_replay_penalty,
        weak_terminal_outcome_penalty=weak_terminal_outcome_penalty,
        abrupt_reset_penalty=abrupt_reset_penalty, ball_context_label=ball_context_label)

    breakdown = {
        "post_event_reaction_signal": round(post_event_reaction, 4),
        "replay_followthrough_signal": round(replay_followthrough, 4),
        "aftermath_linger_signal": round(aftermath_linger, 4),
        "terminal_to_payoff_alignment_signal": round(terminal_to_payoff_alignment, 4),
        "danger_aftermath_confirmation_signal": round(danger_aftermath_confirmation, 4),
        "audio_shape_confirmation_signal": round(audio_shape_confirmation, 4),
        "aftermath_consistency_signal": round(aftermath_consistency, 4),
    }
    penalties = {
        "no_reaction_penalty": round(no_reaction_penalty, 4),
        "no_replay_penalty": round(no_replay_penalty, 4),
        "weak_terminal_outcome_penalty": round(weak_terminal_outcome_penalty, 4),
        "abrupt_reset_penalty": round(abrupt_reset_penalty, 4),
    }

    return {
        "event_id": event_id, "candidate_key": candidate_key, "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "broadcast_payoff_confirmation_score": round(final_score, 4),
        "broadcast_payoff_confirmation_label": label, "status_impact": status_impact,
        "broadcast_payoff_signal_breakdown": breakdown,
        "broadcast_payoff_penalty_breakdown": penalties,
        "broadcast_payoff_rationale": rationale,
    }


# ---------------------------------------------------------------------------
# 7 Positive signals
# ---------------------------------------------------------------------------

def _post_event_reaction_signal(
    *, km_breakdown: dict, da_breakdown: dict, event_end: float,
    audio_envelope: list[float], event: dict, config: PipelineConfig,
) -> float:
    signals: list[float] = []
    km_reaction = float(km_breakdown.get("reaction_signal", 0.0) or 0.0)
    if km_reaction > 0.2: signals.append(km_reaction * 0.6)
    da_reaction = float(da_breakdown.get("reaction_confirmation_signal", 0.0) or 0.0)
    if da_reaction > 0.2: signals.append(da_reaction * 0.5)
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 1.5: signals.append(min(1.0, audio_spike / 4.0) * 0.4)
    if audio_envelope:
        start_idx = int(event_end * config.audio_step_sec)
        end_idx = int((event_end + 4.0) * config.audio_step_sec)
        end_idx = min(end_idx, len(audio_envelope))
        if start_idx < end_idx and start_idx >= 0:
            post = audio_envelope[start_idx:end_idx]
            if post:
                peak = max(abs(s) for s in post)
                avg = sum(abs(s) for s in post) / len(post)
                signals.append(min(1.0, (0.6 * peak + 0.4 * avg) / 1.0) * 0.5)
    return _clamp(max(signals)) if signals else 0.0


def _replay_followthrough_signal(
    *, event_end: float, replay_markers: list[dict], config: PipelineConfig,
) -> float:
    if not replay_markers: return 0.0
    best = 0.0
    replay_count = 0
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 0.0 <= gap <= 10.0:
            proximity = 1.0 - (gap / 10.0)
            best = max(best, proximity)
            replay_count += 1
        elif 10.0 < gap <= 20.0:
            best = max(best, 0.2)
    # Bonus for multiple replays
    if replay_count >= 2: best = min(1.0, best * 1.2)
    return _clamp(best)


def _aftermath_linger_signal(
    *, event_end: float, replay_followthrough: float, post_event_reaction: float,
    replay_markers: list[dict], config: PipelineConfig,
) -> float:
    signals: list[float] = []
    if replay_followthrough >= 0.3 and post_event_reaction >= 0.2:
        signals.append(0.4)
    # Replay linger: replays shortly after suggest broadcast stayed with moment
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        gap = rm_start - event_end
        if 1.0 <= gap <= 6.0:
            signals.append(0.3 + (1.0 - gap / 6.0) * 0.3)
    return _clamp(max(signals)) if signals else 0.0


def _terminal_to_payoff_alignment_signal(
    *, to_label: str, to_score: float, da_score: float,
    post_event_reaction: float, replay_followthrough: float, config: PipelineConfig,
) -> float:
    signals: list[float] = []
    # Shot-like + strong decisive + reaction
    if to_label == "likely_shot_like_action" and da_score >= 0.50 and post_event_reaction >= 0.2:
        signals.append(min(1.0, (to_score + da_score + post_event_reaction) / 3.0))
    # Scramble + danger/reaction
    elif to_label == "likely_scramble_or_loose_box_resolution" and post_event_reaction >= 0.2:
        signals.append(min(1.0, (to_score + post_event_reaction) / 2.0 * 0.8))
    # Cutback/final-pass + payoff confirmation
    elif to_label == "likely_cutback_or_final_pass" and replay_followthrough >= 0.2:
        signals.append(min(1.0, (to_score + replay_followthrough) / 2.0 * 0.7))
    # Cross-like + moderate replay/reaction
    elif to_label == "likely_cross_like_delivery" and (replay_followthrough >= 0.15 or post_event_reaction >= 0.15):
        signals.append(min(1.0, (to_score + max(replay_followthrough, post_event_reaction)) / 2.0 * 0.6))
    # Clearance/unresolved should NOT get alignment
    elif to_label in ("likely_clearance_or_deflection", "unresolved_or_ambiguous"):
        signals.append(0.0)
    return _clamp(max(signals)) if signals else 0.0


def _danger_aftermath_confirmation_signal(
    *, ap_score: float, da_score: float, to_score: float,
    post_event_reaction: float, replay_followthrough: float, config: PipelineConfig,
) -> float:
    if ap_score < 0.3 or da_score < 0.3 or to_score < 0.3:
        return 0.0  # Not dangerous enough to need aftermath confirmation
    # Reward: dangerous events that get proportional post-event confirmation
    danger_level = (ap_score + da_score + to_score) / 3.0
    confirmation_level = (post_event_reaction + replay_followthrough) / 2.0
    # Good alignment: high danger + high confirmation
    if danger_level >= 0.5 and confirmation_level >= 0.2:
        return _clamp(danger_level * 0.5 + confirmation_level * 0.5)
    # Danger without confirmation = low signal
    if danger_level >= 0.5 and confirmation_level < 0.2:
        return _clamp(danger_level * 0.3)
    return _clamp(confirmation_level * 0.4)


def _audio_shape_confirmation_signal(
    *, event_end: float, audio_envelope: list[float], event: dict, config: PipelineConfig,
) -> float:
    if not audio_envelope:
        return 0.0  # Graceful degradation
    sr = config.audio_step_sec
    # Pre-event audio (4 sec before end)
    pre_start = max(0, int((event_end - 4.0) * sr))
    pre_end = max(0, int(event_end * sr))
    # Post-event audio (4 sec after end)
    post_start = max(0, int(event_end * sr))
    post_end = min(len(audio_envelope), int((event_end + 4.0) * sr))

    pre_audio = audio_envelope[pre_start:pre_end] if pre_start < pre_end else []
    post_audio = audio_envelope[post_start:post_end] if post_start < post_end else []

    if not pre_audio or not post_audio:
        return 0.0

    pre_avg = sum(abs(s) for s in pre_audio) / len(pre_audio)
    post_peak = max(abs(s) for s in post_audio)
    post_avg = sum(abs(s) for s in post_audio) / len(post_audio)

    signals: list[float] = []
    # Post spike stronger than pre
    if post_peak > pre_avg * 1.3:
        signals.append(min(1.0, (post_peak - pre_avg) / max(pre_avg, 0.1)) * 0.5)
    # Broader crowd lift
    if post_avg > pre_avg * 1.2:
        signals.append(min(1.0, (post_avg - pre_avg) / max(pre_avg, 0.1)) * 0.4)
    return _clamp(max(signals)) if signals else 0.0


def _aftermath_consistency_signal(
    *, replay_followthrough: float, post_event_reaction: float,
    terminal_to_payoff_alignment: float, aftermath_linger: float,
    danger_aftermath_confirmation: float, config: PipelineConfig,
) -> float:
    """Consensus signal: do multiple sources agree something mattered after the event?"""
    signals = [replay_followthrough, post_event_reaction, terminal_to_payoff_alignment,
               aftermath_linger, danger_aftermath_confirmation]
    # Count how many signals are above threshold
    above_threshold = sum(1 for s in signals if s >= 0.2)
    if above_threshold >= 4:
        return _clamp(sum(signals) / len(signals) * 1.1)
    elif above_threshold >= 3:
        return _clamp(sum(signals) / len(signals) * 0.8)
    elif above_threshold >= 2:
        return _clamp(sum(signals) / len(signals) * 0.5)
    return _clamp(sum(signals) / len(signals) * 0.3)


# ---------------------------------------------------------------------------
# Penalties (computed inline in main function)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _classify_broadcast_payoff(
    *, score: float, to_label: str, to_score: float, da_score: float, ap_score: float,
    config: PipelineConfig,
) -> str:
    if score >= config.strong_broadcast_payoff_confirmation_threshold:
        return "strong_broadcast_payoff_confirmation"
    elif score >= config.moderate_broadcast_payoff_confirmation_threshold:
        return "moderate_broadcast_payoff_confirmation"
    elif score >= config.weak_broadcast_payoff_confirmation_threshold:
        return "weak_broadcast_payoff_confirmation"
    elif (to_score >= 0.50 and da_score >= 0.40 and ap_score >= 0.50 and
          score < config.weak_broadcast_payoff_confirmation_threshold and score >= 0.15):
        # Strong football evidence but weak broadcast confirmation
        return "possible_hidden_payoff_without_clear_broadcast_support"
    else:
        return "no_meaningful_broadcast_confirmation"


def _compute_payoff_status_impact(
    *, final_score: float, label: str, original_event_score: float, config: PipelineConfig,
) -> str:
    if label == "strong_broadcast_payoff_confirmation":
        return "boosted"
    elif label == "moderate_broadcast_payoff_confirmation":
        return "boosted"
    elif label == "weak_broadcast_payoff_confirmation":
        return "unchanged"
    elif label == "possible_hidden_payoff_without_clear_broadcast_support":
        return "unchanged"
    else:
        if original_event_score < config.weak_broadcast_payoff_confirmation_threshold:
            return "already_below"
        return "ranked_lower"


def _build_payoff_rationale(
    *, event_id: str, event_type: str, score: float, label: str,
    post_event_reaction: float, replay_followthrough: float, aftermath_linger: float,
    terminal_to_payoff_alignment: float, danger_aftermath_confirmation: float,
    audio_shape_confirmation: float, aftermath_consistency: float,
    no_reaction_penalty: float, no_replay_penalty: float,
    weak_terminal_outcome_penalty: float, abrupt_reset_penalty: float,
    ball_context_label: str,
) -> str:
    parts = [
        f"Event {event_id} ({event_type}): broadcast_payoff_score={score:.3f}, label={label}",
    ]
    top_signals = sorted([
        ("post_event_reaction", post_event_reaction), ("replay_followthrough", replay_followthrough),
        ("aftermath_linger", aftermath_linger), ("terminal_payoff_alignment", terminal_to_payoff_alignment),
        ("danger_aftermath", danger_aftermath_confirmation), ("audio_shape", audio_shape_confirmation),
        ("aftermath_consistency", aftermath_consistency),
    ], key=lambda x: -x[1])[:3]
    parts.append("Top signals: " + ", ".join(f"{n}={v:.3f}" for n, v in top_signals))
    penalties = []
    if no_reaction_penalty > 0.01: penalties.append(f"no_reaction={no_reaction_penalty:.3f}")
    if no_replay_penalty > 0.01: penalties.append(f"no_replay={no_replay_penalty:.3f}")
    if weak_terminal_outcome_penalty > 0.01: penalties.append(f"weak_terminal={weak_terminal_outcome_penalty:.3f}")
    if abrupt_reset_penalty > 0.01: penalties.append(f"abrupt_reset={abrupt_reset_penalty:.3f}")
    if penalties: parts.append("Penalties: " + ", ".join(penalties))
    parts.append(f"Ball context: {ball_context_label}")
    if label in ("strong_broadcast_payoff_confirmation", "moderate_broadcast_payoff_confirmation"):
        parts.append("Note: This is heuristic broadcast payoff confirmation, not goal detection, "
                      "replay understanding, commentary understanding, or semantic broadcast intelligence.")
    elif label == "no_meaningful_broadcast_confirmation":
        parts.append("Note: Low score means available heuristic confirmation signals did not indicate "
                      "meaningful broadcast payoff behavior after the event.")
    return "; ".join(parts)


def _disabled_batch_result(events):
    results = []
    for e in events:
        eid = str(e.get("event_id", "")); etype = str(e.get("event_type", ""))
        orig = float(e.get("final_score", 0.0) or 0.0)
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "event_type": etype, "original_event_score": round(orig, 4),
            "broadcast_payoff_confirmation_score": 0.0,
            "broadcast_payoff_confirmation_label": "no_meaningful_broadcast_confirmation",
            "status_impact": "unchanged",
            "broadcast_payoff_signal_breakdown": {
                "post_event_reaction_signal": 0.0, "replay_followthrough_signal": 0.0,
                "aftermath_linger_signal": 0.0, "terminal_to_payoff_alignment_signal": 0.0,
                "danger_aftermath_confirmation_signal": 0.0, "audio_shape_confirmation_signal": 0.0,
                "aftermath_consistency_signal": 0.0},
            "broadcast_payoff_penalty_breakdown": {
                "no_reaction_penalty": 0.0, "no_replay_penalty": 0.0,
                "weak_terminal_outcome_penalty": 0.0, "abrupt_reset_penalty": 0.0},
            "broadcast_payoff_rationale": f"Event {eid} ({etype}): broadcast payoff confirmation disabled. All signals 0.0.",
        })
    return {"events": results,
        "summary": {"total_events": len(results), "strong_broadcast_payoff_confirmation_count": 0,
            "moderate_broadcast_payoff_confirmation_count": 0, "weak_broadcast_payoff_confirmation_count": 0,
            "possible_hidden_payoff_without_clear_broadcast_support_count": 0,
            "no_meaningful_broadcast_confirmation_count": len(results),
            "avg_broadcast_payoff_confirmation_score": 0.0, "max_broadcast_payoff_confirmation_score": 0.0,
            "boosted": 0, "unchanged": len(results), "ranked_lower": 0, "suppressed": 0},
        "config_used": {"broadcast_payoff_confirmation_enabled": False},
        "blockers": [{"reason": "broadcast_payoff_confirmation_disabled"}]}


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
