"""
Scoreboard Observation Feeder — FI-8 Real Input Layer

Converts real ScoreboardState objects from the scoreboard stability/precision
runs into FI-8-compatible scoreboard_observations.

This is NOT OCR score reading.
This is NOT goal confirmation.
This is NOT semantic game-state understanding.

It uses the scoreboard reader's actual runtime outputs (confidence, parse
validity, read type, score values) as deterministic broadcast-state proxy
observations for FI-8 consumption.
"""
from __future__ import annotations
from typing import Any, List, Optional


def build_scoreboard_observations_from_states(
    states: list[dict[str, Any]],
    *,
    roi: Optional[tuple[int, int, int, int]] = None,
) -> list[dict[str, Any]]:
    """Convert real ScoreboardState dicts into FI-8 scoreboard_observations.

    Parameters
    ----------
    states : list[dict]
        List of ScoreboardState-like dicts from the scoreboard stability
        tracker. Each should contain at minimum: t, confidence, read_type,
        parse_valid, home_score, away_score, template_match, warnings.
    roi : tuple, optional
        The scoreboard ROI (x1, y1, x2, y2) used during the stability run.

    Returns
    -------
    list[dict]
        FI-8-compatible scoreboard observation dicts with fields:
        time_sec, visibility_score, stability_score, state_value,
        state_changed, present, read_type, parse_valid, roi, frame_index.
    """
    if not states:
        return []

    observations: list[dict[str, Any]] = []
    prev_state_value: Optional[float] = None

    for state in states:
        t = float(state.get("t", 0.0) or 0.0)
        confidence = float(state.get("confidence", 0.0) or 0.0)
        read_type = str(state.get("read_type", "invalid") or "invalid")
        parse_valid = bool(state.get("parse_valid", False))
        template_match = bool(state.get("template_match", False))
        home_score = state.get("home_score")
        away_score = state.get("away_score")
        frame_index = state.get("frame_index")

        # ── Visibility score ─────────────────────────────────────────
        # Derived from OCR confidence + read validity
        # Valid reads with high confidence → high visibility
        if read_type == "invalid":
            visibility = 0.0
        else:
            # Base visibility on confidence, boosted by parse validity
            visibility = confidence * 0.6
            if parse_valid:
                visibility += 0.25
            if template_match:
                visibility += 0.15
            visibility = min(1.0, visibility)

        # ── Stability score ──────────────────────────────────────────
        # Derived from parse validity + template match consistency
        if read_type == "invalid":
            stability = 0.0
        else:
            stability = 0.3  # base for any valid read
            if parse_valid:
                stability += 0.35
            if template_match:
                stability += 0.35
            stability = min(1.0, stability)

        # ── State value ──────────────────────────────────────────────
        # Numeric proxy for combined scoreboard state (home + away score)
        # This is NOT goal confirmation — it's just a numeric state proxy
        home_val = float(home_score) if home_score is not None else 0.0
        away_val = float(away_score) if away_score is not None else 0.0
        current_state_value = home_val + away_val

        # State change detection: did the combined score change?
        state_changed = False
        if prev_state_value is not None and current_state_value != prev_state_value:
            # Only count as change if both values are meaningful (not just 0→0)
            if current_state_value > 0 or prev_state_value > 0:
                state_changed = True
        prev_state_value = current_state_value

        # ── Present flag ─────────────────────────────────────────────
        present = read_type != "invalid" and confidence > 0.1

        obs = {
            "time_sec": t,
            "visibility_score": round(visibility, 4),
            "stability_score": round(stability, 4),
            "state_value": current_state_value,
            "state_changed": state_changed,
            "present": present,
            "read_type": read_type,
            "parse_valid": parse_valid,
            "confidence": round(confidence, 4),
            "home_score": home_score,
            "away_score": away_score,
            "frame_index": frame_index,
        }
        if roi is not None:
            obs["roi"] = list(roi)

        observations.append(obs)

    return observations


def extract_scoreboard_states_from_stability_report(
    stability_report: dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract individual ScoreboardState dicts from a stability report.

    The stability report may contain a 'reads' or 'states' key with the
    individual read results. If not available, returns empty list.

    Parameters
    ----------
    stability_report : dict
        Output from ScoreboardStabilityTracker.build_summary().to_dict()

    Returns
    -------
    list[dict]
        Individual state dicts ready for build_scoreboard_observations_from_states.
    """
    # Check for stored reads/states in the report
    reads = stability_report.get("reads", stability_report.get("states", []))
    if isinstance(reads, list) and reads:
        return reads
    return []


def collect_observations_for_event_window(
    all_observations: list[dict[str, Any]],
    event_start: float,
    event_end: float,
    margin_sec: float = 10.0,
) -> list[dict[str, Any]]:
    """Filter scoreboard observations relevant to an event window.

    Parameters
    ----------
    all_observations : list[dict]
        Full list of FI-8-compatible observations from the feeder.
    event_start : float
        Event start time in seconds.
    event_end : float
        Event end time in seconds.
    margin_sec : float
        Extra margin before/after the event to include observations.

    Returns
    -------
    list[dict]
        Observations within [event_start - margin, event_end + margin].
    """
    lo = event_start - margin_sec
    hi = event_end + margin_sec
    return [
        obs for obs in all_observations
        if lo <= obs.get("time_sec", 0.0) <= hi
    ]
