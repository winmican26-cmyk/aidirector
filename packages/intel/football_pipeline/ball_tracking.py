"""
Ball Tracking + Ball-Context Foundation — Batch FI-1

Football-native ball tracking using heuristic CV signals.
Detects frame-level ball candidates, links them into deterministic tracks,
scores track confidence, and attaches ball-context to event windows.
"""
from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

from .config import PipelineConfig


# ---------------------------------------------------------------------------
# Candidate Detection
# ---------------------------------------------------------------------------

def _compute_candidate_scores(
    x: float, y: float, w: float, h: float, area: float, circularity: float,
    frame: np.ndarray, prev_center: tuple[float, float] | None = None,
    frame_idx: int = 0, prev_frame: np.ndarray | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, float]:
    """Score a single candidate using heuristic priors."""
    if config is None:
        config = PipelineConfig()

    # Area score: ball is small, peak at ~100-200 pixels
    min_a = float(config.ball_candidate_min_area)
    max_a = float(config.ball_candidate_max_area)
    ideal_area = 100.0
    if area < min_a or area > max_a:
        area_score = 0.0
    else:
        area_score = max(0.0, 1.0 - abs(area - ideal_area) / (max_a - min_a + 1))

    # Circularity score: ball is round
    circularity_score = max(0.0, min(1.0, circularity))

    # Shape score: aspect ratio close to 1.0
    ar = max(w, h) / max(min(w, h), 1.0)
    shape_score = max(0.0, 1.0 - abs(ar - 1.0) / config.ball_candidate_max_aspect_ratio_delta)

    # Whiteness score: traditional match ball is white
    whiteness_score = 0.5
    if config.ball_tracking_use_whiteness_prior and frame is not None:
        y0, y1 = max(0, int(y - h / 2)), min(frame.shape[0], int(y + h / 2))
        x0, x1 = max(0, int(x - w / 2)), min(frame.shape[1], int(x + w / 2))
        patch = frame[y0:y1, x0:x1]
        if patch.size > 0:
            mean_val = float(np.mean(patch))
            # White-ish range in grayscale
            whiteness_score = max(0.0, min(1.0, (mean_val - 100) / 155.0))

    # Size prior
    size_prior = area_score if config.ball_tracking_use_size_prior else 0.5

    # Local motion score: candidate near region of motion
    local_motion_score = 0.5
    if config.ball_tracking_use_motion_gate and prev_frame is not None:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        prev_gray = cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(gray, prev_gray)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        y0, y1 = max(0, int(y - h)), min(frame.shape[0], int(y + h))
        x0, x1 = max(0, int(x - w)), min(frame.shape[1], int(x + w))
        motion_patch = thresh[y0:y1, x0:x1]
        if motion_patch.size > 0:
            motion_ratio = float(np.sum(motion_patch > 0)) / motion_patch.size
            local_motion_score = min(1.0, motion_ratio * 3.0)  # boost for motion presence

    # Field region score (simple heuristic: ball tends to be in lower 2/3)
    field_region_score = 0.5
    if config.ball_tracking_use_field_mask_gate and frame is not None:
        fh = frame.shape[0]
        if y < fh * 0.15:
            field_region_score = 0.2  # likely sky/stands
        elif y > fh * 0.85:
            field_region_score = 0.3  # likely ad boards
        else:
            field_region_score = 0.7

    # Isolation score: fewer nearby candidates = higher
    isolation_score = 0.5

    # Weighted combination
    candidate_score = (
        0.20 * area_score +
        0.20 * circularity_score +
        0.15 * shape_score +
        0.15 * whiteness_score +
        0.15 * local_motion_score +
        0.10 * field_region_score +
        0.05 * isolation_score
    )

    return {
        "candidate_score": round(max(0.0, min(1.0, candidate_score)), 4),
        "area_score": round(area_score, 4),
        "circularity_score": round(circularity_score, 4),
        "shape_score": round(shape_score, 4),
        "whiteness_score": round(whiteness_score, 4),
        "local_motion_score": round(local_motion_score, 4),
        "field_region_score": round(field_region_score, 4),
        "isolation_score": round(isolation_score, 4),
    }


def detect_ball_candidates(
    frames: list[np.ndarray],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Detect raw ball candidates per frame.

    Returns dict with 'frame_candidates' list of dicts per frame index,
    each containing list of candidate dicts.
    """
    if config is None:
        config = PipelineConfig()
    if not config.ball_tracking_enabled:
        return {"frame_candidates": [], "total_candidates": 0}

    all_frame_candidates: list[dict[str, Any]] = []
    total = 0

    for fi, frame in enumerate(frames):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)

        # Threshold for bright small objects
        _, thresh = cv2.threshold(blurred, 180, 255, cv2.THRESH_BINARY)

        # Find contours
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        prev_frame = frames[fi - 1] if fi > 0 else None
        frame_candidates: list[dict[str, Any]] = []

        for cnt in contours:
            area = float(cv2.contourArea(cnt))
            if area < config.ball_candidate_min_area or area > config.ball_candidate_max_area:
                continue

            if len(cnt) >= 5:
                (x, y), (w, h), angle = cv2.fitEllipse(cnt)
            else:
                x0, y0, w_box, h_box = cv2.boundingRect(cnt)
                x = x0 + (w_box / 2.0)
                y = y0 + (h_box / 2.0)
                w = float(w_box)
                h = float(h_box)
                angle = 0.0
            perimeter = float(cv2.arcLength(cnt, True))
            circularity = (4.0 * math.pi * area) / (perimeter * perimeter + 1e-6) if perimeter > 0 else 0.0
            if not all(math.isfinite(v) for v in (x, y, w, h, area, circularity)):
                continue

            prev_center = None
            if len(all_frame_candidates) > 0 and len(all_frame_candidates[-1]) > 0:
                prev_center = (all_frame_candidates[-1][0]["x"], all_frame_candidates[-1][0]["y"])

            scores = _compute_candidate_scores(
                x, y, max(w, h), max(w, h), area, circularity,
                frame, prev_center, fi, prev_frame, config,
            )

            if scores["candidate_score"] >= config.ball_tracking_min_confidence:
                candidate = {
                    "frame_index": fi,
                    "x": round(x, 2),
                    "y": round(y, 2),
                    "w": round(max(w, h), 2),
                    "h": round(max(w, h), 2),
                    "area": round(area, 2),
                    "circularity": round(circularity, 4),
                    "score_breakdown": scores,
                }
                # Remove redundant candidate_score from breakdown
                candidate["candidate_score"] = scores.pop("candidate_score")
                frame_candidates.append(candidate)
                total += 1

        all_frame_candidates.append(frame_candidates)

    return {"frame_candidates": all_frame_candidates, "total_candidates": total}


# ---------------------------------------------------------------------------
# Tracking Logic
# ---------------------------------------------------------------------------

def _spatial_distance(c1: dict, c2: dict) -> float:
    dx = c1["x"] - c2["x"]
    dy = c1["y"] - c2["y"]
    return math.sqrt(dx * dx + dy * dy)


def _size_consistency(c1: dict, c2: dict) -> float:
    s1 = max(c1["w"], c1["h"])
    s2 = max(c2["w"], c2["h"])
    diff = abs(s1 - s2) / max(max(s1, s2), 1.0)
    return max(0.0, 1.0 - diff)


def _direction_continuity(track_points: list[tuple[float, float]], new_point: tuple[float, float]) -> float:
    if len(track_points) < 2:
        return 0.5
    # Compare last segment direction with new point direction
    p1, p2 = track_points[-2], track_points[-1]
    v1 = (p2[0] - p1[0], p2[1] - p1[1])
    v2 = (new_point[0] - p2[0], new_point[1] - p2[1])
    dot = v1[0] * v2[0] + v1[1] * v2[1]
    mag1 = math.sqrt(v1[0] ** 2 + v1[1] ** 2) + 1e-6
    mag2 = math.sqrt(v2[0] ** 2 + v2[1] ** 2) + 1e-6
    cos_sim = dot / (mag1 * mag2)
    return max(0.0, min(1.0, (cos_sim + 1.0) / 2.0))


def track_ball_sequence(
    ball_candidates: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Link frame-level candidates into deterministic ball tracks."""
    if config is None:
        config = PipelineConfig()
    if not config.ball_tracking_enabled:
        return {"tracks": [], "primary_track_id": None}

    frame_candidates = ball_candidates.get("frame_candidates", [])
    if not frame_candidates:
        return {"tracks": [], "primary_track_id": None}

    tracks: list[dict[str, Any]] = []
    # Each track: {track_id, points: [(frame_idx, candidate)], ...}
    active_tracks: list[dict] = []
    track_counter = 0

    for fi, candidates in enumerate(frame_candidates):
        if not candidates:
            # Allow gap
            for t in active_tracks:
                t["gap_frames"] = t.get("gap_frames", 0) + 1
            # Drop tracks exceeding max gap
            active_tracks = [
                t for t in active_tracks
                if t["gap_frames"] <= config.ball_tracking_max_frame_jump
            ]
            continue

        # Try to link each candidate to existing tracks
        matched_candidates = set()
        for t in active_tracks:
            best_score = -1.0
            best_cand_idx = -1
            last_point = t["points"][-1][1]  # (frame_idx, candidate)

            for ci, cand in enumerate(candidates):
                if ci in matched_candidates:
                    continue
                dist = _spatial_distance(
                    {"x": last_point["x"], "y": last_point["y"]},
                    {"x": cand["x"], "y": cand["y"]},
                )
                if dist > config.ball_tracking_max_pixel_jump:
                    continue

                prev_conf = t.get("avg_candidate_score", 0.5)
                size_cons = _size_consistency(last_point, cand)
                pts = [p[1] for p in t["points"]]
                continuity = _direction_continuity(
                    [(p["x"], p["y"]) for p in pts],
                    (cand["x"], cand["y"]),
                )
                gap_penalty = max(0.0, 1.0 - 0.2 * t.get("gap_frames", 0))

                link_score = (
                    prev_conf * 0.20 +
                    max(0.0, 1.0 - dist / config.ball_tracking_max_pixel_jump) * 0.35 +
                    size_cons * 0.15 +
                    continuity * 0.20 +
                    gap_penalty * 0.10
                )

                if link_score > best_score:
                    best_score = link_score
                    best_cand_idx = ci

            if best_cand_idx >= 0:
                matched_candidates.add(best_cand_idx)
                t["points"].append((fi, candidates[best_cand_idx]))
                t["gap_frames"] = 0
                total_score = sum(p[1]["candidate_score"] for p in t["points"])
                t["avg_candidate_score"] = total_score / len(t["points"])

        # Start new tracks for unmatched candidates
        for ci, cand in enumerate(candidates):
            if ci not in matched_candidates:
                if cand["candidate_score"] >= config.ball_tracking_min_confidence:
                    track_counter += 1
                    active_tracks.append({
                        "track_id": f"ball_track_{track_counter:03d}",
                        "points": [(fi, cand)],
                        "gap_frames": 0,
                        "avg_candidate_score": cand["candidate_score"],
                    })

    # Finalize tracks
    for t in active_tracks:
        points = t["points"]
        if len(points) < config.ball_tracking_min_track_length:
            continue

        frames_covered = len(points)
        start_frame = points[0][0]
        end_frame = points[-1][0]
        total_frames = end_frame - start_frame + 1
        coverage_ratio = frames_covered / max(total_frames, 1)

        tracks.append({
            "track_id": t["track_id"],
            "start_frame": start_frame,
            "end_frame": end_frame,
            "frames_covered": frames_covered,
            "coverage_ratio": round(coverage_ratio, 4),
            "points": [{"frame_index": p[0], "x": p[1]["x"], "y": p[1]["y"], "candidate_score": p[1]["candidate_score"]} for p in points],
            "avg_candidate_score": round(t["avg_candidate_score"], 4),
            "track_confidence": 0.0,  # Will be scored
        })

    # Select primary track (highest confidence after scoring)
    primary_track_id = None
    if tracks:
        # Score all tracks first
        for t in tracks:
            scored = score_ball_track(t, config=config)
            t["track_confidence"] = scored["track_confidence"]
            t["track_classification"] = scored["track_classification"]
        # Pick best
        best = max(tracks, key=lambda t: t["track_confidence"])
        if best["track_confidence"] >= config.ball_tracking_min_confidence:
            primary_track_id = best["track_id"]

    return {"tracks": tracks, "primary_track_id": primary_track_id}


# ---------------------------------------------------------------------------
# Track Scoring
# ---------------------------------------------------------------------------

def score_ball_track(
    track_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Score reliability of a ball track."""
    if config is None:
        config = PipelineConfig()

    coverage_ratio = track_summary.get("coverage_ratio", 0.0)
    coverage_score = min(1.0, coverage_ratio)

    # Stability: consistency of candidate scores
    points = track_summary.get("points", [])
    if len(points) > 1:
        scores = [p.get("candidate_score", 0.0) for p in points]
        mean_s = sum(scores) / len(scores)
        variance = sum((s - mean_s) ** 2 for s in scores) / max(len(scores), 1)
        stability_score = max(0.0, 1.0 - variance * 5.0)  # penalize high variance
    else:
        stability_score = 0.3

    # Continuity: fewer gaps = higher
    frames_covered = track_summary.get("frames_covered", 0)
    start_f = track_summary.get("start_frame", 0)
    end_f = track_summary.get("end_frame", 0)
    span = max(end_f - start_f + 1, 1)
    continuity_score = min(1.0, frames_covered / span)

    # Candidate quality
    candidate_quality_score = track_summary.get("avg_candidate_score", 0.0)

    # Linear motion bonus
    linear_motion_bonus = 0.0
    if config.ball_tracking_use_linear_motion_bonus and len(points) >= 3:
        # Check if motion is roughly linear
        xs = [p["x"] for p in points]
        ys = [p["y"] for p in points]
        # Simple linear fit quality
        if max(xs) - min(xs) > 10 or max(ys) - min(ys) > 10:
            linear_motion_bonus = 0.1  # bonus for directional movement

    # Erratic motion penalty
    erratic_penalty = 0.0
    if len(points) >= 3:
        # Check for large jumps in direction
        for i in range(2, len(points)):
            d1 = _spatial_distance(points[i - 2], points[i - 1])
            d2 = _spatial_distance(points[i - 1], points[i])
            if d1 > 0 and d2 > 0:
                ratio = max(d1, d2) / min(d1, d2)
                if ratio > 3.0:
                    erratic_penalty += 0.05
        erratic_penalty = min(0.3, erratic_penalty)

    # Lost track penalty
    lost_penalty = 0.0
    gaps = max(0, span - frames_covered)
    if gaps > 0:
        lost_penalty = min(0.2, 0.05 * (gaps / max(span, 1)))

    track_confidence = (
        0.30 * coverage_score +
        0.20 * stability_score +
        0.20 * continuity_score +
        0.20 * candidate_quality_score +
        0.10 * linear_motion_bonus
        - erratic_penalty
        - lost_penalty
    )
    track_confidence = max(0.0, min(1.0, track_confidence))

    # Classification
    if track_confidence >= 0.70:
        classification = "strong_ball_track"
    elif track_confidence >= 0.50:
        classification = "moderate_ball_track"
    elif track_confidence >= config.ball_tracking_min_confidence:
        classification = "weak_ball_track"
    else:
        classification = "insufficient_ball_track"

    return {
        "track_confidence": round(track_confidence, 4),
        "track_classification": classification,
        "coverage_score": round(coverage_score, 4),
        "stability_score": round(stability_score, 4),
        "continuity_score": round(continuity_score, 4),
        "candidate_quality_score": round(candidate_quality_score, 4),
        "linear_motion_bonus": round(linear_motion_bonus, 4),
        "erratic_motion_penalty": round(erratic_penalty, 4),
        "lost_track_penalty": round(lost_penalty, 4),
    }


# ---------------------------------------------------------------------------
# Event Context
# ---------------------------------------------------------------------------

def build_ball_context_for_event(
    event: dict[str, Any],
    ball_track_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Attach ball evidence to an event window."""
    if config is None:
        config = PipelineConfig()
    if not config.ball_tracking_event_context_enabled:
        return {"ball_context": {"ball_context_label": "ball_tracking_disabled"}}

    # Handle both direct tracks list and nested summary
    tracks = ball_track_summary.get("tracks", [])
    if not tracks and "ball_tracking_summary" in ball_track_summary:
        tracks = ball_track_summary.get("ball_tracking_summary", {}).get("tracks", [])
    event_start = event.get("start_frame", 0)
    event_end = event.get("end_frame", 0)
    event_length = max(event_end - event_start + 1, 1)

    # Find overlapping track with highest confidence
    best_overlap = 0
    best_confidence = 0.0
    best_motion_intensity = 0.0
    best_direction_consistency = 0.0

    for track in tracks:
        track_start = track.get("start_frame", 0)
        track_end = track.get("end_frame", 0)
        overlap_start = max(event_start, track_start)
        overlap_end = min(event_end, track_end)
        overlap = max(0, overlap_end - overlap_start + 1)
        if overlap > best_overlap:
            best_overlap = overlap
            best_confidence = track.get("track_confidence", 0.0)
            # Compute motion metrics from overlapping points
            pts = [p for p in track.get("points", []) if overlap_start <= p["frame_index"] <= overlap_end]
            if len(pts) >= 2:
                xs = [p["x"] for p in pts]
                ys = [p["y"] for p in pts]
                best_motion_intensity = min(1.0, (max(xs) - min(xs) + max(ys) - min(ys)) / (event_length * 20 + 1))
                # Direction consistency
                if len(pts) >= 3:
                    dxs = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
                    dys = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
                    signs_x = [1 if d > 0 else -1 if d < 0 else 0 for d in dxs]
                    signs_y = [1 if d > 0 else -1 if d < 0 else 0 for d in dys]
                    consistent_x = sum(1 for i in range(len(signs_x) - 1) if signs_x[i] == signs_x[i + 1])
                    consistent_y = sum(1 for i in range(len(signs_y) - 1) if signs_y[i] == signs_y[i + 1])
                    best_direction_consistency = (consistent_x + consistent_y) / max(2 * (len(signs_x) - 1) + 2 * (len(signs_y) - 1), 1)

    coverage_ratio = best_overlap / event_length

    # Label
    if coverage_ratio >= 0.60 and best_confidence >= 0.60:
        label = "strong_ball_presence"
    elif coverage_ratio >= 0.30 and best_confidence >= 0.40:
        label = "moderate_ball_presence"
    elif coverage_ratio >= 0.10:
        label = "weak_ball_presence"
    else:
        label = "ball_missing_or_unclear"

    rationale = f"Ball visible across {int(coverage_ratio * 100)}% of event frames."
    if label == "strong_ball_presence":
        rationale += " Strong directional continuity."
    elif label == "ball_missing_or_unclear":
        rationale = "Ball not detected in event window."

    return {
        "event_type": event.get("event_type", "unknown"),
        "event_index": event.get("event_index", 0),
        "ball_context": {
            "ball_track_present": best_overlap > 0,
            "ball_track_confidence": round(best_confidence, 4),
            "frames_with_ball": best_overlap,
            "coverage_ratio": round(coverage_ratio, 4),
            "ball_motion_intensity": round(best_motion_intensity, 4),
            "ball_motion_direction_consistency": round(best_direction_consistency, 4),
            "ball_context_label": label,
            "rationale": rationale,
        },
    }
