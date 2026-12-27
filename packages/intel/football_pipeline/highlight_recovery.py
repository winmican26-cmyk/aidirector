from __future__ import annotations

import shutil
import subprocess
import tempfile
import uuid
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from .models import CandidateEvent


@dataclass
class HighlightSignalPoint:
    t: float
    frame_diff: float
    hist_diff: float
    edge_diff: float
    audio_zscore: float
    frame_diff_z: float = 0.0
    hist_diff_z: float = 0.0
    edge_diff_z: float = 0.0
    scene_cut_score: float = 0.0
    scene_cut_active: bool = False
    replay_burst_cluster_id: Optional[int] = None
    replay_burst_hits: int = 0
    replay_burst_density: float = 0.0
    replay_burst_active: bool = False
    candidate_window_id: Optional[int] = None
    selected: bool = False
    rejected: bool = True
    rejection_reason: Optional[str] = "not_in_candidate_window"

    def to_dict(self) -> dict:
        return asdict(self)


class HighlightRecoveryScorer:
    """
    Non-scoreboard highlight recovery for cut-heavy assets.

    This path intentionally operates independently from scoreboard parsing.
    It looks for dense scene-cut bursts plus optional audio support and emits
    separate highlight_recovery_candidate events.
    """

    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.sample_fps = 1.0
        self.scene_cut_threshold = 1.6
        self.cluster_gap_sec = 1.5
        self.min_cluster_hits = 3
        self.min_cluster_density = 0.45
        self.audio_support_z = 0.75
        self.min_candidate_score = 0.68

    def analyze_video(self, video_path: str) -> tuple[List[CandidateEvent], List[dict]]:
        points = self._sample_signal_points(video_path)
        if not points:
            return [], []

        self._normalize_scene_metrics(points)
        clusters = self._build_clusters(points)
        events = self._build_events_from_clusters(points, clusters)
        return events, [point.to_dict() for point in points]

    def _sample_signal_points(self, video_path: str) -> List[HighlightSignalPoint]:
        audio_by_sec = self._audio_zscores(video_path, step_sec=1.0)
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"Could not open video: {video_path}")

        native_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        sample_every = max(1, int(round(native_fps / self.sample_fps)))

        points: List[HighlightSignalPoint] = []
        prev_gray = None
        prev_hist = None
        prev_edges = None
        frame_idx = -1

        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            frame_idx += 1
            if frame_idx % sample_every != 0:
                continue

            t = frame_idx / native_fps
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            hist = cv2.normalize(hist, hist).flatten()
            edges = cv2.Canny(gray, 90, 180)

            if prev_gray is None or prev_hist is None or prev_edges is None:
                prev_gray = gray
                prev_hist = hist
                prev_edges = edges
                continue

            frame_diff = float(np.mean(cv2.absdiff(prev_gray, gray)))
            hist_diff = float(cv2.compareHist(prev_hist.astype(np.float32), hist.astype(np.float32), cv2.HISTCMP_BHATTACHARYYA))
            edge_diff = float(np.mean(cv2.absdiff(prev_edges, edges)))

            points.append(
                HighlightSignalPoint(
                    t=round(t, 3),
                    frame_diff=frame_diff,
                    hist_diff=hist_diff,
                    edge_diff=edge_diff,
                    audio_zscore=round(audio_by_sec.get(int(round(t)), 0.0), 3),
                )
            )

            prev_gray = gray
            prev_hist = hist
            prev_edges = edges

        cap.release()
        return points

    def _normalize_scene_metrics(self, points: List[HighlightSignalPoint]) -> None:
        frame_z = self._robust_zscores([point.frame_diff for point in points])
        hist_z = self._robust_zscores([point.hist_diff for point in points])
        edge_z = self._robust_zscores([point.edge_diff for point in points])

        for idx, point in enumerate(points):
            point.frame_diff_z = round(frame_z[idx], 3)
            point.hist_diff_z = round(hist_z[idx], 3)
            point.edge_diff_z = round(edge_z[idx], 3)

            strong_metric_count = sum(
                1 for value in (frame_z[idx], hist_z[idx], edge_z[idx]) if value >= 1.25
            )
            point.scene_cut_score = round(
                0.4 * max(0.0, frame_z[idx])
                + 0.35 * max(0.0, hist_z[idx])
                + 0.25 * max(0.0, edge_z[idx]),
                3,
            )
            point.scene_cut_active = (
                point.scene_cut_score >= self.scene_cut_threshold or strong_metric_count >= 2
            )

    def _build_clusters(self, points: List[HighlightSignalPoint]) -> List[dict]:
        active_points = [point for point in points if point.scene_cut_active]
        if not active_points:
            for point in points:
                point.rejection_reason = "scene_cut_cluster_missing"
            return []

        clusters: List[List[HighlightSignalPoint]] = []
        current: List[HighlightSignalPoint] = [active_points[0]]

        for point in active_points[1:]:
            if point.t - current[-1].t <= self.cluster_gap_sec:
                current.append(point)
            else:
                clusters.append(current)
                current = [point]
        clusters.append(current)

        cluster_records = []
        for cluster_id, cluster_points in enumerate(clusters, start=1):
            t_start = cluster_points[0].t
            t_end = cluster_points[-1].t
            duration = max(1.0, (t_end - t_start) + 1.0)
            hits = len(cluster_points)
            density = hits / duration
            peak_scene_cut_score = max(point.scene_cut_score for point in cluster_points)
            audio_peak = max(self._audio_peak_near(points, point.t, radius_sec=2.0) for point in cluster_points)
            cluster_score = round(
                0.45 * min(1.0, peak_scene_cut_score / 3.0)
                + 0.35 * min(1.0, density / 0.9)
                + 0.20 * min(1.0, max(0.0, audio_peak) / 2.0),
                3,
            )

            selected = (
                hits >= self.min_cluster_hits
                and density >= self.min_cluster_density
                and cluster_score >= self.min_candidate_score
            )

            rejection_reason = None
            if not selected:
                if hits < self.min_cluster_hits:
                    rejection_reason = "insufficient_scene_cut_hits"
                elif density < self.min_cluster_density:
                    rejection_reason = "scene_cut_density_too_low"
                else:
                    rejection_reason = "combined_signal_score_too_low"

            cluster_records.append(
                {
                    "cluster_id": cluster_id,
                    "t_start": round(t_start, 3),
                    "t_end": round(t_end, 3),
                    "hits": hits,
                    "density": round(density, 3),
                    "peak_scene_cut_score": round(peak_scene_cut_score, 3),
                    "audio_peak": round(audio_peak, 3),
                    "cluster_score": cluster_score,
                    "selected": selected,
                    "rejection_reason": rejection_reason,
                }
            )

            for point in points:
                if t_start <= point.t <= t_end:
                    point.replay_burst_cluster_id = cluster_id
                    point.replay_burst_hits = hits
                    point.replay_burst_density = round(density, 3)
                    point.replay_burst_active = selected
                    if selected:
                        point.candidate_window_id = cluster_id
                        point.selected = True
                        point.rejected = False
                        point.rejection_reason = None
                    elif point.rejection_reason in (None, "not_in_candidate_window"):
                        point.rejection_reason = rejection_reason

        return cluster_records

    def _build_events_from_clusters(self, points: List[HighlightSignalPoint], clusters: List[dict]) -> List[CandidateEvent]:
        events: List[CandidateEvent] = []

        for cluster in clusters:
            if not cluster["selected"]:
                continue

            window_points = [
                point for point in points
                if cluster["t_start"] <= point.t <= cluster["t_end"]
            ]
            peak_point = max(
                window_points,
                key=lambda point: (
                    point.scene_cut_score,
                    point.audio_zscore,
                    point.edge_diff_z,
                ),
            )

            t_start = max(0.0, cluster["t_start"] - 2.0)
            # Extend slightly past the cluster so the recovered window covers
            # the likely end of the broadcast transition rather than stopping
            # on the final detected cut frame.
            t_end = cluster["t_end"] + max(5.0, self.cfg.post_event_pad + 1.0)
            reasons = ["scene_cut_cluster", "replay_burst_detected"]
            if cluster["audio_peak"] >= self.audio_support_z:
                reasons.append("crowd_audio_spike")

            events.append(
                CandidateEvent(
                    event_type="highlight_recovery_candidate",
                    t_start=round(t_start, 3),
                    t_peak=round(peak_point.t, 3),
                    t_end=round(t_end, 3),
                    score=cluster["cluster_score"],
                    reasons=reasons,
                    evidence={
                        "recovery_path": "non_scoreboard",
                        "scene_cut_activity": {
                            "cluster_hits": cluster["hits"],
                            "cluster_density": cluster["density"],
                            "peak_scene_cut_score": cluster["peak_scene_cut_score"],
                            "peak_frame_diff_z": peak_point.frame_diff_z,
                            "peak_hist_diff_z": peak_point.hist_diff_z,
                            "peak_edge_diff_z": peak_point.edge_diff_z,
                        },
                        "replay_burst_evidence": {
                            "cluster_id": cluster["cluster_id"],
                            "cluster_start": cluster["t_start"],
                            "cluster_end": cluster["t_end"],
                            "hits": cluster["hits"],
                            "density": cluster["density"],
                        },
                        "audio_support": {
                            "peak_zscore": cluster["audio_peak"],
                        },
                    },
                    warnings=[],
                )
            )

        return self._dedupe(events)

    def _dedupe(self, events: List[CandidateEvent]) -> List[CandidateEvent]:
        if not events:
            return []

        events = sorted(events, key=lambda event: (-event.score, event.t_peak))
        kept: List[CandidateEvent] = []
        for event in events:
            if any(abs(event.t_peak - other.t_peak) < self.cfg.min_gap_between_clips for other in kept):
                continue
            kept.append(event)
        kept.sort(key=lambda event: event.t_peak)
        return kept

    def _audio_peak_near(self, points: List[HighlightSignalPoint], center_t: float, radius_sec: float) -> float:
        values = [
            point.audio_zscore
            for point in points
            if abs(point.t - center_t) <= radius_sec
        ]
        return max(values) if values else 0.0

    def _audio_zscores(self, video_path: str, step_sec: float) -> Dict[int, float]:
        ffmpeg_bin = self._resolve_ffmpeg()
        if ffmpeg_bin is None:
            return {}

        temp_dir = Path.cwd()
        wav_path = temp_dir / f".highlight_audio_{uuid.uuid4().hex}.wav"
        try:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                video_path,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                str(wav_path),
            ]
            subprocess.run(
                cmd,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            with wave.open(str(wav_path), "rb") as handle:
                frame_rate = handle.getframerate()
                frame_count = handle.getnframes()
                raw = handle.readframes(frame_count)
        except Exception:
            return {}
        finally:
            if wav_path.exists():
                try:
                    wav_path.unlink()
                except OSError:
                    pass

        if not raw:
            return {}

        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if audio.size == 0:
            return {}

        hop = max(1, int(step_sec * frame_rate))
        win = max(1, int(max(step_sec, 1.5) * frame_rate))
        rms_values: List[float] = []
        timestamps: List[int] = []

        max_start = max(1, len(audio) - win + 1)
        for start in range(0, max_start, hop):
            chunk = audio[start:start + win]
            rms = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
            timestamps.append(int(round(start / frame_rate)))
            rms_values.append(rms)

        zscores = self._robust_zscores(rms_values)
        return {
            ts: round(zscores[idx], 3)
            for idx, ts in enumerate(timestamps)
        }

    def _resolve_ffmpeg(self) -> Optional[str]:
        path = shutil.which("ffmpeg")
        if path:
            return path

        candidates = [
            Path(r"C:\Users\mican\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.0.1-full_build\bin\ffmpeg.exe"),
            Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
            Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return None

    def _robust_zscores(self, values: List[float]) -> List[float]:
        if not values:
            return []

        arr = np.array(values, dtype=np.float32)
        median = float(np.median(arr))
        mad = float(np.median(np.abs(arr - median)))
        scale = mad * 1.4826
        if scale < 1e-6:
            std = float(arr.std())
            scale = std if std >= 1e-6 else 1.0
        return [float((value - median) / scale) for value in arr]
