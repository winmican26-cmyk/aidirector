"""
Asset intake module for real football match broadcast files.

Accepts a local file path, confirms existence, inspects metadata,
and classifies whether it is likely usable for broadcast validation.

This is the clean intake path for user-supplied match files.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .io import write_asset_intake_report


@dataclass
class IntakeResult:
    """Result of asset intake inspection."""
    file_path: str | Path
    file_exists: bool = False
    file_size_bytes: int = 0
    duration_sec: float = 0.0
    fps: float = 0.0
    width: int = 0
    height: int = 0
    is_video: bool = False
    usable_for_broadcast: bool = False
    rejection_reason: Optional[str] = None
    classification: str = "unknown"  # "real_match_candidate", "too_short", "non_video", "missing"

    def to_dict(self) -> dict:
        return {
            "file_path": str(self.file_path),
            "file_exists": self.file_exists,
            "file_size_bytes": self.file_size_bytes,
            "file_size_mb": round(self.file_size_bytes / 1024 / 1024, 1),
            "duration_sec": round(self.duration_sec, 2),
            "fps": round(self.fps, 2),
            "width": self.width,
            "height": self.height,
            "is_video": self.is_video,
            "usable_for_broadcast": self.usable_for_broadcast,
            "rejection_reason": self.rejection_reason,
            "classification": self.classification,
        }


def inspect_video(file_path: str | Path) -> IntakeResult:
    """
    Inspect a video file and return structured metadata.

    Uses ffmpeg to probe the file without decoding frames.
    """
    import subprocess

    file_path = Path(file_path)
    result = IntakeResult(file_path=file_path)

    # Check file exists
    if not os.path.isfile(file_path):
        result.file_exists = False
        result.rejection_reason = f"File not found: {file_path}"
        result.classification = "missing"
        return result

    result.file_exists = True
    result.file_size_bytes = os.path.getsize(file_path)

    # Reject files that are too small to be video
    if result.file_size_bytes < 100 * 1024:  # < 100 KB
        result.rejection_reason = f"File too small ({result.file_size_bytes} bytes) — not a valid video"
        result.classification = "non_video"
        return result

    # Probe with ffmpeg
    try:
        probe_cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,duration",
            "-show_entries", "format=duration",
            "-of", "json",
            file_path,
        ]
        proc = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode != 0:
            result.rejection_reason = f"ffprobe failed (rc={proc.returncode}): {proc.stderr[:200]}"
            result.classification = "non_video"
            return result

        data = json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        result.rejection_reason = "ffprobe timed out"
        result.classification = "non_video"
        return result
    except json.JSONDecodeError as e:
        result.rejection_reason = f"ffprobe output not valid JSON: {e}"
        result.classification = "non_video"
        return result

    # Extract stream info
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    if not streams:
        result.rejection_reason = "No video stream found"
        result.classification = "non_video"
        return result

    stream = streams[0]
    result.is_video = True
    result.width = int(stream.get("width", 0))
    result.height = int(stream.get("height", 0))

    # Duration: prefer format duration (more reliable for mp4)
    duration_str = fmt.get("duration") or stream.get("duration", "0")
    try:
        result.duration_sec = float(duration_str)
    except (ValueError, TypeError):
        result.duration_sec = 0.0

    # FPS: parse r_frame_rate (e.g., "30/1" or "2997/100")
    fps_str = stream.get("r_frame_rate", "0/1")
    try:
        num, den = fps_str.split("/")
        result.fps = float(num) / float(den) if float(den) > 0 else 0.0
    except (ValueError, ZeroDivisionError):
        result.fps = 0.0

    # Classification
    if result.duration_sec < 10:
        result.usable_for_broadcast = False
        result.rejection_reason = f"Duration too short ({result.duration_sec:.1f}s)"
        result.classification = "too_short"
    elif result.duration_sec < 60:
        result.usable_for_broadcast = False
        result.rejection_reason = f"Duration only {result.duration_sec:.0f}s — likely a highlight clip, not a full broadcast"
        result.classification = "too_short"
    elif result.width < 640 or result.height < 360:
        result.usable_for_broadcast = False
        result.rejection_reason = f"Resolution too low ({result.width}x{result.height})"
        result.classification = "too_short"
    else:
        result.usable_for_broadcast = True
        result.classification = "real_match_candidate"

    return result


def write_intake_report(debug_dir: Path, result: IntakeResult) -> Path:
    """Write the asset intake report as JSON."""
    return write_asset_intake_report(debug_dir, result.to_dict())
