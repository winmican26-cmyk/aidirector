"""
Input video validation for football broadcast detection.

Inspects sampled frames from a video to classify it as:
  - valid_broadcast_candidate: looks like a live match broadcast with scoreboard
  - invalid_promo_or_nonmatch: promo, highlight, stats overlay, or non-match footage
  - unknown_needs_manual_review: inconclusive

Strategy (no ML, no magic):
1. Extract frames at configured timestamps
2. OCR each frame with Tesseract
3. Analyze OCR output for:
   - Promo phrases ("watch every match live", "streaming on", "subscribe", etc.)
   - Broadcaster branding ("CBS SPORTS", "Paramount+", "Sky", etc.)
   - Score-like patterns (compact "N-N" in consistent position)
   - Match context (team names, clock, "LIVE" indicator)
4. Classify based on evidence weights
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .ocr_backends import TesseractOCREngine
from .scoreboard import normalize_ocr_text, parse_score

# ---------------------------------------------------------------------------
# Known promo / advertising phrases
# ---------------------------------------------------------------------------
PROMO_PHRASES = [
    "watch every match", "streaming on", "subscribe", "more videos",
    "watch live", "available now", "don't miss", "get your tickets",
    "buy tickets", "official partner", "sponsored by", "presented by",
    "paramount+", "peacock", "espn+", "dazn", "amazon prime",
    "click here", "tap to", "download now", "sign up",
    "champions league", "europa league", "conference league",
    "premier league highlights", "match highlights",
    "full match replay", "extended highlights",
]

PROMO_KEYWORDS = [
    "paramount", "peacock", "dazn", "espn", "amazon", "prime",
    "cbs sports", "sky sports", "bt sport", "tnt sports",
    "subscribe", "streaming", "highlights", "replay",
]

# ---------------------------------------------------------------------------
# Broadcast candidate signals — must be match-specific, not generic
# ---------------------------------------------------------------------------
BROADCAST_SIGNALS = [
    "LIVE",  # live match indicator
]

# Weak signals — only count if combined with other evidence
WEAK_SIGNALS = [
    "HT", "FT", "ET",  # half-time, full-time, extra-time (also appear in stats)
]

# Team name fragments that suggest real match footage — must be 3+ chars to avoid false matches
TEAM_FRAGMENTS = [
    "PICKFORD", "TARKOWSKI", "GORDON", "ISAK", "SALIBA", "SAKA",
    "HAALAND", "DE BRUYNE", "SALAH", "VAN DIJK", "SON", "KANE",
    "VINICIUS", "BELLINGHAM", "MBAPPE", "LEWANDOWSKI",
    "MCI", "MUN", "LIV", "CHE", "TOT", "NEW", "AVL",
    "BAR", "RMA", "ATM", "PSG", "BAY", "DOR", "JUV", "MIL",
    "INT", "NAP", "ROM", "LAZ", "POR", "BEN", "AJA", "FEY",
    "ENG", "ESP", "FRA", "GER", "ITA", "POR", "NED", "BEL",
    "CRO", "ARG", "BRA", "URU", "COL", "MEX",
]


@dataclass
class ValidationResult:
    """Result of input video validation."""
    video_path: str | Path
    classification: str  # "valid_broadcast_candidate", "invalid_promo_or_nonmatch", "unknown_needs_manual_review"
    reason: str
    sampled_timestamps: List[float] = field(default_factory=list)
    ocr_texts: List[str] = field(default_factory=list)
    promo_phrases_found: List[str] = field(default_factory=list)
    score_like_patterns: List[dict] = field(default_factory=list)
    broadcast_signals: List[str] = field(default_factory=list)
    team_fragments: List[str] = field(default_factory=list)
    total_frames_sampled: int = 0
    frames_with_text: int = 0
    frames_with_scores: int = 0
    dominant_region: Optional[str] = None  # where text appears most

    def to_dict(self) -> dict:
        return {
            "video_path": str(self.video_path),
            "classification": self.classification,
            "reason": self.reason,
            "sampled_timestamps": self.sampled_timestamps,
            "total_frames_sampled": self.total_frames_sampled,
            "frames_with_text": self.frames_with_text,
            "frames_with_scores": self.frames_with_scores,
            "promo_phrases_found": self.promo_phrases_found,
            "score_like_patterns": self.score_like_patterns,
            "broadcast_signals": self.broadcast_signals,
            "team_fragments": self.team_fragments,
            "dominant_region": self.dominant_region,
        }


def validate_input(
    video_path: str | Path,
    *,
    sample_timestamps: Optional[List[float]] = None,
    ocr_backend=None,
    roi_candidates: Optional[List[Tuple[str, Tuple[int, int, int, int]]]] = None,
) -> ValidationResult:
    """
    Validate whether a video looks like a real football broadcast with a scoreboard.

    Args:
        video_path: Path to the video file.
        sample_timestamps: Timestamps to sample. Defaults to [5, 30, 60, 120, 180, 300, 420, 540].
        ocr_backend: Tesseract engine instance. Auto-created if None.
        roi_candidates: List of (label, roi) to test. Tests full top region if None.

    Returns:
        ValidationResult with classification and evidence.
    """
    import cv2

    video_path = Path(video_path)

    if sample_timestamps is None:
        sample_timestamps = [5.0, 30.0, 60.0, 120.0, 180.0, 300.0, 420.0, 540.0]

    if ocr_backend is None:
        ocr_backend = TesseractOCREngine()

    # Default ROI: full top strip
    if roi_candidates is None:
        roi_candidates = [("full_top_100", (0, 0, 1280, 100))]

    result = ValidationResult(
        video_path=video_path,
        classification="unknown_needs_manual_review",
        reason="validation incomplete",
        sampled_timestamps=sample_timestamps,
    )

    # Get video duration
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        result.classification = "unknown_needs_manual_review"
        result.reason = "could not open video file"
        return result

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    duration = total_frames / fps if fps > 0 else 0
    cap.release()

    if duration < 10:
        result.classification = "invalid_promo_or_nonmatch"
        result.reason = f"video too short ({duration:.1f}s) — likely a highlight clip, not a match broadcast"
        result.total_frames_sampled = 0
        return result

    # Filter timestamps to video duration
    valid_ts = [t for t in sample_timestamps if t < duration]
    if not valid_ts:
        valid_ts = [min(5.0, duration / 2)]

    result.sampled_timestamps = [round(t, 1) for t in valid_ts]

    # OCR each frame
    all_texts: List[str] = []
    promo_found: List[str] = []
    scores_found: List[dict] = []
    signals_found: List[str] = []
    teams_found: List[str] = []
    frames_with_text = 0
    frames_with_scores = 0

    for ts in valid_ts:
        # Extract frame — C-6 fix: subprocess.run with list args to prevent shell injection
        tmp_frame = os.path.join(os.environ.get("TEMP", "."), f"_val_frame_{os.getpid()}.jpg")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(ts), "-i", str(video_path),
                 "-frames:v", "1", "-q:v", "2", str(tmp_frame)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            continue
        if not os.path.exists(tmp_frame):
            continue

        for label, roi in roi_candidates:
            x1, y1, x2, y2 = roi
            crop_tmp = os.path.join(os.environ.get("TEMP", "."), f"_val_crop_{os.getpid()}.jpg")
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(tmp_frame),
                     "-vf", f"crop={x2-x1}:{y2-y1}:{x1}:{y1}",
                     "-q:v", "2", str(crop_tmp)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                continue
            if not os.path.exists(crop_tmp):
                continue

            # OCR via Tesseract
            if ocr_backend.is_available:
                out_txt = os.path.join(os.environ.get("TEMP", "."), f"_val_ocr_{os.getpid()}.txt")
                short_path = ocr_backend._get_short_path(crop_tmp) if hasattr(ocr_backend, '_get_short_path') else crop_tmp
                tessdata = ocr_backend._tessdata_dir if hasattr(ocr_backend, '_tessdata_dir') else None
                tess_env = dict(os.environ)
                if tessdata:
                    tess_env["TESSDATA_PREFIX"] = tessdata
                try:
                    with open(out_txt, "w", encoding="utf-8") as outf:
                        subprocess.run(
                            [str(ocr_backend._binary_path), str(short_path), "stdout", "--psm", "6"],
                            env=tess_env,
                            stdout=outf,
                            stderr=subprocess.DEVNULL,
                            check=False,
                        )
                except Exception:
                    pass
                if os.path.exists(out_txt):
                    with open(out_txt, encoding="utf-8", errors="replace") as handle:
                        text = handle.read()
                    os.remove(out_txt)
                else:
                    text = ""
            else:
                text = ""

            text = text.strip()
            # Clean up "Estimating resolution" and "Detected" noise
            clean_lines = [l.strip() for l in text.split("\n")
                          if l.strip() and not l.startswith("Estimating") and not l.startswith("Detected")]
            clean_text = "\n".join(clean_lines)

            if clean_text:
                all_texts.append(clean_text)
                frames_with_text += 1

            # Check for promo phrases
            text_upper = clean_text.upper()
            for phrase in PROMO_PHRASES:
                if phrase.upper() in text_upper:
                    if phrase not in promo_found:
                        promo_found.append(phrase)

            # Check for score patterns
            normalized = normalize_ocr_text(clean_text)
            home, away, conf = parse_score(normalized)
            if home is not None and away is not None and conf >= 0.3:
                # Filter out unrealistic scores
                if home <= 15 and away <= 15:
                    scores_found.append({
                        "timestamp": ts,
                        "roi": label,
                        "home": home,
                        "away": away,
                        "confidence": conf,
                        "raw_text": clean_text[:100],
                    })
                    frames_with_scores += 1

            # Check broadcast signals
            for sig in BROADCAST_SIGNALS:
                if sig in text_upper:
                    if sig not in signals_found:
                        signals_found.append(sig)

            # Check weak signals separately
            for sig in WEAK_SIGNALS:
                if sig in text_upper:
                    weak_key = f"weak:{sig}"
                    if weak_key not in signals_found:
                        signals_found.append(weak_key)

            # Check team fragments
            for team in TEAM_FRAGMENTS:
                if team in text_upper:
                    if team not in teams_found:
                        teams_found.append(team)

            os.remove(crop_tmp)

        os.remove(tmp_frame)

    result.total_frames_sampled = len(valid_ts)
    result.frames_with_text = frames_with_text
    result.frames_with_scores = frames_with_scores
    result.ocr_texts = [t[:200] for t in all_texts[:20]]  # cap for report
    result.promo_phrases_found = promo_found
    result.score_like_patterns = scores_found
    result.broadcast_signals = signals_found
    result.team_fragments = teams_found

    # -----------------------------------------------------------------------
    # Classification logic
    # -----------------------------------------------------------------------
    promo_score = len(promo_found)
    # Only count strong broadcast signals, not weak ones
    strong_signals = [s for s in signals_found if not s.startswith("weak:")]
    # Only count team fragments that are 4+ chars (3-letter codes are too noisy)
    significant_teams = [t for t in teams_found if len(t) >= 4]
    broadcast_score = len(strong_signals) + len(significant_teams) * 0.5
    score_evidence = len(scores_found)

    # A video is invalid promo/nonmatch if ANY of these are true:
    # 1. Promo phrases detected
    # 2. Too short to be a broadcast
    # 3. No score patterns AND no strong broadcast signals AND no significant team names
    # 4. Only weak signals (HT/FT/ET) without any score evidence
    has_real_broadcast_content = (
        score_evidence >= 1 or
        broadcast_score >= 1.0 or
        len(significant_teams) >= 3
    )

    if promo_score >= 1:
        result.classification = "invalid_promo_or_nonmatch"
        result.reason = (
            f"Found {promo_score} promo phrase(s): {', '.join(promo_found[:5])}. "
            f"This appears to be advertising or promotional content, not a live match broadcast."
        )
    elif duration < 60:
        result.classification = "invalid_promo_or_nonmatch"
        result.reason = (
            f"Video is only {duration:.0f}s long. "
            f"Too short to be a match broadcast — likely a highlight clip."
        )
    elif not has_real_broadcast_content:
        result.classification = "invalid_promo_or_nonmatch"
        reason_parts = []
        if not strong_signals:
            reason_parts.append("no strong broadcast signals")
        if score_evidence == 0:
            reason_parts.append("no score patterns found")
        if len(significant_teams) == 0:
            reason_parts.append("no significant team identifiers")
        weak_list = [s for s in signals_found if s.startswith("weak:")]
        if weak_list:
            reason_parts.append(f"only weak signals: {', '.join(weak_list)}")
        result.reason = (
            f"Video does not show real match broadcast content. "
            f"Reasons: {'; '.join(reason_parts)}. "
            f"A real football match broadcast with a visible scoreboard is required."
        )
    elif score_evidence >= 1 and duration >= 60:
        result.classification = "valid_broadcast_candidate"
        result.reason = (
            f"Found {score_evidence} score-like pattern(s) on a long-form video "
            f"({duration:.0f}s). This is sufficient evidence for a broadcast validation candidate."
        )
    elif score_evidence >= 1 and broadcast_score >= 1.0:
        result.classification = "valid_broadcast_candidate"
        result.reason = (
            f"Found {score_evidence} score-like pattern(s) and {broadcast_score:.1f} broadcast signal(s). "
            f"This appears to be a real match broadcast."
        )
    elif broadcast_score >= 1.5:
        result.classification = "valid_broadcast_candidate"
        result.reason = (
            f"Found strong broadcast signals: {', '.join(strong_signals[:3])}. "
            f"Likely a live match broadcast."
        )
    else:
        result.classification = "unknown_needs_manual_review"
        result.reason = (
            f"Some broadcast indicators found ({', '.join(strong_signals[:3] or significant_teams[:3])}) "
            f"but not fully conclusive. Manual review recommended."
        )

    return result


def write_validation_report(debug_dir: Path, result: ValidationResult) -> Path:
    """Write the input validation report as JSON."""
    report_path = debug_dir / "input_validation_report.json"
    report_path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return report_path
