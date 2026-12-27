import os
import sys
import math
import json
import shutil
import hashlib
import subprocess
from dataclasses import dataclass
from typing import List, Tuple, Optional

import cv2
import numpy as np

# PySceneDetect
from scenedetect import open_video, SceneManager
from scenedetect.detectors import AdaptiveDetector, ContentDetector


# =========================
# CONFIG
# =========================

@dataclass
class Config:
    input_video: str
    output_dir: str = "output_shorts"
    temp_dir: str = "temp_work"

    # Export rules
    max_exports: int = 30
    target_clip_len: float = 10.0
    min_clip_len: float = 7.0
    max_clip_len: float = 12.0

    # Scene detection
    use_adaptive_first: bool = True
    adaptive_threshold: float = 3.2
    adaptive_min_scene_len_frames: int = 24   # ~1 sec at 24 fps
    content_threshold: float = 28.0
    content_min_scene_len_frames: int = 24

    # Candidate pruning
    min_gap_between_exports_sec: float = 20.0
    max_candidate_scene_len_sec: float = 20.0
    min_candidate_scene_len_sec: float = 1.2

    # Deduplication
    max_overlap_ratio: float = 0.45
    fingerprint_sample_frames: int = 6
    fingerprint_similarity_threshold: float = 0.92

    # FFmpeg output
    output_width: int = 1080
    output_height: int = 1920
    crf: int = 20
    preset: str = "medium"

    # Captions
    burn_captions: bool = False
    captions_file: Optional[str] = None  # external .srt if available

    # Optional audio-weighting
    use_audio_scoring: bool = True


# =========================
# HELPERS
# =========================

def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)

def run_cmd(cmd: List[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=check)

def ffprobe_json(path: str) -> dict:
    cmd = [
        "ffprobe", "-v", "error",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
        path
    ]
    result = run_cmd(cmd)
    return json.loads(result.stdout)

def get_video_info(path: str) -> Tuple[float, float, int, int]:
    meta = ffprobe_json(path)
    duration = float(meta["format"]["duration"])
    vstream = next(s for s in meta["streams"] if s["codec_type"] == "video")
    width = int(vstream["width"])
    height = int(vstream["height"])

    if "avg_frame_rate" in vstream and vstream["avg_frame_rate"] != "0/0":
        num, den = map(float, vstream["avg_frame_rate"].split("/"))
        fps = num / den if den else 25.0
    else:
        fps = 25.0

    return duration, fps, width, height

def clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))

def sec_to_hhmmss_ms(sec: float) -> str:
    ms = int((sec - int(sec)) * 1000)
    sec_i = int(sec)
    h = sec_i // 3600
    m = (sec_i % 3600) // 60
    s = sec_i % 60
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


# =========================
# SCENE DETECTION
# =========================

@dataclass
class CandidateScene:
    start: float
    end: float
    score: float = 0.0
    reason: str = ""
    fingerprint: Optional[np.ndarray] = None

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def center(self) -> float:
        return (self.start + self.end) / 2.0


def detect_scenes(video_path: str, cfg: Config) -> List[CandidateScene]:
    video = open_video(video_path)
    scene_manager = SceneManager()

    if cfg.use_adaptive_first:
        detector = AdaptiveDetector(
            adaptive_threshold=cfg.adaptive_threshold,
            min_scene_len=cfg.adaptive_min_scene_len_frames
        )
    else:
        detector = ContentDetector(
            threshold=cfg.content_threshold,
            min_scene_len=cfg.content_min_scene_len_frames
        )

    scene_manager.add_detector(detector)
    scene_manager.detect_scenes(video=video)
    scenes = scene_manager.get_scene_list()

    results = []
    for start_tc, end_tc in scenes:
        start = start_tc.get_seconds()
        end = end_tc.get_seconds()
        results.append(CandidateScene(start=start, end=end, reason="adaptive"))

    # Fallback if too few scenes
    if len(results) < 8:
        video = open_video(video_path)
        scene_manager = SceneManager()
        scene_manager.add_detector(ContentDetector(
            threshold=cfg.content_threshold,
            min_scene_len=cfg.content_min_scene_len_frames
        ))
        scene_manager.detect_scenes(video=video)
        scenes = scene_manager.get_scene_list()

        fallback = []
        for start_tc, end_tc in scenes:
            start = start_tc.get_seconds()
            end = end_tc.get_seconds()
            fallback.append(CandidateScene(start=start, end=end, reason="content_fallback"))

        if len(fallback) > len(results):
            results = fallback

    return results


# =========================
# VIDEO / AUDIO SCORING
# =========================

def read_gray_frames(video_path: str, start_sec: float, end_sec: float, max_samples: int = 40) -> List[np.ndarray]:
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total_frames / fps if fps > 0 else 0

    start_sec = clamp(start_sec, 0, duration)
    end_sec = clamp(end_sec, 0, duration)
    if end_sec <= start_sec:
        cap.release()
        return []

    sample_times = np.linspace(start_sec, end_sec, num=max_samples)
    frames = []

    for t in sample_times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (320, 180))
        frames.append(gray)

    cap.release()
    return frames

def motion_score(frames: List[np.ndarray]) -> float:
    if len(frames) < 2:
        return 0.0
    diffs = []
    for i in range(1, len(frames)):
        diff = cv2.absdiff(frames[i], frames[i - 1])
        diffs.append(float(np.mean(diff)))
    if not diffs:
        return 0.0
    return float(np.percentile(diffs, 80))

def edge_score(frames: List[np.ndarray]) -> float:
    if len(frames) < 2:
        return 0.0
    diffs = []
    prev_edges = None
    for f in frames:
        edges = cv2.Canny(f, 80, 160)
        if prev_edges is not None:
            diff = cv2.absdiff(edges, prev_edges)
            diffs.append(float(np.mean(diff)))
        prev_edges = edges
    if not diffs:
        return 0.0
    return float(np.percentile(diffs, 80))

def brightness_score(frames: List[np.ndarray]) -> float:
    if not frames:
        return 0.0
    vals = [float(np.mean(f)) for f in frames]
    return float(np.mean(vals))

def extract_audio_peak_score(video_path: str, start_sec: float, end_sec: float, temp_wav: str) -> float:
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-to", str(end_sec),
        "-i", video_path,
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        temp_wav
    ]
    try:
        run_cmd(cmd)
    except subprocess.CalledProcessError:
        return 0.0

    try:
        import wave
        with wave.open(temp_wav, "rb") as wf:
            n = wf.getnframes()
            audio = wf.readframes(n)
            data = np.frombuffer(audio, dtype=np.int16).astype(np.float32)
            if len(data) == 0:
                return 0.0
            data = np.abs(data) / 32768.0
            return float(np.percentile(data, 95))
    except Exception:
        return 0.0
    finally:
        if os.path.exists(temp_wav):
            os.remove(temp_wav)

def compute_fingerprint(video_path: str, start_sec: float, end_sec: float, samples: int = 6) -> np.ndarray:
    cap = cv2.VideoCapture(video_path)
    times = np.linspace(start_sec, end_sec, num=samples)
    vecs = []

    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (16, 16))
        vec = small.flatten().astype(np.float32)
        vec /= (np.linalg.norm(vec) + 1e-8)
        vecs.append(vec)

    cap.release()

    if not vecs:
        return np.zeros((16 * 16,), dtype=np.float32)

    mean_vec = np.mean(np.stack(vecs), axis=0)
    mean_vec /= (np.linalg.norm(mean_vec) + 1e-8)
    return mean_vec

def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) + 1e-8
    return float(np.dot(a, b) / denom)

def score_candidate(video_path: str, cand: CandidateScene, cfg: Config, tmp_dir: str) -> float:
    frames = read_gray_frames(video_path, cand.start, cand.end, max_samples=36)
    if len(frames) < 4:
        return -999.0

    m = motion_score(frames)
    e = edge_score(frames)
    b = brightness_score(frames)

    # Bias toward short, energetic scenes
    duration_fit = 1.0 - abs(cand.duration - cfg.target_clip_len) / cfg.target_clip_len
    duration_fit = clamp(duration_fit, 0.0, 1.0)

    audio = 0.0
    if cfg.use_audio_scoring:
        temp_wav = os.path.join(tmp_dir, f"audio_{int(cand.start*1000)}.wav")
        audio = extract_audio_peak_score(video_path, cand.start, cand.end, temp_wav)

    # Weighted score
    score = (
        (m * 0.42) +
        (e * 0.28) +
        (b * 0.05) +
        (audio * 100.0 * 0.20) +
        (duration_fit * 25.0 * 0.05)
    )

    # Penalize very dark/static scenes
    if b < 25:
        score -= 10
    if m < 4:
        score -= 8

    return score


# =========================
# CANDIDATE BUILD / PRUNE
# =========================

def normalize_scene_lengths(raw_scenes: List[CandidateScene], duration: float, cfg: Config) -> List[CandidateScene]:
    final = []
    for s in raw_scenes:
        if s.duration < cfg.min_candidate_scene_len_sec:
            continue

        # Convert candidate scene into export-sized windows
        if s.duration <= cfg.max_clip_len:
            start = s.start
            end = s.end
            if end - start < cfg.min_clip_len:
                pad = (cfg.min_clip_len - (end - start)) / 2.0
                start -= pad
                end += pad
        else:
            center = s.center
            start = center - cfg.target_clip_len / 2.0
            end = center + cfg.target_clip_len / 2.0

        start = clamp(start, 0, duration)
        end = clamp(end, 0, duration)

        if end - start < cfg.min_clip_len:
            continue

        final.append(CandidateScene(start=start, end=end, reason=s.reason))

    return final

def overlaps(a: CandidateScene, b: CandidateScene) -> float:
    inter = max(0.0, min(a.end, b.end) - max(a.start, b.start))
    union = max(a.end, b.end) - min(a.start, b.start)
    return inter / union if union > 0 else 0.0

def select_best_unique(video_path: str, candidates: List[CandidateScene], cfg: Config) -> List[CandidateScene]:
    ensure_dir(cfg.temp_dir)

    # Score and fingerprint
    scored = []
    for c in candidates:
        c.score = score_candidate(video_path, c, cfg, cfg.temp_dir)
        if c.score < 0:
            continue
        c.fingerprint = compute_fingerprint(
            video_path, c.start, c.end, samples=cfg.fingerprint_sample_frames
        )
        scored.append(c)

    scored.sort(key=lambda x: x.score, reverse=True)

    selected = []
    for cand in scored:
        reject = False
        for kept in selected:
            # Time spacing rule
            if abs(cand.center - kept.center) < cfg.min_gap_between_exports_sec:
                reject = True
                break

            # Overlap rule
            if overlaps(cand, kept) > cfg.max_overlap_ratio:
                reject = True
                break

            # Visual similarity rule
            sim = cosine_similarity(cand.fingerprint, kept.fingerprint)
            if sim >= cfg.fingerprint_similarity_threshold:
                reject = True
                break

        if not reject:
            selected.append(cand)

        if len(selected) >= cfg.max_exports:
            break

    # Sort by timeline for neat output naming
    selected.sort(key=lambda x: x.start)
    return selected


# =========================
# EXPORT
# =========================

def ffmpeg_vertical_filter(src_w: int, src_h: int) -> str:
    in_aspect = src_w / src_h
    out_aspect = 1080 / 1920

    # For landscape football footage, crop center to 9:16 after scaling height
    if in_aspect > out_aspect:
        return (
            "scale=-2:1920,"
            "crop=1080:1920:(iw-1080)/2:0"
        )
    else:
        return (
            "scale=1080:-2,"
            "crop=1080:1920:0:(ih-1920)/2"
        )

def export_clip(
    video_path: str,
    clip: CandidateScene,
    idx: int,
    cfg: Config,
    src_w: int,
    src_h: int
) -> str:
    ensure_dir(cfg.output_dir)

    out_path = os.path.join(cfg.output_dir, f"short_{idx:03d}_{int(clip.start)}s.mp4")

    vf = ffmpeg_vertical_filter(src_w, src_h)

    if cfg.burn_captions and cfg.captions_file and os.path.exists(cfg.captions_file):
        safe_srt = cfg.captions_file.replace("\\", "/").replace(":", "\\:")
        vf = f"{vf},subtitles='{safe_srt}'"

    cmd = [
        "ffmpeg", "-y",
        "-ss", sec_to_hhmmss_ms(clip.start),
        "-to", sec_to_hhmmss_ms(clip.end),
        "-i", video_path,
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", cfg.preset,
        "-crf", str(cfg.crf),
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        out_path
    ]

    run_cmd(cmd)
    return out_path


# =========================
# MAIN
# =========================

def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python strict_football_shorts.py input_video.mp4")
        sys.exit(1)

    input_video = sys.argv[1]
    if not os.path.exists(input_video):
        print(f"File not found: {input_video}")
        sys.exit(1)

    cfg = Config(input_video=input_video)

    if os.path.exists(cfg.temp_dir):
        shutil.rmtree(cfg.temp_dir, ignore_errors=True)
    ensure_dir(cfg.temp_dir)
    ensure_dir(cfg.output_dir)

    duration, fps, src_w, src_h = get_video_info(input_video)
    print(f"[INFO] Duration: {duration:.2f}s | FPS: {fps:.2f} | Size: {src_w}x{src_h}")

    raw_scenes = detect_scenes(input_video, cfg)
    print(f"[INFO] Raw scenes found: {len(raw_scenes)}")

    candidates = normalize_scene_lengths(raw_scenes, duration, cfg)
    print(f"[INFO] Candidates after normalization: {len(candidates)}")

    selected = select_best_unique(input_video, candidates, cfg)
    print(f"[INFO] Final selected clips: {len(selected)}")

    if not selected:
        print("[WARN] No clips selected.")
        sys.exit(0)

    manifest = []
    for i, clip in enumerate(selected, start=1):
        out_path = export_clip(input_video, clip, i, cfg, src_w, src_h)
        manifest.append({
            "file": out_path,
            "start": round(clip.start, 3),
            "end": round(clip.end, 3),
            "duration": round(clip.duration, 3),
            "score": round(clip.score, 3),
            "reason": clip.reason
        })
        print(f"[OK] Exported: {out_path}")

    with open(os.path.join(cfg.output_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print("[DONE] All exports completed.")
    print(f"[DONE] Output folder: {os.path.abspath(cfg.output_dir)}")


if __name__ == "__main__":
    main()
