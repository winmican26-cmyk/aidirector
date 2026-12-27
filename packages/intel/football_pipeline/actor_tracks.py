from __future__ import annotations

from math import sqrt
from typing import Any

import cv2

from .config import PipelineConfig


def _window_bounds(event_window: dict[str, Any], config: PipelineConfig) -> tuple[float, float]:
    start_time = float(event_window.get("start_time", 0.0) or 0.0)
    end_time = float(event_window.get("end_time", start_time) or start_time)
    padding = max(0.0, float(config.actor_tracking_window_padding))
    return max(0.0, start_time - padding), max(start_time, end_time + padding)


def _center(box: tuple[int, int, int, int]) -> tuple[float, float]:
    x, y, w, h = box
    return x + (w / 2.0), y + (h / 2.0)


def _distance(left: tuple[float, float], right: tuple[float, float]) -> float:
    return sqrt((left[0] - right[0]) ** 2 + (left[1] - right[1]) ** 2)


def _sample_detections(
    video_path: str,
    *,
    start_time: float,
    end_time: float,
) -> tuple[list[dict[str, Any]], str | None]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return [], "unable_to_open_video_for_actor_tracking"

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step_frames = max(1, int(round(fps / 8.0)))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    start_frame = max(0, int(round(start_time * fps)))
    end_frame = min(total_frames - 1, max(start_frame, int(round(end_time * fps)))) if total_frames > 0 else start_frame

    detections: list[dict[str, Any]] = []
    previous_gray = None
    frame_number = start_frame
    while frame_number <= end_frame:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
        ok, frame = cap.read()
        if not ok or frame is None:
            frame_number += step_frames
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        if previous_gray is None:
            previous_gray = gray
            frame_number += step_frames
            continue
        delta = cv2.absdiff(gray, previous_gray)
        _, thresh = cv2.threshold(delta, 18, 255, cv2.THRESH_BINARY)
        thresh = cv2.dilate(thresh, None, iterations=2)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes: list[dict[str, Any]] = []
        for contour in contours:
            area = float(cv2.contourArea(contour))
            if area < 180.0:
                continue
            box = cv2.boundingRect(contour)
            cx, cy = _center(box)
            boxes.append(
                {
                    "bbox": [int(box[0]), int(box[1]), int(box[2]), int(box[3])],
                    "center": [round(cx, 3), round(cy, 3)],
                    "area": round(area, 3),
                }
            )
        boxes.sort(key=lambda item: (-float(item["area"]), item["center"][0], item["center"][1]))
        detections.append(
            {
                "frame_index": int(frame_number),
                "timestamp": round(frame_number / fps, 3),
                "detections": boxes,
            }
        )
        previous_gray = gray
        frame_number += step_frames

    cap.release()
    if not detections:
        return [], "no_actor_tracking_samples_collected"
    return detections, None


def analyze_actor_tracks(
    *,
    video_path: str,
    asset_path: str,
    event_index: int,
    event_type: str,
    event_window: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    if not config.actor_tracking_enabled:
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "event_window": event_window,
            "actor_tracks_found": [],
            "selected_primary_actor_track": None,
            "continuity_score": 0.0,
            "motion_contribution": 0.0,
            "rationale": "Actor tracking disabled by config.",
            "blocker": "actor_tracking_disabled",
        }

    window_start, window_end = _window_bounds(event_window, config)
    detections, blocker = _sample_detections(
        video_path,
        start_time=window_start,
        end_time=window_end,
    )
    if blocker:
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "event_window": {
                "start_time": round(window_start, 3),
                "end_time": round(window_end, 3),
                "duration_seconds": round(max(0.0, window_end - window_start), 3),
            },
            "actor_tracks_found": [],
            "selected_primary_actor_track": None,
            "continuity_score": 0.0,
            "motion_contribution": 0.0,
            "rationale": "Unable to derive actor tracks inside the bounded event window.",
            "blocker": blocker,
        }

    tracks: list[dict[str, Any]] = []
    next_track_id = 0
    max_match_distance = 90.0
    for sample in detections:
        sample_time = float(sample["timestamp"])
        assigned_track_ids: set[int] = set()
        for detection in sample.get("detections", [])[: int(config.max_actor_tracks_per_window)]:
            center = (float(detection["center"][0]), float(detection["center"][1]))
            best_track = None
            best_distance = None
            for track in tracks:
                if track["track_id"] in assigned_track_ids:
                    continue
                last_center = track["centers"][-1]
                distance = _distance(center, last_center)
                if distance > max_match_distance:
                    continue
                if best_distance is None or distance < best_distance:
                    best_distance = distance
                    best_track = track
            if best_track is None:
                best_track = {
                    "track_id": f"actor_track_{next_track_id:02d}",
                    "centers": [],
                    "areas": [],
                    "timestamps": [],
                }
                next_track_id += 1
                tracks.append(best_track)
            best_track["centers"].append(center)
            best_track["areas"].append(float(detection["area"]))
            best_track["timestamps"].append(sample_time)
            assigned_track_ids.add(best_track["track_id"])

    total_samples = max(1, len(detections))
    width = 1.0
    height = 1.0
    try:
        probe = cv2.VideoCapture(str(video_path))
        if probe.isOpened():
            width = float(probe.get(cv2.CAP_PROP_FRAME_WIDTH) or 1.0)
            height = float(probe.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1.0)
        probe.release()
    except Exception:
        width, height = 1.0, 1.0
    diagonal = max(1.0, sqrt((width ** 2) + (height ** 2)))

    actor_tracks_found: list[dict[str, Any]] = []
    for track in tracks:
        frame_count = len(track["centers"])
        if frame_count < int(config.min_actor_track_length):
            continue
        path_length = 0.0
        for idx in range(1, frame_count):
            path_length += _distance(track["centers"][idx], track["centers"][idx - 1])
        continuity_score = min(1.0, frame_count / total_samples)
        motion_contribution = min(1.0, path_length / diagonal)
        selection_score = (
            float(config.actor_track_motion_weight) * motion_contribution
            + float(config.actor_track_continuity_weight) * continuity_score
        )
        actor_tracks_found.append(
            {
                "track_id": track["track_id"],
                "frame_count": frame_count,
                "continuity_score": round(continuity_score, 4),
                "motion_contribution": round(motion_contribution, 4),
                "selection_score": round(selection_score, 4),
                "start_time": round(float(track["timestamps"][0]), 3),
                "end_time": round(float(track["timestamps"][-1]), 3),
                "start_center": [round(track["centers"][0][0], 3), round(track["centers"][0][1], 3)],
                "end_center": [round(track["centers"][-1][0], 3), round(track["centers"][-1][1], 3)],
                "average_center": [
                    round(sum(center[0] for center in track["centers"]) / frame_count, 3),
                    round(sum(center[1] for center in track["centers"]) / frame_count, 3),
                ],
                "average_area": round(sum(track["areas"]) / max(1, len(track["areas"])), 3),
            }
        )

    actor_tracks_found.sort(
        key=lambda item: (
            -float(item["selection_score"]),
            -float(item["continuity_score"]),
            -float(item["motion_contribution"]),
            str(item["track_id"]),
        )
    )
    actor_tracks_found = actor_tracks_found[: int(config.max_actor_tracks_per_window)]
    selected_primary_actor_track = actor_tracks_found[0] if actor_tracks_found else None
    continuity_score = float((selected_primary_actor_track or {}).get("continuity_score", 0.0))
    motion_contribution = float((selected_primary_actor_track or {}).get("motion_contribution", 0.0))
    rationale = (
        f"Selected {selected_primary_actor_track['track_id']} as primary actor because continuity "
        f"{continuity_score:.3f} and motion contribution {motion_contribution:.3f} led the bounded-window track set."
        if selected_primary_actor_track
        else "No actor track met the minimum continuity window for primary selection."
    )
    return {
        "asset": asset_path,
        "event_index": event_index,
        "event_type": event_type,
        "event_window": {
            "start_time": round(window_start, 3),
            "end_time": round(window_end, 3),
            "duration_seconds": round(max(0.0, window_end - window_start), 3),
        },
        "actor_tracks_found": actor_tracks_found,
        "selected_primary_actor_track": selected_primary_actor_track,
        "continuity_score": round(continuity_score, 4),
        "motion_contribution": round(motion_contribution, 4),
        "rationale": rationale,
        "blocker": None if selected_primary_actor_track else "no_actor_track_met_minimum_length",
    }
