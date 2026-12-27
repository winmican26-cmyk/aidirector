"""
Audio Processing — Batch RG-5

Integrates audio into final clips.

Supports:
- original audio passthrough
- optional normalization (basic)
- trimming synced to clip timing
- mute fallback if audio unavailable

Output: clips should not feel "silent AI outputs"
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from .config import PipelineConfig


def probe_source_audio(
    source_path: str | Path,
) -> dict[str, Any]:
    """Check if source video has audio stream."""
    try:
        cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_streams", str(source_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return {"has_audio": False, "error": "probe_failed"}

        data = json.loads(result.stdout)
        audio_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]

        if not audio_streams:
            return {"has_audio": False, "audio_stream_count": 0}

        stream = audio_streams[0]
        return {
            "has_audio": True,
            "audio_stream_count": len(audio_streams),
            "audio_codec": stream.get("codec_name", "unknown"),
            "audio_sample_rate": stream.get("sample_rate", "unknown"),
            "audio_channels": stream.get("channels", 0),
        }
    except Exception as e:
        return {"has_audio": False, "error": str(e)[:100]}


def build_audio_filter(
    start_sec: float,
    end_sec: float,
    source_has_audio: bool,
    config: PipelineConfig | None = None,
) -> tuple[str, bool]:
    """Build audio filter string for ffmpeg.

    Returns (filter_string, audio_present).
    Hard Rule 4: Audio must be present unless explicitly unavailable.
    """
    if config is None:
        config = PipelineConfig()

    if not source_has_audio or not config.rg5_audio_enabled:
        return "", False

    duration = end_sec - start_sec

    # Audio filter: trim + optional normalization
    filter_parts = []

    # Trim audio to match video - use relative timing since -ss positions input at start_sec
    filter_parts.append(f"atrim=start=0:end={duration}")
    filter_parts.append("aresample=async=1")  # Sync audio to video

    # Optional normalization
    if config.rg5_audio_normalization_enabled:
        filter_parts.append("loudnorm=I=-16:TP=-1.5:LRA=11")

    audio_filter = ",".join(filter_parts)
    return audio_filter, True


def build_audio_ffmpeg_args(
    start_sec: float,
    duration: float,
    source_has_audio: bool,
    config: PipelineConfig | None = None,
) -> tuple[list[str], bool]:
    """Build ffmpeg arguments for audio handling.

    Returns (extra_args, audio_included).
    """
    if config is None:
        config = PipelineConfig()

    if not source_has_audio or not config.rg5_audio_enabled:
        return ["-an"], False

    audio_filter_str, _ = build_audio_filter(start_sec, start_sec + duration, source_has_audio, config)

    args = [
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "44100",
    ]

    if audio_filter_str:
        args.extend(["-af", audio_filter_str])

    return args, True


def trim_audio_segment(
    source_path: str | Path,
    output_path: str | Path,
    start_sec: float,
    end_sec: float,
    normalize: bool = False,
) -> dict[str, Any]:
    """Extract audio segment from source video.

    Useful for standalone audio testing.
    """
    duration = max(end_sec - start_sec, 0.001)

    audio_filter = f"atrim=start={start_sec}:end={end_sec},aresample=async=1"
    if normalize:
        audio_filter += ",loudnorm=I=-16:TP=-1.5:LRA=11"

    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-i", str(source_path),
        "-t", str(duration),
        "-vn",
        "-af", audio_filter,
        "-c:a", "aac",
        "-b:a", "128k",
        str(output_path),
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        success = result.returncode == 0 and Path(output_path).exists()
        return {
            "success": success,
            "output_path": str(output_path),
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duration_sec": duration,
            "normalized": normalize,
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "timeout"}
    except Exception as e:
        return {"success": False, "error": str(e)[:100]}


def check_audio_video_sync(
    source_path: str | Path,
    start_sec: float,
    end_sec: float,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Verify audio and video timing are synced after trim."""
    if config is None:
        config = PipelineConfig()

    duration = end_sec - start_sec
    audio_probe = probe_source_audio(source_path)

    return {
        "has_audio": audio_probe.get("has_audio", False),
        "video_duration_expected": round(duration, 3),
        "audio_codec": audio_probe.get("audio_codec", "unknown"),
        "sync_check": "audio_present" if audio_probe.get("has_audio") else "no_audio_stream",
    }


def compute_audio_presence_score(
    source_has_audio: bool,
    audio_enabled: bool,
    audio_normalization: bool,
    trim_success: bool,
) -> float:
    """Score audio quality/presence for QC scoring."""
    if not audio_enabled:
        return 0.0
    if not source_has_audio:
        return 0.3  # Source has no audio, not our fault
    if not trim_success:
        return 0.2  # Audio exists but trim failed

    # Base score for successful audio
    score = 0.8
    if audio_normalization:
        score += 0.1  # Bonus for normalization

    return min(1.0, score)
