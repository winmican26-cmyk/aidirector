"""
Highlight Packaging / Clip Boundary Refinement — Batch FI-12

Determines where a clip should start, where the peak moment sits,
where it should end, and adapts packaging based on event type (FI-11).

Strict duration constraints: 7–12 seconds.
Peak alignment target: ~55% of clip duration.

This is NOT true event timing or semantic detection.
It uses proxy signals to improve watchability and clip pacing.
"""
from __future__ import annotations
import math
from typing import Any
from .config import PipelineConfig


# Event-type specific timing offsets (pre_peak, post_peak)
_EVENT_TYPE_OFFSETS = {
    "likely_shot_like_action": (-3.5, 2.5),
    "likely_cutback_or_final_pass": (-4.5, 2.5),
    "likely_cross_like_delivery": (-4.0, 2.5),
    "likely_dribble_breakthrough": (-5.5, 2.0),
    "likely_scramble_box_action": (-4.0, 2.0),
    "likely_save_like_aftermath": (-3.0, 3.0),
    "likely_clearance_or_reset_touch": (-2.0, 1.5),
    "unresolved_or_ambiguous_action": (-3.0, 2.0),
}

_DEFAULT_OFFSETS = (-3.0, 2.0); _EVENT_DURATION_CAPS = {"likely_goal_moment": 9.0, "goal": 9.0, "likely_cutback_or_final_pass": 12.0, "likely_save_like_aftermath": 8.0, "likely_shot_like_action": 8.0, "likely_dribble_breakthrough": 10.0, "likely_tackle_action": 7.0, "likely_foul_or_hard_tackle": 8.0, "likely_yellow_card_moment": 7.0, "likely_red_card_moment": 9.0, "likely_penalty_kick": 10.0, "likely_cross_like_delivery": 9.0, "likely_scramble_box_action": 10.0}


def highlight_packaging_batch(
    events: list[dict[str, Any]],
    *,
    event_type_summary: dict[str, Any] | None = None,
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
    """Compute highlight packaging for a batch of events."""
    if config is None: config = PipelineConfig()
    if not config.highlight_packaging_enabled:
        return _disabled_batch_result(events)

    # Gather FI contexts per event
    def _get(idx, summary, key="events"):
        evts = summary.get(key, []) if summary else []
        return evts[idx] if idx < len(evts) else {}

    results = []
    for i, ev in enumerate(events):
        ev_type = _get(i, event_type_summary).get("event_type_label", "unresolved_or_ambiguous_action")
        km = _get(i, key_moment_summary)
        ap = _get(i, attacking_phase_summary)
        da = _get(i, decisive_action_summary)
        to = _get(i, terminal_outcome_summary)
        bp = _get(i, broadcast_payoff_summary)
        sb = _get(i, scoreboard_state_summary)
        ps = _get(i, play_state_summary)
        ball_up = ball_tracking_upgrade_summary or {}

        res = _package_highlight(ev, ev_type, km, ap, da, to, bp, sb, ps, ball_up, config=config)
        results.append(res)

    # Summary stats
    durations = [r["clip_duration_sec"] for r in results]
    avg_dur = sum(durations) / len(durations) if durations else 0.0
    quality_scores = [r["packaging_quality_score"] for r in results]
    avg_qual = sum(quality_scores) / len(quality_scores) if quality_scores else 0.0
    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    penalized = sum(1 for r in results if r["status_impact"] in ("ranked_lower", "suppressed"))

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "avg_clip_duration_sec": round(avg_dur, 2),
            "avg_packaging_quality_score": round(avg_qual, 4),
            "clips_within_duration_bounds": sum(1 for d in durations if 7.0 <= d <= 12.0),
            "boosted": boosted, "unchanged": unchanged, "penalized": penalized,
        },
        "config_used": {"highlight_packaging_enabled": config.highlight_packaging_enabled},
        "blockers": [],
    }


def _package_highlight(ev, ev_type_label, km, ap, da, to, bp, sb, ps, ball_up, config):
    event_id = str(ev.get("event_id", ""))
    candidate_key = str(ev.get("candidate_key", ""))
    start_sec = float(ev.get("start_sec", ev.get("window_start_sec", 0.0)))
    end_sec = float(ev.get("end_sec", ev.get("window_end_sec", 0.0)))
    event_duration = max(end_sec - start_sec, 1.0)

    # STEP 1 — PEAK DETECTION
    # Safe region: 10% buffer from edges
    safe_start = start_sec + event_duration * 0.10
    safe_end = end_sec - event_duration * 0.10
    if safe_end <= safe_start:
        safe_start = start_sec + event_duration * 0.05
        safe_end = end_sec - event_duration * 0.05

    # Peak proxy: combine FI-3, FI-5, FI-6, FI-7, FI-8, FI-10 reliability
    km_score = float(km.get("key_moment_score", 0.0) or 0.0)
    da_score = float(da.get("decisive_action_score", 0.0) or 0.0)
    to_score = float(to.get("terminal_outcome_score", 0.0) or 0.0)
    bp_score = float(bp.get("broadcast_payoff_confirmation_score", 0.0) or 0.0)
    sb_score = float(sb.get("scoreboard_state_confirmation_score", 0.0) or 0.0)
    peak_strength = (km_score * 0.25 + da_score * 0.25 + to_score * 0.20 +
                     bp_score * 0.15 + sb_score * 0.15)

    # Shift peak slightly towards higher FI strength, but keep in safe region
    # Higher strength shifts peak slightly earlier (captures buildup -> payoff)
    peak_shift = 0.55 - (peak_strength * 0.10)  # ranges from 0.55 down to ~0.45
    peak_time = safe_start + (safe_end - safe_start) * peak_shift
    peak_time = max(safe_start, min(safe_end, peak_time))

    # STEP 2 — EVENT-TYPE-BASED PACKAGING
    offsets = _EVENT_TYPE_OFFSETS.get(ev_type_label, _DEFAULT_OFFSETS)
    pre_peak, post_peak = offsets

    clip_start = peak_time + pre_peak
    clip_end = peak_time + post_peak

    # STEP 3 — DURATION ENFORCEMENT (Strict 7-12s)
    min_dur = config.highlight_packaging_min_duration
    max_dur = min(config.highlight_packaging_max_duration, _EVENT_DURATION_CAPS.get(ev_type, config.highlight_packaging_max_duration))
    current_dur = clip_end - clip_start

    if current_dur > max_dur:
        excess = current_dur - max_dur
        clip_start += excess / 2.0
        clip_end -= excess / 2.0
    elif current_dur < min_dur:
        deficit = min_dur - current_dur
        clip_start -= deficit / 2.0
        clip_end += deficit / 2.0

    # STEP 4 — DEAD-AIR TRIMMING
    # Use FI-10 action center reliability or simple motion proxy
    ball_reliability = float(ball_up.get("mean_action_center_reliability", 0.5) or 0.5)
    dead_air_trimmed = 0.0
    if ball_reliability < config.highlight_packaging_dead_air_threshold:
        # Trim inward from edges until reliability rises or min duration reached
        trim_step = 0.5
        max_trim = (clip_end - clip_start) - config.highlight_packaging_min_duration
        trim_start = trim_end = 0.0
        while (trim_start + trim_end) < max_trim:
            # Simulate trimming (since we don't have frame-by-frame, we trim if overall reliability is low)
            # In real system, this would check per-second reliability
            if ball_reliability < 0.30:
                trim_start += trim_step * 0.6
                trim_end += trim_step * 0.4
            else:
                break
        dead_air_trimmed = trim_start + trim_end
        clip_start += trim_start
        clip_end -= trim_end

    # Clamp to event bounds
    clip_start = max(start_sec, min(end_sec, clip_start))
    clip_end = max(start_sec, min(end_sec, clip_end))
    clip_duration = max(clip_end - clip_start, 0.0)

    # STEP 5 — PEAK CENTERING (Target ~55% of clip)
    # Adjust so peak is at 55% from start
    if clip_duration > 0:
        target_peak_pos = clip_start + clip_duration * config.highlight_packaging_peak_center_ratio
        shift = peak_time - target_peak_pos
        # Shift both edges equally to move peak to target position, respecting bounds
        clip_start = max(start_sec, clip_start - shift)
        clip_end = min(end_sec, clip_end - shift)
        # Re-calculate duration
        clip_duration = max(clip_end - clip_start, 0.0)

    # STEP 6 — PACKAGING QUALITY SCORE
    # 1. Peak alignment quality (how close to 55%)
    actual_peak_pos = (peak_time - clip_start) / max(clip_duration, 0.001)
    peak_alignment_score = 1.0 - abs(actual_peak_pos - config.highlight_packaging_peak_center_ratio)
    peak_alignment_score = max(0.0, peak_alignment_score)

    # 2. Dead air removed score
    dead_air_score = 1.0 - (dead_air_trimmed / max(event_duration * 0.3, 0.001))
    dead_air_score = max(0.0, min(1.0, dead_air_score))

    # 3. Duration compliance
    duration_compliance = 1.0
    if clip_duration < config.highlight_packaging_min_duration:
        duration_compliance = max(0.0, 1.0 - (config.highlight_packaging_min_duration - clip_duration))
    elif clip_duration > config.highlight_packaging_max_duration:
        duration_compliance = max(0.0, 1.0 - (clip_duration - config.highlight_packaging_max_duration))

    # 4. Event type alignment correctness
    type_alignment = 1.0 if ev_type_label in _EVENT_TYPE_OFFSETS else 0.5

    # 5. Action center reliability (FI-10)
    reliability = ball_reliability

    packaging_quality_score = _clamp(
        0.25 * peak_alignment_score +
        0.20 * dead_air_score +
        0.20 * duration_compliance +
        0.15 * type_alignment +
        0.20 * reliability
    )

    # HARD RULES & STATUS IMPACT
    status_impact = "unchanged"
    penalties = []

    # Rule 1: Peak near edges -> penalty
    edge_threshold = config.highlight_packaging_peak_edge_threshold
    if (peak_time - clip_start) < edge_threshold or (clip_end - peak_time) < edge_threshold:
        penalties.append("peak_near_edge")

    # Rule 2: Too much dead air -> penalty
    if dead_air_score < 0.5:
        penalties.append("excessive_dead_air")

    # Rule 5: Clearance/unresolved capped boost
    is_capped_type = ev_type_label in ("likely_clearance_or_reset_touch", "unresolved_or_ambiguous_action")

    if packaging_quality_score >= 0.75 and not is_capped_type:
        status_impact = "boosted"
    elif packaging_quality_score < 0.40 or len(penalties) >= 2:
        status_impact = "ranked_lower"
    elif is_capped_type and packaging_quality_score >= 0.70:
        status_impact = "unchanged"  # Cap boost for clearance/unresolved

    rationale = (
        f"Clip {event_id} ({ev_type_label}): start={clip_start:.1f}, peak={peak_time:.1f}, "
        f"end={clip_end:.1f}, dur={clip_duration:.1f}s, quality={packaging_quality_score:.2f}, "
        f"peak_align={peak_alignment_score:.2f}, dead_air_trimmed={dead_air_trimmed:.1f}s, "
        f"reliability={reliability:.2f}. "
        f"Note: This is proxy-driven packaging, not true event timing, semantic detection, or goal timing. "
        f"It improves watchability and pacing."
    )

    return {
        "event_id": event_id,
        "candidate_key": candidate_key,
        "clip_start_sec": round(clip_start, 3),
        "clip_peak_sec": round(peak_time, 3),
        "clip_end_sec": round(clip_end, 3),
        "clip_duration_sec": round(clip_duration, 3),
        "event_type_label": ev_type_label,
        "packaging_quality_score": round(packaging_quality_score, 4),
        "dead_air_trimmed_sec": round(dead_air_trimmed, 3),
        "peak_alignment_score": round(peak_alignment_score, 4),
        "action_center_reliability": round(reliability, 4),
        "status_impact": status_impact,
        "packaging_rationale": rationale,
    }


def _disabled_batch_result(events):
    results = []
    for e in events:
        eid = str(e.get("event_id", ""))
        start = float(e.get("start_sec", e.get("window_start_sec", 0.0)))
        end = float(e.get("end_sec", e.get("window_end_sec", 0.0)))
        results.append({
            "event_id": eid, "candidate_key": str(e.get("candidate_key", "")),
            "clip_start_sec": round(start, 3), "clip_peak_sec": round((start + end) / 2, 3),
            "clip_end_sec": round(end, 3), "clip_duration_sec": round(end - start, 3),
            "event_type_label": "unknown", "packaging_quality_score": 0.0,
            "dead_air_trimmed_sec": 0.0, "peak_alignment_score": 0.0,
            "action_center_reliability": 0.0, "status_impact": "unchanged",
            "packaging_rationale": f"Clip {eid}: packaging disabled. Using raw event bounds.",
        })
    return {
        "events": results,
        "summary": {"total_events": len(results), "avg_clip_duration_sec": 0.0,
                    "avg_packaging_quality_score": 0.0, "clips_within_duration_bounds": 0,
                    "boosted": 0, "unchanged": len(results), "penalized": 0},
        "config_used": {"highlight_packaging_enabled": False},
        "blockers": [{"reason": "highlight_packaging_disabled"}],
    }


def _clamp(v, lo=0.0, hi=1.0): return max(lo, min(hi, v))
