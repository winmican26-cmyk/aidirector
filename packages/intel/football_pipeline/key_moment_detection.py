"""
Key Moment Detection — Batch FI-3

Answers: "Was the ball doing something important enough to look like
a real key football moment?"

This layer scores event windows using only signals already available or
derivable from:
- FI-1 ball tracking
- FI-1 ball event context
- FI-2 ball-aware event quality
- existing dribble/build-up/payoff windows
- existing audio / motion / structure / replay / payoff-adjacency signals

Produces per-event:
  - key_moment_score: float [0.0, 1.0]
  - key_moment_label: strong_key_moment | moderate_key_moment | weak_key_moment | not_key_moment
  - score_breakdown with explicit components
  - rationale string
  - downstream_effect field
  - status_impact field
"""
from __future__ import annotations

import math
from typing import Any

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def detect_key_moment_for_event(
    event: dict[str, Any],
    *,
    ball_context: dict[str, Any] | None = None,
    ball_aware_event_quality: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Detect key-moment score for a single event.

    Parameters
    ----------
    event : dict
        Event dict containing at least: event_id, event_type, final_score,
        and optionally: start_sec, end_sec, score_breakdown, event_structure,
        audio_spike, motion_intensity, is_build_up_candidate,
        is_dribble_candidate, etc.
    ball_context : dict, optional
        FI-1 ball context for this event.
    ball_aware_event_quality : dict, optional
        FI-2 ball-aware event quality result for this event.
    config : PipelineConfig, optional
    payoff_events : list, optional
        Other events detected as payoffs (goal/reaction anchors) for
        temporal proximity computation.
    replay_markers : list, optional
        Replay-like segments detected in the broadcast.
    audio_signal : list, optional
        Audio intensity envelope for reaction analysis.
    audio_sample_rate : float
        Samples per second for the audio_signal.

    Returns
    -------
    dict
        key_moment_score, key_moment_label, score_breakdown, rationale,
        status_impact, downstream_effect, original_event_score,
        ball_support_score.
    """
    if config is None:
        config = PipelineConfig()

    if ball_context is None:
        ball_context = {}
    if ball_aware_event_quality is None:
        ball_aware_event_quality = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.key_moment_detection_enabled:
        return _disabled_result(event)

    # ── Extract event timing ──────────────────────────────────────────
    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("event_type") or "")
    start_sec = float(event.get("start_sec") or event.get("window_start_sec", 0.0))
    end_sec = float(event.get("end_sec") or event.get("window_end_sec", 0.0))
    event_duration = max(end_sec - start_sec, 0.001)
    event_mid = (start_sec + end_sec) / 2.0

    original_event_score = float(event.get("final_score", 0.0) or 0.0)
    ball_support_score = float(ball_aware_event_quality.get("ball_support_score", 0.0) or 0.0)

    # ── Ball track positions (if available in ball_context) ───────────
    ball_positions = ball_context.get("ball_positions", [])
    ball_context_label = str(
        ball_context.get("ball_context", ball_context).get("ball_context_label", "ball_missing_or_unclear")
    )

    # ── Compute sub-signals ───────────────────────────────────────────
    ball_velocity_signal = _compute_ball_velocity_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        config=config,
    )

    direction_change_signal = _compute_ball_direction_change_signal(
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        config=config,
    )

    payoff_proximity_signal = _compute_payoff_proximity_signal(
        event_mid=event_mid,
        event_duration=event_duration,
        payoff_events=payoff_events,
        config=config,
    )

    reaction_signal = _compute_reaction_signal(
        event=event,
        event_mid=event_mid,
        event_end=end_sec,
        payoff_events=payoff_events,
        replay_markers=replay_markers,
        config=config,
    )

    replay_proximity_signal = _compute_replay_proximity_signal(
        event_mid=event_mid,
        event_end=end_sec,
        replay_markers=replay_markers,
        config=config,
    )

    buildup_shape_signal = _compute_buildup_shape_signal(
        event=event,
        event_mid=event_mid,
        payoff_events=payoff_events,
        config=config,
    )

    box_proximity_proxy_signal = _compute_box_proximity_proxy_signal(
        event=event,
        ball_positions=ball_positions,
        event_start=start_sec,
        event_end=end_sec,
        config=config,
    )

    audio_reaction_signal = _compute_audio_reaction_signal(
        event_mid=event_mid,
        event_end=end_sec,
        audio_signal=audio_signal,
        audio_sample_rate=audio_sample_rate,
        event_audio_spike=float(event.get("audio_spike", 0.0) or 0.0),
        config=config,
    )

    # ── Combine into raw positive score ───────────────────────────────
    raw_positive, score_breakdown = _compute_key_moment_score(
        ball_velocity_signal=ball_velocity_signal,
        direction_change_signal=direction_change_signal,
        payoff_proximity_signal=payoff_proximity_signal,
        reaction_signal=reaction_signal,
        replay_proximity_signal=replay_proximity_signal,
        buildup_shape_signal=buildup_shape_signal,
        box_proximity_proxy_signal=box_proximity_proxy_signal,
        audio_reaction_signal=audio_reaction_signal,
        ball_context_label=ball_context_label,
        ball_support_score=ball_support_score,
        event_type=event_type,
        event=event,
        config=config,
    )

    # ── Classify ──────────────────────────────────────────────────────
    key_moment_label = _classify_key_moment(
        score=raw_positive,
        config=config,
    )

    # ── Rationale ─────────────────────────────────────────────────────
    rationale = _build_key_moment_rationale(
        event_id=event_id,
        event_type=event_type,
        key_moment_label=key_moment_label,
        key_moment_score=raw_positive,
        score_breakdown=score_breakdown,
        ball_context_label=ball_context_label,
        ball_support_score=ball_support_score,
    )

    # ── Status impact & downstream effect ─────────────────────────────
    status_impact, downstream_effect = _compute_downstream_effects(
        key_moment_score=raw_positive,
        original_event_score=original_event_score,
        key_moment_label=key_moment_label,
        config=config,
    )

    return {
        "event_id": event_id,
        "event_type": event_type,
        "original_event_score": round(original_event_score, 4),
        "ball_support_score": round(ball_support_score, 4),
        "key_moment_score": round(raw_positive, 4),
        "key_moment_label": key_moment_label,
        "score_breakdown": score_breakdown,
        "status_impact": status_impact,
        "downstream_effect": downstream_effect,
        "rationale": rationale,
    }


def detect_key_moment_batch(
    events: list[dict[str, Any]],
    *,
    ball_event_context_summary: dict[str, Any] | None = None,
    ball_aware_event_quality_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    payoff_events: list[dict[str, Any]] | None = None,
    replay_markers: list[dict[str, Any]] | None = None,
    audio_signal: list[float] | None = None,
    audio_sample_rate: float = 2.0,
) -> dict[str, Any]:
    """Run key moment detection for a batch of events.

    Parameters
    ----------
    events : list[dict]
        List of event dicts.
    ball_event_context_summary : dict, optional
        FI-1 ball event context summary (contains event_contexts list).
    ball_aware_event_quality_summary : dict, optional
        FI-2 ball-aware event quality summary (contains events list).
    config : PipelineConfig, optional
    payoff_events : list, optional
        Events detected as payoffs for proximity computation.
    replay_markers : list, optional
        Replay segments detected in the broadcast.
    audio_signal : list, optional
        Audio intensity envelope.
    audio_sample_rate : float
        Samples per second for audio_signal.

    Returns
    -------
    dict
        events: list of per-event key moment results
        summary: aggregate stats
        blockers: list of blocker strings
    """
    if config is None:
        config = PipelineConfig()

    if ball_event_context_summary is None:
        ball_event_context_summary = {}
    if ball_aware_event_quality_summary is None:
        ball_aware_event_quality_summary = {}
    if payoff_events is None:
        payoff_events = []
    if replay_markers is None:
        replay_markers = []
    if audio_signal is None:
        audio_signal = []

    # ── Guard: feature disabled ────────────────────────────────────────
    if not config.key_moment_detection_enabled:
        return _disabled_batch_result(events)

    # Build lookups: event index → ball_context, ball_aware_quality
    ball_event_contexts = ball_event_context_summary.get("event_contexts", [])
    ball_aware_events = ball_aware_event_quality_summary.get("events", [])

    results: list[dict[str, Any]] = []
    for idx, event in enumerate(events):
        bc = ball_event_contexts[idx] if idx < len(ball_event_contexts) else {}
        baq = ball_aware_events[idx] if idx < len(ball_aware_events) else {}

        result = detect_key_moment_for_event(
            event=event,
            ball_context=bc,
            ball_aware_event_quality=baq,
            config=config,
            payoff_events=payoff_events,
            replay_markers=replay_markers,
            audio_signal=audio_signal,
            audio_sample_rate=audio_sample_rate,
        )
        results.append(result)

    # ── Aggregate stats ───────────────────────────────────────────────
    strong_count = sum(1 for r in results if r["key_moment_label"] == "strong_key_moment")
    moderate_count = sum(1 for r in results if r["key_moment_label"] == "moderate_key_moment")
    weak_count = sum(1 for r in results if r["key_moment_label"] == "weak_key_moment")
    not_count = sum(1 for r in results if r["key_moment_label"] == "not_key_moment")

    scores = [r["key_moment_score"] for r in results]
    avg_score = sum(scores) / len(scores) if scores else 0.0
    max_score = max(scores) if scores else 0.0
    min_score = min(scores) if scores else 0.0

    boosted = sum(1 for r in results if r["status_impact"] == "boosted")
    unchanged = sum(1 for r in results if r["status_impact"] == "unchanged")
    ranked_lower = sum(1 for r in results if r["status_impact"] == "ranked_lower")
    suppressed = sum(1 for r in results if r["status_impact"] == "suppressed")

    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "strong_key_moment_count": strong_count,
            "moderate_key_moment_count": moderate_count,
            "weak_key_moment_count": weak_count,
            "not_key_moment_count": not_count,
            "avg_key_moment_score": round(avg_score, 4),
            "max_key_moment_score": round(max_score, 4),
            "min_key_moment_score": round(min_score, 4),
            "boosted": boosted,
            "unchanged": unchanged,
            "ranked_lower": ranked_lower,
            "suppressed": suppressed,
        },
        "config_used": {
            "key_moment_detection_enabled": config.key_moment_detection_enabled,
            "strong_key_moment_threshold": config.strong_key_moment_threshold,
            "moderate_key_moment_threshold": config.moderate_key_moment_threshold,
            "minimum_key_moment_score": config.minimum_key_moment_score,
        },
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# Sub-signal computations
# ---------------------------------------------------------------------------


def _compute_ball_velocity_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    config: PipelineConfig,
) -> float:
    """Compute ball velocity signal [0,1] from ball track positions
    overlapping the event window.

    Heuristic: use per-frame movement magnitude; normalize by a cap.
    <2 points => 0.0
    """
    if not ball_positions:
        return 0.0

    # Filter positions within event window
    overlapping = [
        p for p in ball_positions
        if event_start <= (p.get("time_sec", p.get("frame_idx", 0) / max(config.sample_fps, 1.0))) <= event_end
    ]

    # Also try frame_idx-based filtering
    if len(overlapping) < 2:
        fps = max(config.sample_fps, 1.0)
        start_frame = event_start * fps
        end_frame = event_end * fps
        overlapping = [
            p for p in ball_positions
            if start_frame <= p.get("frame_idx", 0) <= end_frame
        ]

    if len(overlapping) < 2:
        return 0.0

    # Sort by time or frame index
    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Compute average step distance
    step_distances: list[float] = []
    for i in range(1, len(overlapping)):
        x0 = float(overlapping[i - 1].get("x", 0.0))
        y0 = float(overlapping[i - 1].get("y", 0.0))
        x1 = float(overlapping[i].get("x", 0.0))
        y1 = float(overlapping[i].get("y", 0.0))
        dist = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2)
        step_distances.append(dist)

    if not step_distances:
        return 0.0

    avg_step = sum(step_distances) / len(step_distances)
    max_step = max(step_distances)

    # Normalize: heuristic cap at ~50 pixels per step is "strong"
    velocity_cap = 50.0
    normalized_avg = min(1.0, avg_step / velocity_cap)
    normalized_max = min(1.0, max_step / velocity_cap)

    # Use both: 60% average, 40% peak
    signal = 0.6 * normalized_avg + 0.4 * normalized_max
    return _clamp(signal)


def _compute_ball_direction_change_signal(
    *,
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    config: PipelineConfig,
) -> float:
    """Compute direction change signal [0,1].

    Measure whether ball direction changed meaningfully during the event.
    Insufficient points => 0.0
    """
    if not ball_positions:
        return 0.0

    fps = max(config.sample_fps, 1.0)
    start_frame = event_start * fps
    end_frame = event_end * fps

    overlapping = [
        p for p in ball_positions
        if start_frame <= p.get("frame_idx", 0) <= end_frame
    ]

    # Also try time_sec
    if len(overlapping) < 3:
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if len(overlapping) < 3:
        return 0.0

    overlapping.sort(key=lambda p: p.get("time_sec", p.get("frame_idx", 0)))

    # Compute direction vectors between consecutive positions
    vectors: list[tuple[float, float]] = []
    for i in range(1, len(overlapping)):
        dx = float(overlapping[i].get("x", 0.0)) - float(overlapping[i - 1].get("x", 0.0))
        dy = float(overlapping[i].get("y", 0.0)) - float(overlapping[i - 1].get("y", 0.0))
        vectors.append((dx, dy))

    if len(vectors) < 2:
        return 0.0

    # Compute angular changes between consecutive direction vectors
    angle_changes: list[float] = []
    for i in range(1, len(vectors)):
        v0 = vectors[i - 1]
        v1 = vectors[i]
        mag0 = math.sqrt(v0[0] ** 2 + v0[1] ** 2)
        mag1 = math.sqrt(v1[0] ** 2 + v1[1] ** 2)

        if mag0 < 1.0 or mag1 < 1.0:
            # Too small to compute meaningful angle
            continue

        # Cosine similarity
        dot = v0[0] * v1[0] + v0[1] * v1[1]
        cos_sim = dot / (mag0 * mag1)
        cos_sim = _clamp(cos_sim, -1.0, 1.0)

        # Angle change in radians (0 = same direction, pi = opposite)
        angle = math.acos(cos_sim)
        angle_changes.append(angle / math.pi)  # normalize to [0, 1]

    if not angle_changes:
        return 0.0

    # Meaningful direction change: not too little (straight line),
    # not too much (erratic noise). Sweet spot around 0.2-0.6.
    avg_angle_change = sum(angle_changes) / len(angle_changes)
    std_angle_change = (
        math.sqrt(sum((a - avg_angle_change) ** 2 for a in angle_changes) / len(angle_changes))
        if len(angle_changes) > 1 else 0.0
    )

    # Reward controlled direction change (turns, passes, shots)
    # Penalize pure straight-line (0) and erratic noise (high std)
    direction_score = avg_angle_change
    # Penalize erratic behavior
    erratic_penalty = min(0.5, std_angle_change * 2.0)
    signal = max(0.0, direction_score - erratic_penalty)

    return _clamp(signal)


def _compute_payoff_proximity_signal(
    *,
    event_mid: float,
    event_duration: float,
    payoff_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Compute payoff proximity signal [0,1].

    If the event is temporally close to an already-detected payoff/reaction/
    replay anchor, boost it. Closer temporal relation = higher signal.
    """
    if not payoff_events:
        return 0.0

    min_distance_sec = float("inf")

    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        pe_end = float(pe.get("end_sec", pe.get("window_end_sec", 0.0)))
        pe_mid = (pe_start + pe_end) / 2.0

        distance = abs(event_mid - pe_mid)
        min_distance_sec = min(min_distance_sec, distance)

    if min_distance_sec == float("inf") or min_distance_sec < 0:
        return 0.0

    # Exponential decay: very close (<2s) = 1.0, moderate (5s) = ~0.6,
    # far (15s+) = near 0
    scale = 5.0  # seconds
    signal = math.exp(-min_distance_sec / scale)

    return _clamp(signal)


def _compute_reaction_signal(
    *,
    event: dict[str, Any],
    event_mid: float,
    event_end: float,
    payoff_events: list[dict[str, Any]],
    replay_markers: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Compute reaction signal [0,1].

    Whether the window is followed or surrounded by strong reaction structure.
    Uses: audio spike after event, replay shortly after, structural
    payoff-after-buildup, window ending near payoff boundary.
    """
    signals: list[float] = []

    # Signal 1: event has its own reaction/post-event markers
    event_structure = event.get("event_structure", event.get("score_breakdown", {}))
    if isinstance(event_structure, dict):
        reaction_val = float(event_structure.get("reaction", 0.0) or 0.0)
        signals.append(reaction_val)

    # Signal 2: replay shortly after event
    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        rm_end = float(rm.get("end_sec", rm.get("window_end_sec", 0.0)))

        # Replay starts within 8 seconds after event ends
        gap = rm_start - event_end
        if 0.0 <= gap <= 8.0:
            proximity = 1.0 - (gap / 8.0)
            signals.append(proximity)

    # Signal 3: event is classified as build_up that leads to payoff
    is_buildup = str(event.get("event_type", "")).lower() in (
        "build_up_candidate", "build_up_sequence",
    )
    is_dribble = str(event.get("event_type", "")).lower() in (
        "dribble_sequence_candidate", "dribble_candidate",
    )

    if is_buildup or is_dribble:
        # Check if there's a payoff event after this one
        for pe in payoff_events:
            pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
            if event_end <= pe_start <= event_end + 15.0:
                # Buildup leading to payoff
                proximity = 1.0 - ((pe_start - event_end) / 15.0)
                signals.append(proximity * 0.8)  # slightly damp

    # Signal 4: audio spike in event
    audio_spike = float(event.get("audio_spike", 0.0) or 0.0)
    if audio_spike > 0:
        signals.append(min(1.0, audio_spike / 3.0))  # normalize z-score

    if not signals:
        return 0.0

    # Take max reaction evidence
    return _clamp(max(signals))


def _compute_replay_proximity_signal(
    *,
    event_mid: float,
    event_end: float,
    replay_markers: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Compute replay proximity signal [0,1].

    Real football broadcasts often replay key actions.
    No replay nearby => 0. Replay near event => higher.
    """
    if not replay_markers:
        return 0.0

    min_distance_sec = float("inf")

    for rm in replay_markers:
        rm_start = float(rm.get("start_sec", rm.get("window_start_sec", 0.0)))
        rm_end = float(rm.get("end_sec", rm.get("window_end_sec", 0.0)))
        rm_mid = (rm_start + rm_end) / 2.0

        # Replay can be before or after the event
        distance = abs(event_mid - rm_mid)
        min_distance_sec = min(min_distance_sec, distance)

    if min_distance_sec == float("inf") or min_distance_sec < 0:
        return 0.0

    # Exponential decay: close replay (3s) = high, distant (20s) = low
    scale = 8.0
    signal = math.exp(-min_distance_sec / scale)

    return _clamp(signal)


def _compute_buildup_shape_signal(
    *,
    event: dict[str, Any],
    event_mid: float,
    payoff_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> float:
    """Compute buildup shape signal [0,1].

    Reward windows that look like meaningful buildup into payoff.
    Uses already-existing build-up candidates / structure / motion
    concentration.
    """
    event_type = str(event.get("event_type") or "").lower()
    score_breakdown = event.get("score_breakdown", event.get("event_structure", {}))
    if not isinstance(score_breakdown, dict):
        score_breakdown = {}

    signals: list[float] = []

    # Signal 1: explicitly classified as build-up
    if event_type in ("build_up_candidate", "build_up_sequence"):
        signals.append(0.7)

    # Signal 2: has pre-payoff coherence metric
    pre_payoff = float(score_breakdown.get("pre_payoff_coherence", 0.0) or 0.0)
    if pre_payoff > 0:
        signals.append(pre_payoff * 0.8)

    # Signal 3: event_structure indicates buildup-like shape
    motion = float(score_breakdown.get("motion", score_breakdown.get("motion_intensity", 0.0)) or 0.0)
    audio = float(score_breakdown.get("audio", score_breakdown.get("audio_spike", 0.0)) or 0.0)

    if motion > 0.3 and audio > 0.2:
        # Sustained motion + audio = possible buildup
        buildup_proxy = min(1.0, (motion + audio) / 2.0)
        signals.append(buildup_proxy * 0.5)

    # Signal 4: temporally before a payoff (within 12s)
    for pe in payoff_events:
        pe_start = float(pe.get("start_sec", pe.get("window_start_sec", 0.0)))
        gap = pe_start - event_mid
        if 2.0 <= gap <= 12.0:
            proximity_score = 1.0 - ((gap - 2.0) / 10.0)
            signals.append(proximity_score * 0.6)

    if not signals:
        return 0.0

    return _clamp(max(signals))


def _compute_box_proximity_proxy_signal(
    *,
    event: dict[str, Any],
    ball_positions: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    config: PipelineConfig,
) -> float:
    """Compute box proximity proxy signal [0,1].

    No true pitch map yet. Uses proxies:
    - ball appears in lower-middle / central attacking area in broadcast
    - event near frame regions where important moments commonly occur
    - conservative proxy if no usable geometry

    This is a proxy, not real spatial pitch localization.
    """
    if not ball_positions:
        return 0.0

    fps = max(config.sample_fps, 1.0)
    start_frame = event_start * fps
    end_frame = event_end * fps

    overlapping = [
        p for p in ball_positions
        if start_frame <= p.get("frame_idx", 0) <= end_frame
    ]

    if len(overlapping) < 1:
        # Try time_sec fallback
        overlapping = [
            p for p in ball_positions
            if event_start <= p.get("time_sec", 0.0) <= event_end
        ]

    if not overlapping:
        return 0.0

    # In broadcast framing, dangerous areas tend to be in the lower-middle
    # portion of the frame (penalty box, goal mouth).
    # We use normalized y position: lower values = higher on screen = more
    # dangerous in typical broadcast framing.
    # Conservative proxy: assume frame height ~1080, dangerous zone is
    # roughly y in [0.25, 0.65] of frame height, x in [0.2, 0.8].

    dangerous_count = 0
    total = len(overlapping)

    for p in overlapping:
        x = float(p.get("x", 0.0))
        y = float(p.get("y", 0.0))

        # We don't know actual frame dimensions, so use heuristic:
        # In 1920x1080 broadcast: dangerous area is roughly
        # x in [300, 1600], y in [200, 700] — central attacking third.
        # Normalize by assuming typical broadcast dimensions.
        norm_x = x / 1920.0 if x > 1.0 else x  # already normalized or pixel
        norm_y = y / 1080.0 if y > 1.0 else y

        # If coordinates seem like pixel values > 1.0, check directly
        if x > 1.0 and y > 1.0:
            # Pixel coordinates
            in_danger = (300 <= x <= 1600) and (200 <= y <= 700)
        else:
            # Normalized [0,1] coordinates
            in_danger = (0.15 <= norm_x <= 0.85) and (0.15 <= norm_y <= 0.65)

        if in_danger:
            dangerous_count += 1

    if total == 0:
        return 0.0

    ratio = dangerous_count / total
    return _clamp(ratio)


def _compute_audio_reaction_signal(
    *,
    event_mid: float,
    event_end: float,
    audio_signal: list[float],
    audio_sample_rate: float,
    event_audio_spike: float,
    config: PipelineConfig,
) -> float:
    """Compute audio reaction signal [0,1].

    Use existing audio intensity/spike signal if present.
    Reward stronger reaction-type audio near or after event.
    No audio support => 0.
    """
    if not audio_signal and event_audio_spike <= 0:
        return 0.0

    signals: list[float] = []

    # Signal 1: event's own audio spike
    if event_audio_spike > 0:
        # Typical z-score: 2.0+ is significant
        signals.append(min(1.0, event_audio_spike / 4.0))

    # Signal 2: audio envelope in the window after event
    if audio_signal:
        # Get audio samples after event_end (up to 5 seconds)
        start_idx = int(event_end * audio_sample_rate)
        end_idx = int((event_end + 5.0) * audio_sample_rate)
        end_idx = min(end_idx, len(audio_signal))

        if start_idx < end_idx and start_idx >= 0:
            post_audio = audio_signal[start_idx:end_idx]
            if post_audio:
                avg_intensity = sum(abs(s) for s in post_audio) / len(post_audio)
                peak_intensity = max(abs(s) for s in post_audio)
                # Combine: 40% average, 60% peak
                audio_score = 0.4 * avg_intensity + 0.6 * peak_intensity
                # Normalize: typical peak in [0.5, 1.5] range
                signals.append(min(1.0, audio_score / 1.0))

    if not signals:
        return 0.0

    return _clamp(max(signals))


# ---------------------------------------------------------------------------
# Score combination
# ---------------------------------------------------------------------------


def _compute_key_moment_score(
    *,
    ball_velocity_signal: float,
    direction_change_signal: float,
    payoff_proximity_signal: float,
    reaction_signal: float,
    replay_proximity_signal: float,
    buildup_shape_signal: float,
    box_proximity_proxy_signal: float,
    audio_reaction_signal: float,
    ball_context_label: str,
    ball_support_score: float,
    event_type: str,
    event: dict[str, Any],
    config: PipelineConfig,
) -> tuple[float, dict[str, float]]:
    """Compute weighted key moment score with penalties.

    Returns (score, score_breakdown_dict).
    """
    # Positive weighted combination
    raw_positive = (
        config.key_moment_ball_velocity_weight * ball_velocity_signal +
        config.key_moment_direction_change_weight * direction_change_signal +
        config.key_moment_payoff_proximity_weight * payoff_proximity_signal +
        config.key_moment_reaction_weight * reaction_signal +
        config.key_moment_replay_proximity_weight * replay_proximity_signal +
        config.key_moment_buildup_shape_weight * buildup_shape_signal +
        config.key_moment_box_proximity_proxy_weight * box_proximity_proxy_signal +
        config.key_moment_audio_reaction_weight * audio_reaction_signal
    )

    # ── Penalties ─────────────────────────────────────────────────────

    # Missing ball penalty
    missing_ball_penalty = 0.0
    if ball_context_label == "ball_missing_or_unclear":
        # Base penalty scaled by config max
        missing_ball_penalty = config.key_moment_missing_ball_penalty_max

        # Extra penalty for dribble/build_up with missing ball
        event_type_lower = event_type.lower()
        if event_type_lower in ("dribble_sequence_candidate", "dribble_candidate",
                                 "build_up_candidate", "build_up_sequence"):
            # Harder penalty: these claims need ball evidence
            missing_ball_penalty = min(
                config.key_moment_missing_ball_penalty_max,
                missing_ball_penalty * 1.3,
            )

    # Low ball support penalty
    low_support_penalty = 0.0
    if ball_support_score < 0.40:
        # Scale: the lower the support, the bigger the penalty
        support_deficit = 0.40 - ball_support_score
        low_support_penalty = config.key_moment_low_support_penalty_max * (
            support_deficit / 0.40
        )

    # Final score
    final_score = _clamp(
        raw_positive - missing_ball_penalty - low_support_penalty
    )

    score_breakdown = {
        "ball_velocity_signal": round(ball_velocity_signal, 4),
        "direction_change_signal": round(direction_change_signal, 4),
        "payoff_proximity_signal": round(payoff_proximity_signal, 4),
        "reaction_signal": round(reaction_signal, 4),
        "replay_proximity_signal": round(replay_proximity_signal, 4),
        "buildup_shape_signal": round(buildup_shape_signal, 4),
        "box_proximity_proxy_signal": round(box_proximity_proxy_signal, 4),
        "audio_reaction_signal": round(audio_reaction_signal, 4),
        "missing_ball_penalty": round(missing_ball_penalty, 4),
        "low_support_penalty": round(low_support_penalty, 4),
    }

    return final_score, score_breakdown


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _classify_key_moment(*, score: float, config: PipelineConfig) -> str:
    """Classify key moment score into exact labels."""
    if score >= config.strong_key_moment_threshold:
        return "strong_key_moment"
    elif score >= config.moderate_key_moment_threshold:
        return "moderate_key_moment"
    elif score >= config.minimum_key_moment_score:
        return "weak_key_moment"
    else:
        return "not_key_moment"


# ---------------------------------------------------------------------------
# Rationale
# ---------------------------------------------------------------------------


def _build_key_moment_rationale(
    *,
    event_id: str,
    event_type: str,
    key_moment_label: str,
    key_moment_score: float,
    score_breakdown: dict[str, float],
    ball_context_label: str,
    ball_support_score: float,
) -> str:
    """Build a factual, non-hyped rationale string."""
    parts: list[str] = []

    parts.append(
        f"Event {event_id} ({event_type}): "
        f"key_moment_score={key_moment_score:.3f}, "
        f"label={key_moment_label}"
    )

    # Top positive signals
    positive_signals = {
        k: v for k, v in score_breakdown.items()
        if not k.endswith("_penalty") and v > 0.3
    }
    if positive_signals:
        top_signals = sorted(positive_signals.items(), key=lambda x: -x[1])[:3]
        top_str = ", ".join(f"{k}={v:.3f}" for k, v in top_signals)
        parts.append(f"Positive signals: {top_str}")
    else:
        parts.append("No strong positive signals detected")

    # Penalties
    penalties = {
        k: v for k, v in score_breakdown.items()
        if k.endswith("_penalty") and v > 0.01
    }
    if penalties:
        pen_str = ", ".join(f"{k}={v:.3f}" for k, v in penalties.items())
        parts.append(f"Penalties applied: {pen_str}")

    # Ball evidence
    parts.append(
        f"Ball evidence: label={ball_context_label}, "
        f"support={ball_support_score:.3f}"
    )

    # Honest limitation note
    if key_moment_label == "strong_key_moment":
        parts.append(
            "Note: This is a heuristic proxy for key football moments, "
            "not semantic understanding of goals/assists/shot quality."
        )
    elif key_moment_label == "not_key_moment":
        parts.append(
            "Note: Low score does not prove the event is unimportant; "
            "it means available heuristic signals did not converge."
        )

    return "; ".join(parts)


# ---------------------------------------------------------------------------
# Downstream effects
# ---------------------------------------------------------------------------


def _compute_downstream_effects(
    *,
    key_moment_score: float,
    original_event_score: float,
    key_moment_label: str,
    config: PipelineConfig,
) -> tuple[str, str]:
    """Compute status_impact and downstream_effect strings."""
    if key_moment_label == "strong_key_moment":
        return "boosted", "event_priority_increased"
    elif key_moment_label == "moderate_key_moment":
        return "unchanged", "event_priority_increased"
    elif key_moment_label == "weak_key_moment":
        return "unchanged", "none"
    else:
        # not_key_moment
        if original_event_score < config.minimum_key_moment_score:
            return "already_below", "excluded_from_key_moment_shortlist"
        else:
            return "ranked_lower", "event_priority_lowered"


# ---------------------------------------------------------------------------
# Disabled / empty result helpers
# ---------------------------------------------------------------------------


def _disabled_result(event: dict[str, Any]) -> dict[str, Any]:
    """Return a safe disabled-mode result."""
    event_id = str(event.get("event_id") or "")
    event_type = str(event.get("event_type") or "")
    original = float(event.get("final_score", 0.0) or 0.0)

    return {
        "event_id": event_id,
        "event_type": event_type,
        "original_event_score": round(original, 4),
        "ball_support_score": 0.0,
        "key_moment_score": 0.0,
        "key_moment_label": "not_key_moment",
        "score_breakdown": {
            "ball_velocity_signal": 0.0,
            "direction_change_signal": 0.0,
            "payoff_proximity_signal": 0.0,
            "reaction_signal": 0.0,
            "replay_proximity_signal": 0.0,
            "buildup_shape_signal": 0.0,
            "box_proximity_proxy_signal": 0.0,
            "audio_reaction_signal": 0.0,
            "missing_ball_penalty": 0.0,
            "low_support_penalty": 0.0,
        },
        "status_impact": "unchanged",
        "downstream_effect": "none",
        "rationale": (
            f"Event {event_id} ({event_type}): key moment detection is "
            f"disabled (key_moment_detection_enabled=False). "
            f"All signals set to 0.0."
        ),
    }


def _disabled_batch_result(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a safe disabled-mode batch result."""
    results = [_disabled_result(e) for e in events]
    return {
        "events": results,
        "summary": {
            "total_events": len(results),
            "strong_key_moment_count": 0,
            "moderate_key_moment_count": 0,
            "weak_key_moment_count": 0,
            "not_key_moment_count": len(results),
            "avg_key_moment_score": 0.0,
            "max_key_moment_score": 0.0,
            "min_key_moment_score": 0.0,
            "boosted": 0,
            "unchanged": len(results),
            "ranked_lower": 0,
            "suppressed": 0,
        },
        "config_used": {
            "key_moment_detection_enabled": False,
            "strong_key_moment_threshold": 0.0,
            "moderate_key_moment_threshold": 0.0,
            "minimum_key_moment_score": 0.0,
        },
        "blockers": [{"reason": "key_moment_detection_disabled"}],
    }


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """Clamp a float value to [lo, hi]."""
    return max(lo, min(hi, value))
