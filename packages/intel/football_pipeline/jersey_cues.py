from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from .config import PipelineConfig


def _digit_templates() -> dict[str, np.ndarray]:
    templates: dict[str, np.ndarray] = {}
    for digit in "0123456789":
        canvas = np.zeros((64, 48), dtype=np.uint8)
        cv2.putText(
            canvas,
            digit,
            (4, 54),
            cv2.FONT_HERSHEY_SIMPLEX,
            2.0,
            255,
            3,
            cv2.LINE_AA,
        )
        templates[digit] = canvas
    return templates


TEMPLATES = _digit_templates()


def _sample_timestamps(track: dict[str, Any], config: PipelineConfig) -> list[float]:
    start_time = float(track.get("start_time", 0.0) or 0.0)
    end_time = float(track.get("end_time", start_time) or start_time)
    if end_time <= start_time:
        return [round(start_time, 3)]
    attempts = max(1, int(config.max_jersey_cue_attempts_per_actor))
    if attempts == 1:
        return [round((start_time + end_time) / 2.0, 3)]
    step = (end_time - start_time) / max(1, attempts - 1)
    return [round(start_time + (idx * step), 3) for idx in range(attempts)]


def _crop_actor_region(frame: np.ndarray, track: dict[str, Any], config: PipelineConfig) -> np.ndarray | None:
    center = track.get("average_center") or track.get("end_center") or track.get("start_center")
    if not center:
        return None
    cx = float(center[0])
    cy = float(center[1])
    base = max(18.0, float(track.get("average_area", 0.0) or 0.0) ** 0.5)
    half_w = int(round(base * float(config.jersey_cue_crop_scale)))
    half_h = int(round(base * float(config.jersey_cue_crop_scale) * 1.15))
    x1 = max(0, int(round(cx - half_w)))
    x2 = min(frame.shape[1], int(round(cx + half_w)))
    y1 = max(0, int(round(cy - half_h)))
    y2 = min(frame.shape[0], int(round(cy + half_h)))
    if x2 <= x1 or y2 <= y1:
        return None
    return frame[y1:y2, x1:x2].copy()


def _prepare_crop(crop: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, bright = cv2.threshold(gray, 155, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        contour = max(contours, key=cv2.contourArea)
        x, y, w, h = cv2.boundingRect(contour)
        x1 = max(0, x + int(round(w * 0.1)))
        x2 = min(gray.shape[1], x + w - int(round(w * 0.1)))
        y1 = max(0, y + int(round(h * 0.18)))
        y2 = min(gray.shape[0], y + int(round(h * 0.88)))
        if x2 > x1 and y2 > y1:
            gray = gray[y1:y2, x1:x2]
    _, binary = cv2.threshold(gray, 120, 255, cv2.THRESH_BINARY_INV)
    binary = cv2.medianBlur(binary, 3)
    return binary


def _read_digit_cue(binary: np.ndarray) -> tuple[str | None, float]:
    best_digit = None
    best_score = -1.0
    for digit, template in TEMPLATES.items():
        for width, height in ((20, 28), (24, 34), (28, 40), (32, 46), (36, 52)):
            if binary.shape[0] < height or binary.shape[1] < width:
                continue
            scaled = cv2.resize(template, (width, height), interpolation=cv2.INTER_AREA)
            result = cv2.matchTemplate(binary, scaled, cv2.TM_CCOEFF_NORMED)
            score = float(result.max())
            if score > best_score:
                best_score = score
                best_digit = digit
    if best_digit is None:
        return None, 0.0
    return best_digit, round(best_score, 4)


def extract_jersey_cue(
    *,
    video_path: str,
    asset_path: str,
    event_type: str,
    event_index: int,
    actor_track_metadata: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    primary_track = actor_track_metadata.get("selected_primary_actor_track")
    if not config.jersey_cue_enabled:
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "actor_track_id": (primary_track or {}).get("track_id"),
            "cue_text": None,
            "cue_confidence": 0.0,
            "cue_source": None,
            "rationale": "Jersey cue extraction disabled by config.",
            "blocker": "jersey_cue_disabled",
        }
    if not primary_track:
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "actor_track_id": None,
            "cue_text": None,
            "cue_confidence": 0.0,
            "cue_source": None,
            "rationale": "No primary actor track was available for jersey cue extraction.",
            "blocker": "missing_primary_actor_track",
        }

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "actor_track_id": primary_track.get("track_id"),
            "cue_text": None,
            "cue_confidence": 0.0,
            "cue_source": None,
            "rationale": "Unable to open video for jersey cue extraction.",
            "blocker": "unable_to_open_video_for_jersey_cue",
        }
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

    best_text = None
    best_confidence = 0.0
    best_source = None
    timestamps = _sample_timestamps(primary_track, config)
    for ts in timestamps:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(ts * fps)))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        crop = _crop_actor_region(frame, primary_track, config)
        if crop is None or crop.size == 0:
            continue
        binary = _prepare_crop(crop)
        cue_text, cue_confidence = _read_digit_cue(binary)
        if cue_text and cue_confidence > best_confidence:
            best_text = cue_text
            best_confidence = cue_confidence
            best_source = "jersey_digit_template_match"
    cap.release()

    if best_text and best_confidence >= float(config.jersey_cue_min_confidence):
        return {
            "asset": asset_path,
            "event_index": event_index,
            "event_type": event_type,
            "actor_track_id": primary_track.get("track_id"),
            "cue_text": best_text,
            "cue_confidence": round(best_confidence, 4),
            "cue_source": best_source,
            "rationale": f"Attached weak jersey cue {best_text} from actor-centered crop reads with confidence {best_confidence:.3f}.",
            "blocker": None,
        }

    return {
        "asset": asset_path,
        "event_index": event_index,
        "event_type": event_type,
        "actor_track_id": primary_track.get("track_id"),
        "cue_text": None,
        "cue_confidence": round(best_confidence, 4),
        "cue_source": best_source,
        "rationale": "No stable jersey/text cue was readable from the bounded actor crops.",
        "blocker": "no_readable_jersey_cue",
    }


def merge_group_jersey_cues(
    member_cues: list[dict[str, Any]],
    *,
    linked_actor_group_id: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    valid = [item for item in member_cues if item.get("cue_text")]
    if not valid:
        return {
            "linked_actor_group_id": linked_actor_group_id,
            "cue_text": None,
            "cue_confidence": 0.0,
            "cue_source": None,
            "rationale": "No member event produced a readable jersey cue for this linked actor group.",
            "blocker": "no_readable_group_jersey_cue",
        }
    if config.jersey_cue_merge_mode == "consensus_then_highest":
        counts: dict[str, list[dict[str, Any]]] = {}
        for item in valid:
            counts.setdefault(str(item.get("cue_text")), []).append(item)
        cue_text, entries = sorted(
            counts.items(),
            key=lambda item: (
                -len(item[1]),
                -max(float(entry.get("cue_confidence", 0.0) or 0.0) for entry in item[1]),
                item[0],
            ),
        )[0]
        best = sorted(entries, key=lambda entry: (-float(entry.get("cue_confidence", 0.0) or 0.0), str(entry.get("event_type") or "")))[0]
    else:
        best = sorted(valid, key=lambda entry: (-float(entry.get("cue_confidence", 0.0) or 0.0), str(entry.get("cue_text") or "")))[0]
        cue_text = str(best.get("cue_text"))
    return {
        "linked_actor_group_id": linked_actor_group_id,
        "cue_text": cue_text,
        "cue_confidence": round(float(best.get("cue_confidence", 0.0) or 0.0), 4),
        "cue_source": best.get("cue_source"),
        "rationale": f"Assigned group jersey cue {cue_text} using {config.jersey_cue_merge_mode} merge from member actor cues.",
        "blocker": None,
    }
