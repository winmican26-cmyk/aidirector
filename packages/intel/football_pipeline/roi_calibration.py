"""
ROI Calibration helper for scoreboard region.

Extracts representative frames from a real video, saves full frames
and ROI crops, runs OCR on each crop, and produces a calibration report.

This makes it easy to verify whether the configured ROI actually covers
the scoreboard and whether the OCR backend can read it.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from .ocr_backends import OCREngine
from .scoreboard import ScoreboardReader, normalize_ocr_text, parse_score, preprocess_for_ocr


@dataclass
class CalibFrame:
    """One calibration frame with OCR results."""
    frame_index: int
    timestamp: float
    full_frame_path: Optional[str] = None
    roi_crop_path: Optional[str] = None
    raw_text: str = ""
    normalized_text: str = ""
    parsed_home: Optional[int] = None
    parsed_away: Optional[int] = None
    parse_valid: bool = False
    ocr_confidence: float = 0.0
    failure_reason: Optional[str] = None


@dataclass
class CalibrationReport:
    """Complete ROI calibration report."""
    video_path: str
    roi: Tuple[int, int, int, int]
    backend_name: str
    backend_binary_path: Optional[str]
    total_frames_extracted: int
    frames: list[CalibFrame] = field(default_factory=list)
    parse_success_count: int = 0
    parse_failure_count: int = 0
    unique_scores: list[str] = field(default_factory=list)
    parsed_state_counts: dict[str, int] = field(default_factory=dict)
    candidate_rankings: list[dict] = field(default_factory=list)

    def summarize(self) -> dict:
        return {
            "video_path": self.video_path,
            "roi": list(self.roi),
            "backend_name": self.backend_name,
            "backend_binary_path": self.backend_binary_path,
            "total_frames_extracted": self.total_frames_extracted,
            "parse_success_count": self.parse_success_count,
            "parse_failure_count": self.parse_failure_count,
            "unique_scores": self.unique_scores,
            "parsed_state_counts": self.parsed_state_counts,
            "candidate_rankings": self.candidate_rankings,
            "frames": [
                {
                    "frame_index": f.frame_index,
                    "timestamp": round(f.timestamp, 3),
                    "full_frame_path": f.full_frame_path,
                    "roi_crop_path": f.roi_crop_path,
                    "raw_text": f.raw_text,
                    "normalized_text": f.normalized_text,
                    "parsed_home": f.parsed_home,
                    "parsed_away": f.parsed_away,
                    "parse_valid": f.parse_valid,
                    "ocr_confidence": round(f.ocr_confidence, 4),
                    "failure_reason": f.failure_reason,
                }
                for f in self.frames
            ],
        }


def extract_calib_frames(
    video_path: str,
    roi: Tuple[int, int, int, int],
    ocr_engine: OCREngine,
    debug_dir: Path,
    *,
    num_frames: int = 5,
    timestamps: Optional[list[float]] = None,
    save_full_frames: bool = True,
    save_roi_crops: bool = True,
    preprocessing_config: Optional[dict] = None,
) -> CalibrationReport:
    """
    Extract representative frames from a video, run OCR on the ROI,
    and produce a calibration report.

    Args:
        video_path: Path to the video file.
        roi: (x1, y1, x2, y2) scoreboard region.
        ocr_engine: OCR backend to use.
        debug_dir: Directory to save frames and report.
        num_frames: Number of evenly-spaced frames to extract.
        save_full_frames: Whether to save full video frames.
        save_roi_crops: Whether to save ROI crops.
        preprocessing_config: Optional dict with preprocessing overrides.

    Returns:
        CalibrationReport with all results.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    cap.release()

    if total_frames <= 0:
        raise RuntimeError(f"Video has no frames: {video_path}")

    if timestamps:
        indices = np.array([min(total_frames - 1, max(0, int(round(ts * fps)))) for ts in timestamps], dtype=int)
    else:
        indices = np.linspace(0, max(0, total_frames - 1), num_frames).astype(int)

    report = CalibrationReport(
        video_path=str(video_path),
        roi=roi,
        backend_name=ocr_engine.name,
        backend_binary_path=ocr_engine.binary_path,
        total_frames_extracted=0,
    )

    # Preprocessing defaults
    pconf = preprocessing_config or {}
    upscale = pconf.get("upscale_factor", 2.0)
    blur_k = pconf.get("blur_ksize", 3)
    adaptive = pconf.get("use_adaptive_threshold", True)
    adb_block = pconf.get("adaptive_block_size", 11)
    adb_c = pconf.get("adaptive_c", 2)

    cap = cv2.VideoCapture(video_path)
    for i, frame_idx in enumerate(indices):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(frame_idx))
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        t = frame_idx / fps if fps > 0 else 0.0
        calib = CalibFrame(frame_index=int(frame_idx), timestamp=round(t, 3))

        # Save full frame
        if save_full_frames:
            full_path = debug_dir / f"calib_full_f{frame_idx:06d}.png"
            cv2.imwrite(str(full_path), frame)
            calib.full_frame_path = str(full_path)

        # Extract ROI crop
        x1, y1, x2, y2 = roi
        h, w = frame.shape[:2]
        crop = frame[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]

        if crop.size == 0:
            calib.failure_reason = "roi_out_of_bounds"
            report.frames.append(calib)
            report.parse_failure_count += 1
            continue

        # Save crop
        if save_roi_crops:
            crop_path = debug_dir / f"calib_roi_f{frame_idx:06d}.png"
            cv2.imwrite(str(crop_path), crop)
            calib.roi_crop_path = str(crop_path)

        # Preprocess
        preprocessed = preprocess_for_ocr(
            crop,
            upscale_factor=upscale,
            blur_ksize=blur_k,
            use_adaptive=adaptive,
            adaptive_block=adb_block,
            adaptive_c=adb_c,
        )

        # OCR
        try:
            ocr_result = ocr_engine.read_text(preprocessed)
        except Exception as exc:
            ocr_result = None
            calib.failure_reason = f"ocr_error:{type(exc).__name__}"

        if ocr_result is not None:
            calib.raw_text = ocr_result.raw_text
            calib.ocr_confidence = ocr_result.confidence
            calib.normalized_text = normalize_ocr_text(ocr_result.raw_text)

        if (not calib.raw_text.strip()) and calib.roi_crop_path and getattr(ocr_engine, "name", "") == "tesseract":
            fallback_text = _shell_read_tesseract(Path(calib.roi_crop_path), ocr_engine)
            if fallback_text:
                calib.raw_text = fallback_text
                calib.ocr_confidence = max(calib.ocr_confidence, 0.6)
                calib.normalized_text = normalize_ocr_text(fallback_text)
                calib.failure_reason = None

        home, away, parse_conf = parse_score(calib.normalized_text)

        if home is not None and away is not None and parse_conf >= 0.4:
            calib.parsed_home = home
            calib.parsed_away = away
            calib.parse_valid = True
            report.parse_success_count += 1
            score_str = f"{home}-{away}"
            report.parsed_state_counts[score_str] = report.parsed_state_counts.get(score_str, 0) + 1
            if score_str not in report.unique_scores:
                report.unique_scores.append(score_str)
        else:
            calib.failure_reason = "parse_failed_or_low_confidence"
            report.parse_failure_count += 1

        report.frames.append(calib)
        report.total_frames_extracted += 1

    cap.release()
    return report


def _shell_read_tesseract(crop_path: Path, ocr_engine: OCREngine) -> str:
    binary = getattr(ocr_engine, "_binary_path", None)
    if not binary:
        return ""
    tessdata = getattr(ocr_engine, "_tessdata_dir", None)
    short_crop = ocr_engine._get_short_path(str(crop_path)) if hasattr(ocr_engine, "_get_short_path") else str(crop_path)
    out_txt = crop_path.with_suffix(".ocr.txt")
    if tessdata:
        cmd = (
            f'set "TESSDATA_PREFIX={tessdata}" && '
            f'"{binary}" "{short_crop}" stdout --psm 6 >"{out_txt}" 2>&1'
        )
    else:
        cmd = f'"{binary}" "{short_crop}" stdout --psm 6 >"{out_txt}" 2>&1'
    os.system(cmd)
    try:
        if not out_txt.exists():
            return ""
        raw = out_txt.read_text(encoding="utf-8", errors="replace")
        lines = [
            line.strip()
            for line in raw.splitlines()
            if line.strip() and not line.startswith("Estimating") and not line.startswith("Detected")
        ]
        return " ".join(lines)
    finally:
        if out_txt.exists():
            try:
                out_txt.unlink()
            except OSError:
                pass


def save_calibration_report(debug_dir: Path, report: CalibrationReport) -> Path:
    """Save the calibration report as JSON."""
    report_path = debug_dir / "roi_calibration_report.json"
    report_path.write_text(json.dumps(report.summarize(), indent=2), encoding="utf-8")
    return report_path


def refine_roi_candidates(
    base_roi: Tuple[int, int, int, int],
    *,
    frame_w: int,
    frame_h: int,
    margin: int = 8,
) -> list[tuple[str, Tuple[int, int, int, int]]]:
    """
    Build deterministic, narrowly refined ROI candidates around a known-good ROI.

    This is intentionally conservative. It reuses the prior winning ROI and only
    explores small shifts / expansions around it.
    """
    x1, y1, x2, y2 = base_roi

    def clamp_roi(roi: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        rx1, ry1, rx2, ry2 = roi
        rx1 = max(0, min(frame_w - 1, rx1))
        ry1 = max(0, min(frame_h - 1, ry1))
        rx2 = max(rx1 + 1, min(frame_w, rx2))
        ry2 = max(ry1 + 1, min(frame_h, ry2))
        return rx1, ry1, rx2, ry2

    raw_candidates = [
        ("base_roi", (x1, y1, x2, y2)),
        ("base_expand", (x1 - margin, y1, x2 + margin, y2 + margin)),
        ("base_tight", (x1 + margin, y1, x2 - margin, y2)),
        ("base_shift_left", (x1 - margin, y1, x2 - margin, y2)),
        ("base_shift_right", (x1 + margin, y1, x2 + margin, y2)),
    ]

    seen: set[Tuple[int, int, int, int]] = set()
    candidates: list[tuple[str, Tuple[int, int, int, int]]] = []
    for label, roi in raw_candidates:
        clamped = clamp_roi(roi)
        if clamped in seen:
            continue
        seen.add(clamped)
        candidates.append((label, clamped))
    return candidates


def refine_subregion_candidates(
    base_roi: Tuple[int, int, int, int],
    *,
    frame_w: int,
    frame_h: int,
    margin: int = 10,
) -> list[tuple[str, Tuple[int, int, int, int]]]:
    """
    Build deterministic sub-region candidates inside an existing ROI.
    """
    x1, y1, x2, y2 = base_roi
    width = max(1, x2 - x1)
    height = max(1, y2 - y1)

    raw_candidates = [
        ("sub_full", base_roi),
        ("sub_tight", (x1 + margin, y1, x2 - margin, y2)),
        ("sub_upper", (x1, y1, x2, y2 - margin)),
        ("sub_tight_upper", (x1 + margin, y1, x2 - margin, y2 - margin)),
    ]

    def clamp_roi(roi: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        rx1, ry1, rx2, ry2 = roi
        rx1 = max(0, min(frame_w - 1, rx1))
        ry1 = max(0, min(frame_h - 1, ry1))
        rx2 = max(rx1 + 1, min(frame_w, rx2))
        ry2 = max(ry1 + 1, min(frame_h, ry2))
        return rx1, ry1, rx2, ry2

    seen: set[Tuple[int, int, int, int]] = set()
    candidates: list[tuple[str, Tuple[int, int, int, int]]] = []
    for label, roi in raw_candidates:
        clamped = clamp_roi(roi)
        if clamped in seen:
            continue
        seen.add(clamped)
        candidates.append((label, clamped))
    return candidates


def refine_segmentation_templates() -> list[str]:
    """
    Return names of logical segmentation templates to evaluate within an ROI.
    """
    return [
        "full",
        "full_segmented",
        "score_only",
        "clock_only",
        "left_mid_right",
        "narrow_numeric",
        "logical_blocks",
    ]


def rank_segmentation_templates(summaries: list[dict]) -> list[dict]:
    """
    Rank segmentation templates by precision (success rate) and nonsense count.
    """
    return sorted(
        summaries,
        key=lambda x: (
            x.get("parse_success_rate", 0.0),
            -x.get("nonsense_state_count", 99),
            -x.get("nonsense_read_count", 999),
        ),
        reverse=True,
    )


def calibrate_candidate_rois(
    video_path: str,
    candidate_rois: list[tuple[str, Tuple[int, int, int, int]]],
    ocr_engine: OCREngine,
    debug_dir: Path,
    *,
    num_frames: int = 5,
    timestamps: Optional[list[float]] = None,
    preprocessing_config: Optional[dict] = None,
) -> tuple[Tuple[int, int, int, int], CalibrationReport]:
    """
    Evaluate several ROI candidates, rank them, and persist the best report.
    """
    if not candidate_rois:
        raise ValueError("candidate_rois must not be empty")

    best_report: Optional[CalibrationReport] = None
    rankings: list[dict] = []
    for label, roi in candidate_rois:
        report = extract_calib_frames(
            video_path,
            roi,
            ocr_engine,
            debug_dir,
            num_frames=num_frames,
            timestamps=timestamps,
            save_full_frames=False,
            save_roi_crops=False,
            preprocessing_config=preprocessing_config,
        )
        rankings.append(
            {
                "label": label,
                "roi": list(roi),
                "parse_success_count": report.parse_success_count,
                "unique_scores": report.unique_scores,
                "parsed_state_counts": report.parsed_state_counts,
                "dominant_state_count": max(report.parsed_state_counts.values()) if report.parsed_state_counts else 0,
            }
        )
        if (
            best_report is None
            or (
                max(report.parsed_state_counts.values()) if report.parsed_state_counts else 0,
                -len(report.unique_scores),
                report.parse_success_count,
            ) > (
                max(best_report.parsed_state_counts.values()) if best_report.parsed_state_counts else 0,
                -len(best_report.unique_scores),
                best_report.parse_success_count,
            )
        ):
            best_report = report

    assert best_report is not None
    best_report.candidate_rankings = sorted(
        rankings,
        key=lambda item: (-item["dominant_state_count"], len(item["unique_scores"]), -item["parse_success_count"]),
    )

    # Re-run on the winning ROI with artifacts saved.
    best_full_report = extract_calib_frames(
        video_path,
        best_report.roi,
        ocr_engine,
        debug_dir,
        num_frames=num_frames,
        timestamps=timestamps,
        save_full_frames=True,
        save_roi_crops=True,
        preprocessing_config=preprocessing_config,
    )
    best_full_report.candidate_rankings = best_report.candidate_rankings
    save_calibration_report(debug_dir, best_full_report)
    return best_full_report.roi, best_full_report


def calibrate_from_video(
    video_path: str,
    roi: Tuple[int, int, int, int],
    ocr_engine: OCREngine,
    debug_dir: Path,
    *,
    num_frames: int = 5,
    timestamps: Optional[list[float]] = None,
    preprocessing_config: Optional[dict] = None,
) -> CalibrationReport:
    """
    One-call ROI calibration: extract frames, run OCR, save report.
    """
    debug_dir.mkdir(parents=True, exist_ok=True)
    report = extract_calib_frames(
        video_path, roi, ocr_engine, debug_dir,
        num_frames=num_frames,
        timestamps=timestamps,
        save_full_frames=True,
        save_roi_crops=True,
        preprocessing_config=preprocessing_config,
    )
    save_calibration_report(debug_dir, report)
    return report
