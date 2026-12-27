from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import json
import math
import shutil
import subprocess
from typing import Any

import cv2
import numpy as np


@dataclass
class RenderIntegrityResult:
    clip_path: str
    source_video_path: str
    source_start_sec: float
    source_end_sec: float
    passed: bool
    failure_reason: str | None
    source_frames_dir: str
    rendered_frames_dir: str
    source_frame_stats: list[dict[str, Any]]
    rendered_frame_stats: list[dict[str, Any]]
    similarity_scores: list[float]
    placeholder_score: float
    notes: list[str]


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _run_ffmpeg(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _probe_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ]
    try:
        res = subprocess.check_output(cmd, text=True).strip()
        return float(res)
    except Exception:
        return 0.0


def _extract_frames_ffmpeg(
    video_path: Path,
    out_dir: Path,
    times_sec: list[float],
    prefix: str,
) -> list[Path]:
    _ensure_dir(out_dir)
    frames: list[Path] = []

    for idx, t in enumerate(times_sec):
        frame_path = out_dir / f"{prefix}_{idx:02d}.png"
        cmd = [
            "ffmpeg",
            "-y",
            "-threads", "1",
            "-ss", f"{max(t, 0.0):.3f}",  # fast keyframe seek before -i
            "-i", str(video_path),
            "-frames:v", "1",
            "-update", "1",
            str(frame_path),
        ]
        _run_ffmpeg(cmd)
        frames.append(frame_path)

    return frames


def _read_image(path: Path) -> np.ndarray:
    path_str = str(path)
    img = cv2.imread(path_str)
    
    # Fallback to direct file reading + imdecode for better stability on some Windows environments
    if img is None and path.exists():
        try:
            with open(path, "rb") as f:
                data = f.read()
                arr = np.frombuffer(data, np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except Exception:
            pass

    if img is None:
        raise RuntimeError(f"Failed to read image: {path}")
    return img


def _image_stats(img: np.ndarray) -> dict[str, Any]:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)

    # General green (for pitch detection)
    green_mask = (h >= 30) & (h <= 95) & (s >= 30) & (v >= 30)
    
    # "Unnatural" Green Screen (extremely saturated and bright, often specific hue)
    # Placeholder/Debug green is usually hue 60 (RGB 0,255,0)
    unnatural_green = (h >= 55) & (h <= 65) & (s >= 200) & (v >= 200)

    mean_bgr = img.mean(axis=(0, 1)).tolist()
    std_bgr = img.std(axis=(0, 1)).tolist()
    
    # Use Laplacian for texture measure (variance)
    laplacian_var = float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    
    # Adaptive Canny or just lower thresholds to find "real" grass texture
    edges = cv2.Canny(img, 30, 80)
    edge_density = float((edges > 0).mean())

    return {
        "shape": list(img.shape),
        "mean_bgr": [round(float(x), 3) for x in mean_bgr],
        "std_bgr": [round(float(x), 3) for x in std_bgr],
        "green_ratio": round(float(green_mask.mean()), 4),
        "unnatural_green_ratio": round(float(unnatural_green.mean()), 4),
        "edge_density": round(edge_density, 4),
        "texture_variance": round(laplacian_var, 2),
    }


def _resize_pair(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    if h <= 0 or w <= 0:
        raise RuntimeError("Invalid resize dimensions for similarity comparison")
    return cv2.resize(a, (w, h)), cv2.resize(b, (w, h))


def _frame_similarity(a: np.ndarray, b: np.ndarray) -> float:
    # Use multi-channel similarity for better color match sensitivity
    a2, b2 = _resize_pair(a, b)
    # Mean Absolute Error across all channels
    diff = np.mean(np.abs(a2.astype(np.float32) - b2.astype(np.float32))) / 255.0
    score = 1.0 - float(diff)
    return round(max(0.0, min(1.0, score)), 4)


def _placeholder_score(frame_stats: list[dict[str, Any]]) -> float:
    """
    Discriminates synthetic artifacts from real football pitch scenes.
    """
    if not frame_stats:
        return 1.0

    score = 0.0
    for stat in frame_stats:
        unnatural = stat["unnatural_green_ratio"]
        edges = stat["edge_density"]
        variance = stat["texture_variance"]
        
        local = 0.0
        # High unnatural green is a dead giveaway
        if unnatural > 0.30:
            local += 0.8
        
        # Extremely flat textures (debug artifacts or green screen)
        if variance < 20.0 and edges < 0.01:
            local += 0.5
            
        # Total lack of texture + high general green
        if stat["green_ratio"] > 0.80 and variance < 50.0:
            local += 0.3

        score += min(local, 1.0)

    return round(score / len(frame_stats), 4)


def audit_render_integrity(
    *,
    source_video_path: str | Path,
    clip_path: str | Path,
    source_start_sec: float,
    source_end_sec: float,
    work_dir: str | Path,
) -> RenderIntegrityResult:
    source_video = Path(source_video_path)
    clip_file = Path(clip_path)
    root = Path(work_dir)

    audit_dir = _ensure_dir(root / "render_integrity")

    if not source_video.exists():
        res = RenderIntegrityResult(
            clip_path=str(clip_file),
            source_video_path=str(source_video),
            source_start_sec=source_start_sec,
            source_end_sec=source_end_sec,
            passed=False,
            failure_reason="missing_source_video",
            source_frames_dir="",
            rendered_frames_dir="",
            source_frame_stats=[],
            rendered_frame_stats=[],
            similarity_scores=[],
            placeholder_score=1.0,
            notes=["Source video missing."],
        )
        with open(audit_dir / f"{clip_file.stem}_audit.json", "w", encoding="utf-8") as f:
            json.dump(asdict(res), f, indent=2)
        return res

    if not clip_file.exists():
        res = RenderIntegrityResult(
            clip_path=str(clip_file),
            source_video_path=str(source_video),
            source_start_sec=source_start_sec,
            source_end_sec=source_end_sec,
            passed=False,
            failure_reason="missing_rendered_clip",
            source_frames_dir="",
            rendered_frames_dir="",
            source_frame_stats=[],
            rendered_frame_stats=[],
            similarity_scores=[],
            placeholder_score=1.0,
            notes=["Rendered clip missing."],
        )
        with open(audit_dir / f"{clip_file.stem}_audit.json", "w", encoding="utf-8") as f:
            json.dump(asdict(res), f, indent=2)
        return res
    source_frames_dir = _ensure_dir(audit_dir / f"{clip_file.stem}_source")
    rendered_frames_dir = _ensure_dir(audit_dir / f"{clip_file.stem}_rendered")

    # Sample 3 frames: early / mid / late from source segment and corresponding output clip timeline
    # Probe actual durations to avoid seeking past EOF
    actual_segment_dur = _probe_duration(clip_file)
    # If the clip is 0s or unusable, we'll fail later but need to avoid ffmpeg crash now
    safe_clip_dur = max(actual_segment_dur, 0.1)
    
    # We still want to compare against the source segment as planned
    planned_segment_dur = max(source_end_sec - source_start_sec, 0.5)
    
    src_times = [
        source_start_sec + planned_segment_dur * 0.20,
        source_start_sec + planned_segment_dur * 0.50,
        source_start_sec + planned_segment_dur * 0.80,
    ]
    # Clamp src_times to source video duration if needed? Source is likely long enough.
    
    out_times = [
        safe_clip_dur * 0.20,
        safe_clip_dur * 0.50,
        safe_clip_dur * 0.80,
    ]

    src_frame_paths = _extract_frames_ffmpeg(source_video, source_frames_dir, src_times, "src")
    out_frame_paths = _extract_frames_ffmpeg(clip_file, rendered_frames_dir, out_times, "out")

    src_imgs = [_read_image(p) for p in src_frame_paths]
    out_imgs = [_read_image(p) for p in out_frame_paths]

    src_stats = [_image_stats(img) for img in src_imgs]
    out_stats = [_image_stats(img) for img in out_imgs]

    sims = [_frame_similarity(a, b) for a, b in zip(src_imgs, out_imgs)]
    placeholder = _placeholder_score(out_stats)

    notes: list[str] = []
    failure_reason: str | None = None
    passed = True

    # Hard fail if output looks synthetic/placeholder
    if placeholder >= 0.6:
        passed = False
        failure_reason = "render_placeholder_detected"
        notes.append("Rendered frames look synthetic/placeholder-like.")

    # Hard fail if output diverges too much from source segment
    avg_sim = sum(sims) / len(sims) if sims else 0.0
    if avg_sim < 0.35:
        passed = False
        failure_reason = failure_reason or "render_source_mismatch"
        notes.append(f"Low source/output similarity: {avg_sim:.3f}")

    result = RenderIntegrityResult(
        clip_path=str(clip_file),
        source_video_path=str(source_video),
        source_start_sec=round(source_start_sec, 3),
        source_end_sec=round(source_end_sec, 3),
        passed=passed,
        failure_reason=failure_reason,
        source_frames_dir=str(source_frames_dir),
        rendered_frames_dir=str(rendered_frames_dir),
        source_frame_stats=src_stats,
        rendered_frame_stats=out_stats,
        similarity_scores=sims,
        placeholder_score=placeholder,
        notes=notes,
    )

    with open(audit_dir / f"{clip_file.stem}_audit.json", "w", encoding="utf-8") as f:
        json.dump(asdict(result), f, indent=2)

    return result
