from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .config import PipelineConfig


def present_candidate_reels(
    candidate_reels: list[dict[str, Any]],
    *,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Add a lightweight presentation pass to assembled candidate reels.

    Takes assembled candidate reels and produces a presented version with:
    * optional opening title card
    * optional closing/end card
    * candidate label overlay

    This does NOT claim to produce polished editorial output. It only
    adds basic presentation elements to make the reel look intentional.
    """
    if not config.candidate_reel_presentation_enabled:
        return {
            "presented_reels": [],
            "blockers": [{"reason": "candidate_reel_presentation_disabled"}],
        }

    if not candidate_reels:
        return {
            "presented_reels": [],
            "blockers": [{"reason": "no_candidate_reels_available"}],
        }

    opening_enabled = bool(config.candidate_reel_opening_card_enabled)
    end_enabled = bool(config.candidate_reel_end_card_enabled)
    overlay_enabled = bool(config.candidate_reel_overlay_enabled)
    title_mode = str(config.candidate_reel_title_mode or "label_and_key")
    output_suffix = str(config.candidate_reel_presentation_output_suffix or "presented")

    presented: list[dict[str, Any]] = []

    for reel in candidate_reels:
        rep_key = str(reel.get("representative_candidate_key") or "")
        rep_label = str(reel.get("representative_candidate_label") or rep_key)
        rank = reel.get("rank")
        raw_reel_path = str(reel.get("reel_output_path") or "")

        if not rep_key or not raw_reel_path:
            presented.append({
                "representative_candidate_key": rep_key,
                "representative_candidate_label": rep_label,
                "rank": rank,
                "raw_reel_path": raw_reel_path,
                "presented_reel_output_path": None,
                "title_text_used": None,
                "opening_card_applied": False,
                "end_card_applied": False,
                "overlay_text_used": None,
                "rationale": f"Cannot present reel for '{rep_label}' ({rep_key}): missing raw reel path.",
                "blocker": "missing_raw_reel_path",
            })
            continue

        # Check source file exists.
        source_path = Path(raw_reel_path)
        if not source_path.exists():
            presented.append({
                "representative_candidate_key": rep_key,
                "representative_candidate_label": rep_label,
                "rank": rank,
                "raw_reel_path": raw_reel_path,
                "presented_reel_output_path": None,
                "title_text_used": None,
                "opening_card_applied": False,
                "end_card_applied": False,
                "overlay_text_used": None,
                "rationale": f"Raw reel file not found: {raw_reel_path}",
                "blocker": "raw_reel_file_not_found",
            })
            continue

        # Build title text.
        rank_str = f"Rank {rank}" if rank is not None else "Unranked"
        title_text = _build_title_text(rep_key, rep_label, rank_str, title_mode)

        # Determine output path.
        parent = source_path.parent
        stem = source_path.stem
        presented_path = parent / f"{stem}_{output_suffix}{source_path.suffix}"

        # Apply presentation pass.
        presentation_result = _apply_presentation(
            source_path=source_path,
            output_path=presented_path,
            title_text=title_text,
            opening_enabled=opening_enabled,
            end_enabled=end_enabled,
            overlay_enabled=overlay_enabled,
            rank_str=rank_str,
        )

        presented.append({
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "rank": rank,
            "raw_reel_path": raw_reel_path,
            "presented_reel_output_path": str(presentation_result.get("output_path", presented_path)),
            "title_text_used": title_text if overlay_enabled or opening_enabled else None,
            "opening_card_applied": presentation_result.get("opening_card_applied", False),
            "end_card_applied": presentation_result.get("end_card_applied", False),
            "overlay_text_used": title_text if overlay_enabled else None,
            "rationale": _build_presentation_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=rank,
                opening_card=presentation_result.get("opening_card_applied", False),
                end_card=presentation_result.get("end_card_applied", False),
                overlay=overlay_enabled,
                title_text=title_text,
            ),
            "blocker": presentation_result.get("blocker"),
        })

    return {
        "presented_reels": presented,
        "blockers": [
            {"representative_candidate_key": r.get("representative_candidate_key"), "reason": r.get("blocker")}
            for r in presented if r.get("blocker")
        ],
    }


def _build_title_text(rep_key: str, rep_label: str, rank_str: str, title_mode: str) -> str:
    """Build title text for the presentation pass."""
    if title_mode == "label_only":
        return rep_label
    if title_mode == "key_only":
        return rep_key
    if title_mode == "rank_label":
        return f"{rank_str}: {rep_label}"
    # Default: label_and_key
    return f"{rep_label} ({rep_key})"


def _apply_presentation(
    *,
    source_path: Path,
    output_path: Path,
    title_text: str,
    opening_enabled: bool,
    end_enabled: bool,
    overlay_enabled: bool,
    rank_str: str,
) -> dict[str, Any]:
    """Apply the presentation pass to a reel."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Read source video properties.
    cap = cv2.VideoCapture(str(source_path))
    if not cap.isOpened():
        return {
            "output_path": str(source_path),  # Fallback to source.
            "opening_card_applied": False,
            "end_card_applied": False,
            "blocker": "cannot_read_source_reel",
        }

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 360
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 640
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    cap.release()

    opening_card_applied = False
    end_card_applied = False

    # Build opening card frames.
    opening_frames: list[np.ndarray] = []
    if opening_enabled:
        opening_frames = _generate_opening_card(title_text, rank_str, width, height, fps)
        opening_card_applied = len(opening_frames) > 0

    # Build end card frames.
    end_frames: list[np.ndarray] = []
    if end_enabled:
        end_frames = _generate_end_card(title_text, rank_str, width, height, fps)
        end_card_applied = len(end_frames) > 0

    # Read all source frames.
    source_frames: list[np.ndarray] = []
    cap = cv2.VideoCapture(str(source_path))
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if overlay_enabled:
            frame = _apply_overlay_text(frame, title_text)
        source_frames.append(frame)
    cap.release()

    # Write output video.
    total_frames = len(opening_frames) + len(source_frames) + len(end_frames)
    if total_frames == 0:
        return {
            "output_path": str(source_path),
            "opening_card_applied": False,
            "end_card_applied": False,
            "blocker": "no_frames_to_write",
        }

    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (width, height),
    )

    for frame in opening_frames:
        writer.write(frame)
    for frame in source_frames:
        writer.write(frame)
    for frame in end_frames:
        writer.write(frame)

    writer.release()

    return {
        "output_path": str(output_path),
        "opening_card_applied": opening_card_applied,
        "end_card_applied": end_card_applied,
        "blocker": None,
    }


def _generate_opening_card(
    title_text: str, rank_str: str, width: int, height: int, fps: float,
) -> list[np.ndarray]:
    """Generate opening title card frames (~2 seconds)."""
    duration_frames = max(30, int(fps * 2.0))
    frames: list[np.ndarray] = []

    for i in range(duration_frames):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        # Dark background with subtle gradient.
        frame[:, :] = (20, 20, 40)

        # Title text (centered, white).
        cv2.putText(
            frame, title_text,
            (width // 2 - 150, height // 2 - 20),
            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA,
        )

        # Subtitle (rank).
        cv2.putText(
            frame, rank_str,
            (width // 2 - 50, height // 2 + 30),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 200), 1, cv2.LINE_AA,
        )

        # Bottom label.
        cv2.putText(
            frame, "Candidate Identity Reel",
            (width // 2 - 110, height - 40),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (120, 120, 140), 1, cv2.LINE_AA,
        )

        frames.append(frame)

    return frames


def _generate_end_card(
    title_text: str, rank_str: str, width: int, height: int, fps: float,
) -> list[np.ndarray]:
    """Generate closing/end card frames (~2 seconds)."""
    duration_frames = max(30, int(fps * 2.0))
    frames: list[np.ndarray] = []

    for i in range(duration_frames):
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:, :] = (20, 20, 40)

        cv2.putText(
            frame, "End of Reel",
            (width // 2 - 80, height // 2 - 30),
            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA,
        )

        cv2.putText(
            frame, title_text,
            (width // 2 - 120, height // 2 + 20),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 200), 1, cv2.LINE_AA,
        )

        cv2.putText(
            frame, rank_str,
            (width // 2 - 50, height // 2 + 60),
            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (120, 120, 140), 1, cv2.LINE_AA,
        )

        frames.append(frame)

    return frames


def _apply_overlay_text(frame: np.ndarray, title_text: str) -> np.ndarray:
    """Apply overlay text to a single frame (top-left corner, semi-transparent)."""
    overlay = frame.copy()
    # Semi-transparent background for text.
    cv2.rectangle(overlay, (5, 5), (250, 40), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

    cv2.putText(
        frame, title_text,
        (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA,
    )
    return frame


def _build_presentation_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    opening_card: bool,
    end_card: bool,
    overlay: bool,
    title_text: str,
) -> str:
    """Build a human-readable rationale for the presentation pass."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    features: list[str] = []
    if opening_card:
        features.append("opening card")
    if overlay:
        features.append("overlay text")
    if end_card:
        features.append("end card")

    features_str = ", ".join(features) if features else "no presentation elements"
    return (
        f"Presented reel for '{rep_label}' ({rep_key}) at {rank_str} "
        f"with {features_str}. Title: '{title_text}'."
    )
