import json
import subprocess
from pathlib import Path


def export_clip(video_path: str, out_mp4: str, t_start: float, t_end: float) -> None:
    duration = max(0.1, t_end - t_start)
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{t_start:.3f}",
        "-i",
        video_path,
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        out_mp4,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def write_sidecar(out_json: str, payload: dict) -> None:
    required_fields = {
        "event_type",
        "score",
        "reasons",
        "t_start",
        "t_peak",
        "t_end",
        "scoreboard_before",
        "scoreboard_after",
        "replay_signal",
        "audio_support",
        "warnings",
    }
    missing = sorted(required_fields - set(payload))
    if missing:
        raise ValueError(f"Sidecar is missing required fields: {', '.join(missing)}")
    Path(out_json).write_text(json.dumps(payload, indent=2), encoding="utf-8")
