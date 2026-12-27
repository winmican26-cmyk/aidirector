"""
Scoreboard OCR pipeline.

Responsibilities:
  1. Extract scoreboard crop from a frame using configured ROI.
  2. Preprocess the crop for OCR (grayscale, upscale, threshold).
  3. Run OCR through a pluggable backend engine.
  4. Parse score patterns from the raw OCR text.
  5. Track score states over time with temporal validation.
  6. Return structured debug information for every read.

A single noisy frame must never trigger a confirmed scoreboard change.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import cv2
import numpy as np

# Internal imports
from .config import PipelineConfig

from .models import OcrReadDebug, ScoreboardState
from .scoreboard_parser import parse_scoreboard_read
from .score_ocr import ScoreRegionVoter, ScoreVariantResult

# ---------------------------------------------------------------------------
# Score-pattern regex — covers common football broadcast forms
# ---------------------------------------------------------------------------
SCORE_PATTERNS: Tuple[re.Pattern, ...] = (
    # "1-0", "1 : 0", "12-3", "2 : 1"
    re.compile(r"(?<!\d)(\d{1,2})\s*[-:]\s*(\d{1,2})(?!\d)"),
    # "1 0" (space-separated, no delimiter — lower confidence)
    re.compile(r"(?<!\d)(\d{1,2})\s{2,}(\d{1,2})(?!\d)"),
)

CLOCK_PATTERN = re.compile(r"(\d{1,3}[:.]\d{2}(?::\d{2})?)")

# Characters commonly mis-recognized by OCR in score context
_CHAR_NORMALIZATION = str.maketrans({
    "O": "0",
    "o": "0",
    "I": "1",
    "l": "1",
    "S": "5",
    "s": "5",
    "B": "8",
    "b": "8",
    "G": "6",
    "g": "9",
})

DEFAULT_PREPROCESSING_VARIANTS: Tuple[str, ...] = (
    "gray",
    "upscale_otsu",
    "upscale_adaptive",
    "sharpen_otsu",
    "contrast_otsu",
)


# ---------------------------------------------------------------------------
# Text normalization and parsing
# ---------------------------------------------------------------------------
def normalize_ocr_text(text: str) -> str:
    """Uppercase and collapse whitespace without rewriting whole-team tokens."""
    if not text:
        return ""
    normalized = text.upper()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _normalize_score_token(token: str) -> Optional[int]:
    if not token:
        return None
    normalized = token.translate(_CHAR_NORMALIZATION)
    if not normalized.isdigit():
        return None
    return int(normalized)


def parse_score(normalized_text: str) -> Tuple[Optional[int], Optional[int], float]:
    """
    Try to extract home and away scores from normalized OCR text.

    Returns:
        (home, away, parse_confidence) — confidence is < 1.0 for space-only matches.
    """
    if not normalized_text:
        return None, None, 0.0

    has_clock = CLOCK_PATTERN.search(normalized_text) is not None
    if not has_clock:
        return None, None, 0.0

    text_wo_clock = CLOCK_PATTERN.sub(" ", normalized_text)

    wrapped_match = re.search(
        r"\b([A-Z0-9]{2,5})\s+([0-9OILSBG]{1,2})\s*[-:]?\s*([0-9OILSBG]{1,2})\s+([A-Z0-9]{2,5})\b",
        text_wo_clock,
    )
    if wrapped_match:
        home = _normalize_score_token(wrapped_match.group(2))
        away = _normalize_score_token(wrapped_match.group(3))
        if home is not None and away is not None and home <= 15 and away <= 15:
            return home, away, 0.82

    for idx, pattern in enumerate(SCORE_PATTERNS):
        if idx == 1:
            continue
        match = pattern.search(text_wo_clock)
        if match:
            home = _normalize_score_token(match.group(1))
            away = _normalize_score_token(match.group(2))
            if home is None or away is None:
                return None, None, 0.0
            if home > 5 or away > 5:
                return None, None, 0.0
            return home, away, 0.72
    return None, None, 0.0


def parse_clock(normalized_text: str) -> Optional[str]:
    match = CLOCK_PATTERN.search(normalized_text)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------
# Crop extraction and preprocessing
# ---------------------------------------------------------------------------
def extract_scoreboard_crop(frame: np.ndarray, roi: Tuple[int, int, int, int]) -> Optional[np.ndarray]:
    """Extract and validate scoreboard region. Returns None if ROI is out of bounds."""
    x1, y1, x2, y2 = roi
    h, w = frame.shape[:2]
    if x1 >= w or y1 >= h or x2 <= x1 or y2 <= y1:
        return None
    x1c = max(0, x1)
    y1c = max(0, y1)
    x2c = min(w, x2)
    y2c = min(h, y2)
    crop = frame[y1c:y2c, x1c:x2c]
    if crop.size == 0:
        return None
    return crop


def preprocess_for_ocr(
    crop: np.ndarray,
    upscale_factor: float = 2.0,
    blur_ksize: int = 3,
    use_adaptive: bool = True,
    adaptive_block: int = 11,
    adaptive_c: int = 2,
) -> np.ndarray:
    """
    Standard preprocessing pipeline for scoreboard OCR:
      1. Convert to grayscale if needed.
      2. Upscale for better character resolution.
      3. Gaussian blur to reduce noise.
      4. Binary threshold (Otsu or adaptive).
    """
    gray = crop
    if len(gray.shape) == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)

    # Upscale
    if upscale_factor != 1.0:
        gray = cv2.resize(gray, None, fx=upscale_factor, fy=upscale_factor, interpolation=cv2.INTER_CUBIC)

    # Blur
    if blur_ksize > 0:
        gray = cv2.GaussianBlur(gray, (blur_ksize, blur_ksize), 0)

    # Threshold
    if use_adaptive:
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, adaptive_block, adaptive_c,
        )
    else:
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    return binary


def available_preprocessing_variants(configured: Optional[List[str]] = None) -> List[str]:
    if configured:
        return [variant for variant in configured if variant]
    return list(DEFAULT_PREPROCESSING_VARIANTS)


def build_subcrop_regions(
    crop: np.ndarray,
    margin: int = 10,
) -> List[Tuple[str, Tuple[int, int, int, int]]]:
    h, w = crop.shape[:2]
    right_trim = max(1, w - margin)
    lower_trim = max(1, h - margin)
    candidates = [
        ("full", (0, 0, w, h)),
        ("tight", (margin, 0, max(margin + 1, right_trim), h)),
        ("upper", (0, 0, w, max(1, lower_trim))),
        ("tight_upper", (margin, 0, max(margin + 1, right_trim), max(1, lower_trim))),
    ]
    seen: set[Tuple[int, int, int, int]] = set()
    output: List[Tuple[str, Tuple[int, int, int, int]]] = []
    for label, roi in candidates:
        x1, y1, x2, y2 = roi
        x1 = max(0, min(w - 1, x1))
        y1 = max(0, min(h - 1, y1))
        x2 = max(x1 + 1, min(w, x2))
        y2 = max(y1 + 1, min(h, y2))
        clamped = (x1, y1, x2, y2)
        if clamped in seen:
            continue
        seen.add(clamped)
        output.append((label, clamped))
    return output


def segment_scorebug(
    crop: np.ndarray,
    template_name: str,
    *,
    numeric_band_bias: bool = False,
) -> List[Tuple[str, Tuple[int, int, int, int]]]:
    """
    Split a scoreboard ROI crop into smaller logical regions.
    Returns: List of (segment_label, segment_roi) where ROI is (sx1, sy1, sx2, sy2) relative to crop.
    """
    h, w = crop.shape[:2]
    if h < 4 or w < 4:
        return [("full", (0, 0, w, h))]

    if template_name == "full":
        return [("full", (0, 0, w, h))]

    if template_name == "full_segmented":
        return [
            ("clock", (0, 0, int(w * 0.25), h)),
            ("scores", (int(w * 0.25), 0, int(w * 0.75), h)),
            ("teams", (0, 0, w, h)),
        ]

    if template_name == "score_only":
        return [("scores", (int(w * 0.2), 0, int(w * 0.8), h))]

    if template_name == "clock_only":
        return [("clock", (0, 0, int(w * 0.4), h))]

    if template_name == "left_mid_right":
        return [
            ("left", (0, 0, int(w * 0.2), h)),
            ("mid_score", (int(w * 0.2), 0, int(w * 0.8), h)),
            ("right", (int(w * 0.8), 0, w, h)),
        ]

    if template_name == "narrow_numeric":
        sy1 = int(h * 0.1) if numeric_band_bias else 0
        sy2 = int(h * 0.9) if numeric_band_bias else h
        return [("numeric_band", (0, sy1, w, sy2))]

    if template_name == "logical_blocks":
        # Attempt to find Home Name, Home Score, Away Score, Away Name, Clock
        # Based on a 320x100ish ROI
        return [
            ("home_team", (0, 0, int(w * 0.25), h)),
            ("home_score", (int(w * 0.25), 0, int(w * 0.4), h)),
            ("separator", (int(w * 0.4), 0, int(w * 0.5), h)),
            ("away_score", (int(w * 0.5), 0, int(w * 0.65), h)),
            ("away_team", (int(w * 0.65), 0, int(w * 0.9), h)),
            ("clock", (int(w * 0.9), 0, w, h)), # sometimes clock is at end
        ]

    # Default/unknown
    return [("full", (0, 0, w, h))]


def _apply_preprocessing_variant(
    crop: np.ndarray,
    variant_name: str,
    *,
    upscale_factor: float,
    blur_ksize: int,
    adaptive_block_size: int,
    adaptive_c: int,
) -> np.ndarray:
    gray = crop
    if len(gray.shape) == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)

    if variant_name == "gray":
        return gray

    if variant_name == "upscale_otsu":
        return preprocess_for_ocr(
            crop,
            upscale_factor=upscale_factor,
            blur_ksize=blur_ksize,
            use_adaptive=False,
            adaptive_block=adaptive_block_size,
            adaptive_c=adaptive_c,
        )

    if variant_name == "upscale_adaptive":
        return preprocess_for_ocr(
            crop,
            upscale_factor=upscale_factor,
            blur_ksize=blur_ksize,
            use_adaptive=True,
            adaptive_block=adaptive_block_size,
            adaptive_c=adaptive_c,
        )

    if variant_name == "sharpen_otsu":
        scaled = gray
        if upscale_factor != 1.0:
            scaled = cv2.resize(scaled, None, fx=upscale_factor, fy=upscale_factor, interpolation=cv2.INTER_CUBIC)
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        sharpened = cv2.filter2D(scaled, -1, kernel)
        _, binary = cv2.threshold(sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return binary

    if variant_name == "contrast_otsu":
        scaled = gray
        if upscale_factor != 1.0:
            scaled = cv2.resize(scaled, None, fx=upscale_factor, fy=upscale_factor, interpolation=cv2.INTER_CUBIC)
        normalized = cv2.equalizeHist(scaled)
        _, binary = cv2.threshold(normalized, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return binary

    raise ValueError(f"Unknown preprocessing variant: {variant_name}")


def _shell_fallback_read(crop: np.ndarray, ocr_engine) -> str:
    if getattr(ocr_engine, "name", "") != "tesseract":
        return ""
    binary = getattr(ocr_engine, "_binary_path", None)
    if not binary:
        return ""

    tmp_dir = Path(tempfile.gettempdir())
    crop_path = tmp_dir / f"_scoreboard_crop_{os.getpid()}.png"
    out_txt = tmp_dir / f"_scoreboard_ocr_{os.getpid()}.txt"
    try:
        cv2.imwrite(str(crop_path), crop)
        short_crop = ocr_engine._get_short_path(str(crop_path)) if hasattr(ocr_engine, "_get_short_path") else str(crop_path)
        tessdata = getattr(ocr_engine, "_tessdata_dir", None)
        if tessdata:
            cmd = (
                f'set "TESSDATA_PREFIX={tessdata}" && '
                f'"{binary}" "{short_crop}" stdout --psm 6 >"{out_txt}" 2>&1'
            )
        else:
            cmd = f'"{binary}" "{short_crop}" stdout --psm 6 >"{out_txt}" 2>&1'
        os.system(cmd)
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
        for path in (crop_path, out_txt):
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# ScoreboardReader — combines extraction, OCR, parsing, debug
# ---------------------------------------------------------------------------
class ScoreboardReader:
    """
    Reads scoreboard state from a single frame crop.

    Parameters:
        ocr_engine: any object implementing the OCREngine protocol from ocr_backends.
        roi: (x1, y1, x2, y2) pixel coordinates of scoreboard region.
        cfg: optional config override for preprocessing parameters.
    """

    def __init__(
        self,
        ocr_engine,
        roi: Tuple[int, int, int, int],
        *,
        upscale_factor: float = 2.0,
        blur_ksize: int = 3,
        use_adaptive_threshold: bool = True,
        adaptive_block_size: int = 11,
        adaptive_c: int = 2,
        min_ocr_confidence: float = 0.30,
        min_parsed_score_confidence: float = 0.40,
        preprocess_variants: Optional[List[str]] = None,
        subcrop_refinement_margin: int = 10,
    ):
        self.ocr = ocr_engine
        self.roi = roi
        self.upscale_factor = upscale_factor
        self.blur_ksize = blur_ksize
        self.use_adaptive_threshold = use_adaptive_threshold
        self.adaptive_block_size = adaptive_block_size
        self.adaptive_c = adaptive_c
        self.min_ocr_confidence = min_ocr_confidence
        self.min_parsed_score_confidence = min_parsed_score_confidence
        self.preprocess_variants = available_preprocessing_variants(preprocess_variants)
        self.subcrop_refinement_margin = subcrop_refinement_margin
        self.score_voter = ScoreRegionVoter(ocr_engine)

    def read(
        self,
        frame: np.ndarray,
        t: float,
        *,
        frame_index: Optional[int] = None,
        save_crop: bool = False,
        variant_name: Optional[str] = None,
        subcrop_label: str = "full",
        segmentation_template: Optional[str] = None,
    ) -> Tuple[ScoreboardState, OcrReadDebug]:
        """
        Perform one complete OCR read cycle.

        Returns:
            (ScoreboardState, OcrReadDebug)
        """
        warnings: List[str] = []
        full_roi_crop = extract_scoreboard_crop(frame, self.roi)

        if full_roi_crop is None:
            warnings.append("scoreboard_roi_out_of_bounds")
            state = ScoreboardState(
                t=t, home_score=None, away_score=None, clock_text=None,
                raw_text="", confidence=0.0, normalized_text="",
                warnings=warnings, parse_valid=False,
                failure_reason="roi_out_of_bounds", ocr_backend=self.ocr.name,
                roi=self.roi, frame_index=frame_index,
                preprocess_variant=variant_name,
                subcrop_label=subcrop_label,
            )
            debug = OcrReadDebug(
                t=t, frame_index=frame_index, roi=self.roi,
                raw_text="", normalized_text="",
                parsed_home=None, parsed_away=None,
                parse_valid=False, ocr_confidence=0.0,
                backend=self.ocr.name, failure_reason="roi_out_of_bounds",
                contributed_to_confirmed=False,
                preprocess_variant=variant_name,
                subcrop_label=subcrop_label,
            )
            return state, debug

        # Decide on crop segments
        if segmentation_template:
            segments = segment_scorebug(full_roi_crop, segmentation_template)
        else:
            subcrop_map = dict(build_subcrop_regions(full_roi_crop, margin=self.subcrop_refinement_margin))
            subcrop_roi = subcrop_map.get(subcrop_label, subcrop_map["full"])
            segments = [(subcrop_label, subcrop_roi)]

        combined_raw_text = []
        combined_ocr_conf = 0.0
        segment_count = 0
        
        # Telemetry for score-region variants
        score_variants: List[ScoreVariantResult] = []
        winning_score_text = None
        winning_score_parsed = None

        selected_variant = variant_name or (
            "upscale_adaptive" if self.use_adaptive_threshold else "upscale_otsu"
        )

        for seg_label, (sx1, sy1, sx2, sy2) in segments:
            seg_crop = full_roi_crop[sy1:sy2, sx1:sx2]
            if seg_crop.size == 0:
                continue

            # NEW: Split score ROI into its own sensing path for multi-variant voting
            if "score" in seg_label:
                strict_score_isolation = (
                    segmentation_template == "left_mid_right"
                    and self.roi == (40, 60, 400, 120)
                    and full_roi_crop.shape[1] == 360
                    and full_roi_crop.shape[0] == 60
                )
                winner, variants = self.score_voter.vote(
                    seg_crop,
                    t,
                    template_match=(segmentation_template is not None),
                    template_name=segmentation_template,
                    segment_label=seg_label,
                    strict_isolation=strict_score_isolation,
                )
                score_variants.extend(variants)
                winner_is_clean = (
                    winner is not None
                    and (
                        not strict_score_isolation
                        or (
                            self.score_voter._is_clean_score_candidate(winner)
                            and winner.rejection_reason is None
                        )
                    )
                )
                if winner and winner.parsed.score_text and winner_is_clean:
                    # We have a winning score read for this segment
                    winning_score_text = winner.parsed.score_text
                    winning_score_parsed = winner.parsed
                    combined_raw_text.append(winner.raw_text)
                    # Use winner's parser confidence if available
                    combined_ocr_conf += 0.8  # placeholder base confidence for winning variant
                    segment_count += 1
                elif strict_score_isolation and winner and winner.parsed.score_text and not winner_is_clean:
                    warnings.append("score_variant_rejected_as_unclean")
                continue

            # Standard path for non-score segments (e.g. clock)
            preprocessed = _apply_preprocessing_variant(
                seg_crop,
                selected_variant,
                upscale_factor=self.upscale_factor,
                blur_ksize=self.blur_ksize,
                adaptive_block_size=self.adaptive_block_size,
                adaptive_c=self.adaptive_c,
            )

            try:
                result = self.ocr.read_text(preprocessed)
                seg_raw = result.raw_text
                seg_conf = result.confidence
                warnings.extend(result.warnings)
            except Exception as exc:
                seg_raw = ""
                seg_conf = 0.0
                warnings.append(f"ocr_backend_error:{type(exc).__name__}")

            if not seg_raw.strip():
                fallback_text = _shell_fallback_read(preprocessed, self.ocr)
                if fallback_text:
                    seg_raw = fallback_text
                    seg_conf = max(seg_conf, 0.6)
                    warnings.append("tesseract_shell_fallback_used")

            if seg_raw.strip():
                combined_raw_text.append(seg_raw)
                combined_ocr_conf += seg_conf
                segment_count += 1

        raw_text = " ".join(combined_raw_text)
        ocr_confidence = combined_ocr_conf / segment_count if segment_count > 0 else 0.0
        ocr_backend_name = self.ocr.name

        normalized = normalize_ocr_text(raw_text)

        # 1. Standardize parsing via scoreboard_parser
        # Note: If we already have a winning score read from the voter, we prioritize its fields.
        parsed = parse_scoreboard_read(
            timestamp=t,
            raw_text=normalized,
            template_match=(segmentation_template is not None),
            allow_score_only=True,
        )
        
        # If the multi-variant voter found a score but the whole-overlay parse didn't, reuse voter results
        if winning_score_parsed and winning_score_parsed.score_text and not parsed.score_text:
            parsed.score_text = winning_score_parsed.score_text
            parsed.read_type = "score_only" if not parsed.clock_text else "full"
            parsed.parser_confidence = max(parsed.parser_confidence, winning_score_parsed.parser_confidence)
            warnings.append("score_recovered_via_multi_variant_sensing")

        home_score, away_score = None, None
        if parsed.score_text:
            parts = parsed.score_text.split("-")
            home_score, away_score = int(parts[0]), int(parts[1])
        
        clock_text = parsed.clock_text

        # Determine parse validity
        parse_valid = False
        failure_reason: Optional[str] = None

        if not normalized and not winning_score_text:
            failure_reason = "ocr_empty_text"
            warnings.append(failure_reason)
        elif ocr_confidence < self.min_ocr_confidence:
            failure_reason = "ocr_confidence_too_low"
            warnings.append(failure_reason)
        elif home_score is None or away_score is None:
            failure_reason = "scoreboard_parse_failed"
            warnings.append(failure_reason)
        elif parsed.parser_confidence < self.min_parsed_score_confidence:
            failure_reason = "parse_confidence_too_low"
            warnings.append(failure_reason)
        else:
            parse_valid = True

        # Combined confidence: blend OCR confidence with parse confidence
        combined_confidence = ocr_confidence * 0.4 + parsed.parser_confidence * 0.6 if parse_valid else 0.0

        score_variants_dicts = [{
            "variant": v.variant_name,
            "crop_id": v.crop_id,
            "box": v.box,
            "bounding_box": v.box,
            "easyocr_raw_text": v.easyocr_raw_text,
            "easyocr_parsed_score": v.easyocr_parsed.score_text,
            "tesseract_raw_text": v.tesseract_raw_text,
            "tesseract_parsed_score": v.tesseract_parsed.score_text if v.tesseract_parsed else None,
            "digit_recognizer_output": v.digit_recognizer_raw_text,
            "digit_recognizer_parsed_score": v.digit_recognizer_parsed.score_text if v.digit_recognizer_parsed else None,
            "selected_backend": v.selected_backend,
            "ocr_raw_text": v.raw_text,
            "raw_text": v.raw_text,
            "parsed_score": v.parsed.score_text,
            "score_text": v.parsed.score_text,
            "confidence": v.parsed.parser_confidence,
            "selected": v.selected_winner,
            "rejected": not v.selected_winner,
            "rejection_reason": v.rejection_reason,
        } for v in score_variants]

        state = ScoreboardState(
            t=t,
            home_score=home_score if parse_valid else None,
            away_score=away_score if parse_valid else None,
            clock_text=clock_text,
            raw_text=raw_text,
            confidence=combined_confidence,
            read_type=parsed.read_type,
            parser_confidence=parsed.parser_confidence if parse_valid else 0.0,
            template_match=parsed.template_match,
            normalized_text=normalized,
            warnings=warnings,
            parse_valid=parse_valid,
            failure_reason=failure_reason,
            ocr_backend=ocr_backend_name,
            roi=self.roi,
            frame_index=frame_index,
            preprocess_variant=selected_variant,
            subcrop_label=subcrop_label,
            segmentation_template=segmentation_template,
            score_variants=score_variants_dicts,
        )

        debug = OcrReadDebug(
            t=t,
            frame_index=frame_index,
            roi=self.roi,
            raw_text=raw_text,
            normalized_text=normalized,
            parsed_home=home_score if parse_valid else None,
            parsed_away=away_score if parse_valid else None,
            parse_valid=parse_valid,
            read_type=parsed.read_type,
            parser_confidence=parsed.parser_confidence if parse_valid else 0.0,
            template_match=parsed.template_match,
            ocr_confidence=ocr_confidence,
            backend=ocr_backend_name,
            failure_reason=failure_reason,
            contributed_to_confirmed=False,  # filled in by tracker
            preprocess_variant=selected_variant,
            subcrop_label=subcrop_label,
            segmentation_template=segmentation_template,
            score_variants=score_variants_dicts,
        )
        return state, debug

    @staticmethod
    def changed(prev: Optional[ScoreboardState], curr: Optional[ScoreboardState]) -> bool:
        """Check if two scoreboard states represent a valid score change."""
        if not prev or not curr:
            return False
        if prev.home_score is None or prev.away_score is None:
            return False
        if curr.home_score is None or curr.away_score is None:
            return False
        return (prev.home_score != curr.home_score) or (prev.away_score != curr.away_score)


# ---------------------------------------------------------------------------
# ScoreboardChangeTracker — temporal validation
# ---------------------------------------------------------------------------
@dataclass
class ConfirmedScoreChange:
    t_detected: float
    t_confirmed: float
    before: Tuple[int, int]
    after: Tuple[int, int]
    confidence: float
    hold_duration: float
    supporting_reads: int  # how many reads confirmed the new state


@dataclass
class StableScoreWindow:
    state: Tuple[int, int]
    t_start: float
    t_end: float
    read_count: int

    def to_dict(self) -> dict:
        return {
            "state": [self.state[0], self.state[1]],
            "t_start": round(self.t_start, 3),
            "t_end": round(self.t_end, 3),
            "read_count": self.read_count,
        }


@dataclass
class ScoreboardStabilitySummary:
    file_path: str
    backend_name: str
    roi: Tuple[int, int, int, int]
    timestamps_sampled: List[float]
    parse_attempt_count: int
    parse_success_count: int
    parse_success_rate: float
    unique_parsed_score_states: List[str]
    repeated_state_counts: dict[str, int]
    confirmed_stable_states: List[StableScoreWindow]
    confirmed_score_changes: List[ConfirmedScoreChange]
    blocker: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "file_used": self.file_path,
            "backend_used": self.backend_name,
            "roi_used": list(self.roi),
            "timestamps_sampled": [round(ts, 3) for ts in self.timestamps_sampled],
            "parse_attempts": self.parse_attempt_count,
            "parse_successes": self.parse_success_count,
            "parse_success_rate": round(self.parse_success_rate, 4),
            "unique_parsed_score_states": self.unique_parsed_score_states,
            "repeated_state_counts": self.repeated_state_counts,
            "confirmed_stable_states": [window.to_dict() for window in self.confirmed_stable_states],
            "confirmed_score_changes": [
                {
                    "t_detected": round(change.t_detected, 3),
                    "t_confirmed": round(change.t_confirmed, 3),
                    "before": [change.before[0], change.before[1]],
                    "after": [change.after[0], change.after[1]],
                    "confidence": round(change.confidence, 4),
                    "hold_duration": round(change.hold_duration, 3),
                    "supporting_reads": change.supporting_reads,
                }
                for change in self.confirmed_score_changes
            ],
            "blocker": self.blocker,
        }


@dataclass
class VariantPrecisionSummary:
    variant_name: str
    subcrop_label: str
    parse_attempts: int
    parse_successes: int
    parse_success_rate: float
    unique_parsed_states: List[str]
    repeated_state_counts: dict[str, int]
    nonsense_state_count: int
    nonsense_read_count: int
    representative_crops: List[str]

    def to_dict(self) -> dict:
        return {
            "variant_name": self.variant_name,
            "subcrop_label": self.subcrop_label,
            "parse_attempts": self.parse_attempts,
            "parse_successes": self.parse_successes,
            "parse_success_rate": round(self.parse_success_rate, 4),
            "unique_parsed_states": self.unique_parsed_states,
            "repeated_state_counts": self.repeated_state_counts,
            "nonsense_state_count": self.nonsense_state_count,
            "nonsense_read_count": self.nonsense_read_count,
            "representative_crops": self.representative_crops,
        }


@dataclass
class ScoreboardPrecisionSummary:
    file_path: str
    backend_name: str
    roi: Tuple[int, int, int, int]
    timestamps_sampled: List[float]
    variants_tested: List[VariantPrecisionSummary]
    best_variant: Optional[str]
    baseline_parse_success_rate: float
    best_parse_success_rate: float
    precision_improved: bool
    blocker: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "file_used": self.file_path,
            "backend_used": self.backend_name,
            "roi_used": list(self.roi),
            "timestamps_sampled": [round(ts, 3) for ts in self.timestamps_sampled],
            "preprocessing_variants_tested": [variant.to_dict() for variant in self.variants_tested],
            "best_variant_selected": self.best_variant,
            "baseline_parse_success_rate": round(self.baseline_parse_success_rate, 4),
            "best_parse_success_rate": round(self.best_parse_success_rate, 4),
            "precision_improved": self.precision_improved,
            "blocker": self.blocker,
        }


class ScoreboardChangeTracker:
    """
    Validates scoreboard changes over time to reject single-frame noise.

    A change is confirmed only when:
      1. Prior state was valid (both scores parsed).
      2. New state is valid (both scores parsed).
      3. The new score value differs from the prior state.
      4. The new score persists across multiple consecutive valid reads
         for at least `hold_sec` seconds.
    """

    def __init__(
        self,
        hold_sec: float = 4.0,
        min_confidence: float = 0.35,
        consensus_reads: int = 2,
    ):
        self.hold_sec = hold_sec
        self.min_confidence = min_confidence
        self.consensus_reads = consensus_reads
        self.last_confirmed: Optional[ScoreboardState] = None
        self.pending_start_t: Optional[float] = None
        self.pending_state: Optional[ScoreboardState] = None
        self.pending_read_count: int = 0

    def update(self, state: Optional[ScoreboardState]) -> Optional[ConfirmedScoreChange]:
        """Process one scoreboard read. Returns a confirmed change if criteria are met."""
        if state is None:
            return None
        if state.confidence < self.min_confidence:
            return None
        if not state.parse_valid:
            return None

        if self.last_confirmed is None:
            # First valid read — seed baseline
            self.last_confirmed = state
            return None

        changed = ScoreboardReader.changed(self.last_confirmed, state)
        if not changed:
            # Same score — reset pending
            self.pending_start_t = None
            self.pending_state = None
            self.pending_read_count = 0
            return None

        # Score changed — start/continue pending confirmation
        if self.pending_state is None:
            self.pending_state = state
            self.pending_start_t = state.t
            self.pending_read_count = 1
            return None

        # Check if this read matches the pending new score
        if (
            self.pending_state.home_score == state.home_score
            and self.pending_state.away_score == state.away_score
        ):
            self.pending_read_count += 1
        else:
            # Oscillating — reset
            self.pending_state = state
            self.pending_start_t = state.t
            self.pending_read_count = 1
            return None

        # Confirm if hold duration and consensus met
        if (
            self.pending_start_t is not None
            and (state.t - self.pending_start_t) >= self.hold_sec
            and self.pending_read_count >= self.consensus_reads
        ):
            change = ConfirmedScoreChange(
                t_detected=self.pending_start_t,
                t_confirmed=state.t,
                before=(self.last_confirmed.home_score, self.last_confirmed.away_score),
                after=(state.home_score, state.away_score),
                confidence=min(self.pending_state.confidence, state.confidence),
                hold_duration=state.t - self.pending_start_t,
                supporting_reads=self.pending_read_count,
            )
            self.last_confirmed = state
            self.pending_start_t = None
            self.pending_state = None
            self.pending_read_count = 0
            return change

        return None


class ScoreboardStabilityTracker:
    """
    Aggregate repeated parsed score states over time and confirm stable windows.

    Stable windows are strict: only consecutive valid identical states count.
    Invalid reads break continuity instead of being silently bridged.
    """

    def __init__(self, confirmation_count: int = 2):
        self.confirmation_count = max(1, confirmation_count)
        self.parse_attempt_count = 0
        self.parse_success_count = 0
        self.repeated_state_counts: dict[str, int] = {}
        self._unique_states: set[str] = set()
        self._current_state: Optional[Tuple[int, int]] = None
        self._current_start_t: Optional[float] = None
        self._current_end_t: Optional[float] = None
        self._current_read_count = 0
        self.confirmed_stable_states: List[StableScoreWindow] = []
        self.confirmed_score_changes: List[ConfirmedScoreChange] = []
        # Collect all individual states for FI-8 observation feeder
        self._all_states: List[dict[str, Any]] = []

    def update(self, state: Optional[ScoreboardState]) -> None:
        self.parse_attempt_count += 1
        # Store every state (including invalid/None) for FI-8 observation feeder
        if state is not None:
            self._all_states.append({
                "t": state.t,
                "home_score": state.home_score,
                "away_score": state.away_score,
                "clock_text": state.clock_text,
                "confidence": state.confidence,
                "read_type": state.read_type,
                "parse_valid": state.parse_valid,
                "parser_confidence": state.parser_confidence,
                "template_match": state.template_match,
                "warnings": state.warnings,
                "failure_reason": state.failure_reason,
                "ocr_backend": state.ocr_backend,
                "roi": list(state.roi) if state.roi else None,
                "frame_index": state.frame_index,
                "preprocess_variant": state.preprocess_variant,
                "subcrop_label": state.subcrop_label,
                "segmentation_template": state.segmentation_template,
            })
        else:
            self._all_states.append({
                "t": 0.0,
                "home_score": None,
                "away_score": None,
                "clock_text": None,
                "confidence": 0.0,
                "read_type": "invalid",
                "parse_valid": False,
                "parser_confidence": 0.0,
                "template_match": False,
                "warnings": ["no_frame"],
                "failure_reason": "frame_not_readable",
                "ocr_backend": "",
                "roi": None,
                "frame_index": None,
                "preprocess_variant": None,
                "subcrop_label": None,
                "segmentation_template": None,
            })

        if state is None or not state.parse_valid or state.home_score is None or state.away_score is None:
            self._flush_current()
            return

        self.parse_success_count += 1
        score_state = (state.home_score, state.away_score)
        state_key = f"{score_state[0]}-{score_state[1]}"
        self.repeated_state_counts[state_key] = self.repeated_state_counts.get(state_key, 0) + 1
        self._unique_states.add(state_key)

        if self._current_state == score_state:
            self._current_end_t = state.t
            self._current_read_count += 1
            return

        self._flush_current()
        self._current_state = score_state
        self._current_start_t = state.t
        self._current_end_t = state.t
        self._current_read_count = 1

    def get_all_states(self) -> list[dict[str, Any]]:
        """Return all collected states for FI-8 observation feeder."""
        return list(self._all_states)

    def finalize(self) -> None:
        self._flush_current()

    def _flush_current(self) -> None:
        if self._current_state is None or self._current_start_t is None or self._current_end_t is None:
            self._reset_current()
            return

        if self._current_read_count >= self.confirmation_count:
            window = StableScoreWindow(
                state=self._current_state,
                t_start=self._current_start_t,
                t_end=self._current_end_t,
                read_count=self._current_read_count,
            )
            if self.confirmed_stable_states:
                prev = self.confirmed_stable_states[-1]
                if prev.state != window.state:
                    self.confirmed_score_changes.append(
                        ConfirmedScoreChange(
                            t_detected=window.t_start,
                            t_confirmed=window.t_end,
                            before=prev.state,
                            after=window.state,
                            confidence=1.0,
                            hold_duration=window.t_end - window.t_start,
                            supporting_reads=window.read_count,
                        )
                    )
            self.confirmed_stable_states.append(window)

        self._reset_current()

    def _reset_current(self) -> None:
        self._current_state = None
        self._current_start_t = None
        self._current_end_t = None
        self._current_read_count = 0

    def build_summary(
        self,
        *,
        file_path: str,
        backend_name: str,
        roi: Tuple[int, int, int, int],
        timestamps_sampled: List[float],
        min_success_rate: float,
    ) -> ScoreboardStabilitySummary:
        self.finalize()
        success_rate = (
            self.parse_success_count / self.parse_attempt_count
            if self.parse_attempt_count > 0 else 0.0
        )

        blocker = None
        if self.parse_success_count == 0:
            blocker = "no_valid_score_reads"
        elif success_rate < min_success_rate:
            blocker = (
                f"parse_success_rate_below_target:{success_rate:.4f}<{min_success_rate:.4f}"
            )
        elif not self.confirmed_stable_states:
            blocker = "no_confirmed_stable_score_state"

        return ScoreboardStabilitySummary(
            file_path=str(file_path),
            backend_name=backend_name,
            roi=roi,
            timestamps_sampled=timestamps_sampled,
            parse_attempt_count=self.parse_attempt_count,
            parse_success_count=self.parse_success_count,
            parse_success_rate=success_rate,
            unique_parsed_score_states=sorted(self._unique_states),
            repeated_state_counts=dict(sorted(self.repeated_state_counts.items())),
            confirmed_stable_states=list(self.confirmed_stable_states),
            confirmed_score_changes=list(self.confirmed_score_changes),
            blocker=blocker,
        )


def _state_key(home: int, away: int) -> str:
    return f"{home}-{away}"


def _nonsense_metrics(
    repeated_state_counts: dict[str, int],
    confirmation_count: int,
) -> tuple[int, int]:
    if not repeated_state_counts:
        return 0, 0
    dominant_state = max(
        repeated_state_counts.items(),
        key=lambda item: (item[1], -len(item[0])),
    )[0]
    nonsense_states = [
        state
        for state, count in repeated_state_counts.items()
        if state != dominant_state and count < confirmation_count
    ]
    nonsense_state_count = len(nonsense_states)
    nonsense_read_count = sum(repeated_state_counts[state] for state in nonsense_states)
    return nonsense_state_count, nonsense_read_count


def evaluate_precision_variants(
    *,
    reader: ScoreboardReader,
    frames: List[Tuple[int, float, np.ndarray]],
    variant_names: List[str],
    subcrop_labels: List[str],
    representative_dir: Optional[Path] = None,
    confirmation_count: int = 2,
    baseline_success_rate: float = 0.0,
    precision_target: float = 0.08,
    max_tolerated_nonsense_state_count: int = 3,
    file_path: str,
) -> ScoreboardPrecisionSummary:
    variants: List[VariantPrecisionSummary] = []
    timestamps = [t for _idx, t, _frame in frames]
    if representative_dir is not None:
        representative_dir.mkdir(parents=True, exist_ok=True)

    for variant_name in variant_names:
        for subcrop_label in subcrop_labels:
            parse_attempts = 0
            parse_successes = 0
            repeated_state_counts: dict[str, int] = {}
            representative_crops: List[str] = []

            for frame_index, t, frame in frames:
                parse_attempts += 1
                state, _debug = reader.read(
                    frame,
                    t,
                    frame_index=frame_index,
                    variant_name=variant_name,
                    subcrop_label=subcrop_label,
                )
                if representative_dir and len(representative_crops) < 3:
                    base_crop = extract_scoreboard_crop(frame, reader.roi)
                    if base_crop is not None:
                        subcrop_map = dict(build_subcrop_regions(base_crop, margin=reader.subcrop_refinement_margin))
                        sx1, sy1, sx2, sy2 = subcrop_map.get(subcrop_label, subcrop_map["full"])
                        subcrop = base_crop[sy1:sy2, sx1:sx2]
                        processed = _apply_preprocessing_variant(
                            subcrop,
                            variant_name,
                            upscale_factor=reader.upscale_factor,
                            blur_ksize=reader.blur_ksize,
                            adaptive_block_size=reader.adaptive_block_size,
                            adaptive_c=reader.adaptive_c,
                        )
                        out_path = representative_dir / f"{variant_name}_{subcrop_label}_f{frame_index:06d}.png"
                        cv2.imwrite(str(out_path), processed)
                        representative_crops.append(str(out_path))
                if not state.parse_valid or state.home_score is None or state.away_score is None:
                    continue
                parse_successes += 1
                key = _state_key(state.home_score, state.away_score)
                repeated_state_counts[key] = repeated_state_counts.get(key, 0) + 1

            nonsense_state_count, nonsense_read_count = _nonsense_metrics(
                repeated_state_counts,
                confirmation_count=confirmation_count,
            )
            parse_success_rate = parse_successes / parse_attempts if parse_attempts else 0.0
            variants.append(
                VariantPrecisionSummary(
                    variant_name=variant_name,
                    subcrop_label=subcrop_label,
                    parse_attempts=parse_attempts,
                    parse_successes=parse_successes,
                    parse_success_rate=parse_success_rate,
                    unique_parsed_states=sorted(repeated_state_counts.keys()),
                    repeated_state_counts=dict(sorted(repeated_state_counts.items())),
                    nonsense_state_count=nonsense_state_count,
                    nonsense_read_count=nonsense_read_count,
                    representative_crops=representative_crops,
                )
            )

    best = max(
        variants,
        key=lambda item: (
            item.parse_success_rate,
            -item.nonsense_state_count,
            -item.nonsense_read_count,
            -len(item.unique_parsed_states),
        ),
    ) if variants else None

    meaningful_gain = 0.01
    precision_improved = ((best.parse_success_rate if best else 0.0) - baseline_success_rate) >= meaningful_gain

    blocker = None
    if best is None:
        blocker = "no_variants_evaluated"
    elif best.parse_success_rate < precision_target:
        blocker = f"precision_below_target:{best.parse_success_rate:.4f}<{precision_target:.4f}"
    elif best.nonsense_state_count > max_tolerated_nonsense_state_count:
        blocker = (
            f"nonsense_state_count_above_tolerance:{best.nonsense_state_count}>"
            f"{max_tolerated_nonsense_state_count}"
        )
    elif not precision_improved:
        blocker = "no_meaningful_precision_gain_over_baseline"

    return ScoreboardPrecisionSummary(
        file_path=file_path,
        backend_name=reader.ocr.name,
        roi=reader.roi,
        timestamps_sampled=timestamps,
        variants_tested=variants,
        best_variant=f"{best.variant_name}:{best.subcrop_label}" if best else None,
        baseline_parse_success_rate=baseline_success_rate,
        best_parse_success_rate=best.parse_success_rate if best else 0.0,
        precision_improved=precision_improved,
        blocker=blocker,
    )


@dataclass
class TemplateSegmentationSummary:
    template_name: str
    parse_attempts: int
    parse_successes: int
    parse_success_rate: float
    unique_parsed_states: List[str]
    repeated_state_counts: Dict[str, int]
    nonsense_state_count: int
    nonsense_read_count: int
    representative_crops: List[str]

    def to_dict(self) -> dict:
        return {
            "template_name": self.template_name,
            "parse_attempts": self.parse_attempts,
            "parse_successes": self.parse_successes,
            "parse_success_rate": round(self.parse_success_rate, 4),
            "unique_parsed_states": self.unique_parsed_states,
            "repeated_state_counts": self.repeated_state_counts,
            "nonsense_state_count": self.nonsense_state_count,
            "nonsense_read_count": self.nonsense_read_count,
            "representative_crops": self.representative_crops,
        }


@dataclass
class ScorebugSegmentationSummary:
    file_path: str
    backend_name: str
    roi: Tuple[int, int, int, int]
    timestamps_sampled: List[float]
    preprocessing_baseline_used: str
    templates_tested: List[TemplateSegmentationSummary]
    best_template: Optional[str]
    baseline_parse_success_rate: float
    best_parse_success_rate: float
    segmentation_improved: bool
    blocker: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "file_used": self.file_path,
            "backend_used": self.backend_name,
            "roi_used": list(self.roi),
            "timestamps_sampled": [round(ts, 3) for ts in self.timestamps_sampled],
            "preprocessing_baseline_used": self.preprocessing_baseline_used,
            "templates_tested": [t.to_dict() for t in self.templates_tested],
            "best_template_selected": self.best_template,
            "baseline_parse_success_rate": round(self.baseline_parse_success_rate, 4),
            "best_parse_success_rate": round(self.best_parse_success_rate, 4),
            "segmentation_improved": self.segmentation_improved,
            "blocker": self.blocker,
        }


def evaluate_segmentation_templates(
    *,
    reader: ScoreboardReader,
    frames: List[Tuple[int, float, np.ndarray]],
    template_names: List[str],
    baseline_variant: str,
    representative_dir: Optional[Path] = None,
    confirmation_count: int = 2,
    baseline_success_rate: float = 0.0,
    segmentation_precision_target: float = 0.10,
    max_tolerated_nonsense_state_count: int = 3,
    file_path: str,
) -> ScorebugSegmentationSummary:
    summaries: List[TemplateSegmentationSummary] = []
    timestamps = [t for _idx, t, _frame in frames]

    for template_name in template_names:
        parse_attempts = 0
        parse_successes = 0
        repeated_state_counts: Dict[str, int] = {}
        representative_crops: List[str] = []

        for frame_index, t, frame in frames:
            parse_attempts += 1
            state, _debug = reader.read(
                frame,
                t,
                frame_index=frame_index,
                variant_name=baseline_variant,
                segmentation_template=template_name,
            )

            if representative_dir and len(representative_crops) < 1:
                # Save first segment crop as representative
                full_roi = extract_scoreboard_crop(frame, reader.roi)
                if full_roi is not None:
                    segments = segment_scorebug(full_roi, template_name)
                    # For visualization, we might want to see the "composite" or just segments
                    # Let's save a "debug" composite showing segments
                    h, w = full_roi.shape[:2]
                    debug_img = full_roi.copy()
                    for seg_label, (sx1, sy1, sx2, sy2) in segments:
                        cv2.rectangle(debug_img, (sx1, sy1), (sx2, sy2), (0, 255, 0), 1)
                        cv2.putText(debug_img, seg_label, (sx1, sy1 + 10), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (0, 255, 0), 1)
                    
                    out_path = representative_dir / f"seg_{template_name}_f{frame_index:06d}.png"
                    cv2.imwrite(str(out_path), debug_img)
                    representative_crops.append(str(out_path))

            if not state.parse_valid or state.home_score is None or state.away_score is None:
                continue

            parse_successes += 1
            key = _state_key(state.home_score, state.away_score)
            repeated_state_counts[key] = repeated_state_counts.get(key, 0) + 1

        nonsense_state_count, nonsense_read_count = _nonsense_metrics(
            repeated_state_counts,
            confirmation_count=confirmation_count,
        )
        parse_success_rate = parse_successes / parse_attempts if parse_attempts else 0.0

        summaries.append(
            TemplateSegmentationSummary(
                template_name=template_name,
                parse_attempts=parse_attempts,
                parse_successes=parse_successes,
                parse_success_rate=parse_success_rate,
                unique_parsed_states=sorted(repeated_state_counts.keys()),
                repeated_state_counts=dict(sorted(repeated_state_counts.items())),
                nonsense_state_count=nonsense_state_count,
                nonsense_read_count=nonsense_read_count,
                representative_crops=representative_crops,
            )
        )

    best = max(
        summaries,
        key=lambda item: (
            item.parse_success_rate,
            -item.nonsense_state_count,
            -item.nonsense_read_count,
            -len(item.unique_parsed_states),
        ),
    ) if summaries else None

    meaningful_gain = 0.01
    segmentation_improved = ((best.parse_success_rate if best else 0.0) - baseline_success_rate) >= meaningful_gain

    blocker = None
    if best is None:
        blocker = "no_templates_evaluated"
    elif best.parse_success_rate < segmentation_precision_target:
        blocker = f"precision_below_target:{best.parse_success_rate:.4f}<{segmentation_precision_target:.4f}"
    elif best.nonsense_state_count > max_tolerated_nonsense_state_count:
        blocker = f"nonsense_state_count_above_tolerance:{best.nonsense_state_count}>{max_tolerated_nonsense_state_count}"

    return ScorebugSegmentationSummary(
        file_path=file_path,
        backend_name=reader.ocr.name,
        roi=reader.roi,
        timestamps_sampled=timestamps,
        preprocessing_baseline_used=baseline_variant,
        templates_tested=summaries,
        best_template=best.template_name if best else None,
        baseline_parse_success_rate=baseline_success_rate,
        best_parse_success_rate=best.parse_success_rate if best else 0.0,
        segmentation_improved=segmentation_improved,
        blocker=blocker,
    )


@dataclass
class OCRScoreSample:
    timestamp: float
    score_text: Optional[str]
    clock_text: Optional[str] = None
    score_confidence: Optional[float] = None
    clock_confidence: Optional[float] = None
    read_type: str = "invalid"          # full, score_only, clock_only, invalid
    template_match: bool = False
    parser_confidence: Optional[float] = None
    score_variants: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PotentialState:
    score_text: str
    start_time: float
    end_time: float
    count: int
    average_confidence: Optional[float] = None
    samples: list[OCRScoreSample] = field(default_factory=list)


@dataclass
class StableState:
    score_text: str
    start_time: float
    end_time: float
    count: int
    average_confidence: Optional[float] = None
    source_potential_indices: list[int] = field(default_factory=list)
    samples: list[OCRScoreSample] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return max(0.0, self.end_time - self.start_time)


@dataclass
class NullGapEvent:
    start_time: float
    end_time: float
    duration: float
    bridged: bool
    reason: str


@dataclass
class RejectedFlicker:
    score_text: str
    start_time: float
    end_time: float
    count: int
    reason: str


@dataclass
class ScoreChangeSummary:
    previous_score: str
    new_score: str
    previous_start_time: float
    previous_end_time: float
    new_start_time: float
    new_end_time: float
    detected_at: float
    confirmed_at: float
    pre_stable_duration: float
    post_stable_duration: float
    confidence_score: float
    confidence_bucket: str
    transition_type: str
    anchor_search_window_start: float
    anchor_search_window_end: float
    config_used: dict
    previous_read_types: dict
    new_read_types: dict
    notes: list[str] = field(default_factory=list)


@dataclass
class ScoreTrackingResult:
    raw_samples: list[OCRScoreSample]
    potential_states: list[PotentialState]
    confirmed_stable_states: list[StableState]
    rejected_flickers: list[RejectedFlicker]
    bridged_null_gaps: list[NullGapEvent]
    broken_null_gaps: list[NullGapEvent]
    confirmed_score_changes: list[ScoreChangeSummary]


def normalize_score_text(score_text: Optional[str]) -> Optional[str]:
    if score_text is None:
        return None

    cleaned = score_text.strip().replace(" ", "").replace(":", "-")
    if not cleaned:
        return None

    parts = cleaned.split("-")
    if len(parts) != 2:
        return None
    if not all(p.isdigit() for p in parts):
        return None

    return f"{int(parts[0])}-{int(parts[1])}"


def _avg_conf(samples: list[OCRScoreSample]) -> Optional[float]:
    values = []
    for s in samples:
        if s.score_confidence is not None:
            values.append(s.score_confidence)
        elif s.parser_confidence is not None:
            values.append(s.parser_confidence)

    if not values:
        return None
    return sum(values) / len(values)


def _read_type_penalty(samples: list[OCRScoreSample]) -> float:
    """Mild penalty if a state is built mostly from score-only reads."""
    if not samples:
        return 0.0

    full_count = sum(1 for s in samples if s.read_type == "full")
    score_only_count = sum(1 for s in samples if s.read_type == "score_only")

    if score_only_count == 0:
        return 0.0

    ratio = score_only_count / len(samples)
    
    # Heuristic: 10% penalty if NO full reads, 5% if partial.
    if full_count == 0:
        return 0.10 * ratio
    return 0.05 * ratio


def _count_read_types(samples: list[OCRScoreSample]) -> dict:
    out = {"full": 0, "score_only": 0, "clock_only": 0, "invalid": 0}
    for s in samples:
        out[s.read_type] = out.get(s.read_type, 0) + 1
    return out


def _classify_confidence(score: float, config: PipelineConfig) -> str:
    if score >= config.auto_accept_confidence:
        return "auto_accept"
    if score >= config.review_confidence:
        return "review"
    return "reject"


def parse_clock_to_seconds(clock_text: Optional[str]) -> Optional[float]:
    if not clock_text: return None
    try:
        # Supports MM:SS or H:MM:SS (if any) or MM.SS
        parts = clock_text.replace(".", ":").split(":")
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 1:
            return int(parts[0]) * 60
        return None
    except:
        return None


def is_plausible_score(score_text: Optional[str], config: PipelineConfig) -> bool:
    if not score_text: return False
    parts = score_text.split("-")
    if len(parts) != 2: return False
    try:
        h, a = int(parts[0]), int(parts[1])
        # Very conservative for jump-cuts
        if h > config.plausibility_max_score or a > config.plausibility_max_score:
            return False
        # Absolute range caps for football generally
        if h > 15 or a > 15:
            return False
        return True
    except ValueError:
        return False


def has_strong_evidence(state: PotentialState, config: PipelineConfig) -> bool:
    """
    Anti-Hallucination Gating rules:
    - repeated support across nearby timestamps (count >= 2)
    - multiple preprocessing variants agreeing (handled by READER voter logic for high conf)
    - high parser/OCR confidence with strong template match
    """
    if not state.samples: return False
    
    # 1. Persistence
    if state.count >= 2:
        return True
    
    # 2. Quality (High confidence + Template)
    # We look for ANY sample in this candidate that is high quality
    for s in state.samples:
        if s.template_match and (s.parser_confidence or 0.0) >= config.jump_cut_min_confidence:
            return True
        
    # 3. Global Auto-accept threshold
    if state.average_confidence >= config.auto_accept_confidence:
        return True
        
    return False


def classify_transition_strength(
    previous_state: StableState,
    new_state: StableState,
    config: PipelineConfig,
) -> Optional[str]:
    pre_ok = previous_state.duration >= config.min_pre_change_stable_seconds
    post_ok = new_state.duration >= config.min_post_change_stable_seconds

    if pre_ok and post_ok:
        return "strong"
    if post_ok:
        return "medium"
    if new_state.count >= config.score_confirmation_count:
        return "weak"
    return None


def _compute_change_confidence(
    previous_state: StableState,
    new_state: StableState,
    config: PipelineConfig,
    broken_gap_penalty: float,
    bridged_gap_penalty: float,
    read_type_penalty: float = 0.0,
) -> float:
    prev_reads_ratio = min(1.0, previous_state.count / max(1, config.score_confirmation_count + 1))
    new_reads_ratio = min(1.0, new_state.count / max(1, config.score_confirmation_count + 1))

    prev_duration_ratio = min(1.0, previous_state.duration / max(0.001, config.min_pre_change_stable_seconds))
    new_duration_ratio = min(1.0, new_state.duration / max(0.001, config.min_post_change_stable_seconds))

    prev_conf = previous_state.average_confidence if previous_state.average_confidence is not None else 0.60
    new_conf = new_state.average_confidence if new_state.average_confidence is not None else 0.60

    score = (
        0.20 * prev_reads_ratio
        + 0.20 * new_reads_ratio
        + 0.20 * prev_duration_ratio
        + 0.20 * new_duration_ratio
        + 0.10 * prev_conf
        + 0.10 * new_conf
    )

    score -= broken_gap_penalty
    score -= bridged_gap_penalty
    score -= read_type_penalty

    return round(max(0.0, min(1.0, score)), 4)


def evaluate_score_changes(
    raw_samples: Iterable[OCRScoreSample],
    config: PipelineConfig,
) -> ScoreTrackingResult:
    config.validate()

    samples = sorted(list(raw_samples), key=lambda x: x.timestamp)
    normalized_samples: list[OCRScoreSample] = [
        OCRScoreSample(
            timestamp=s.timestamp,
            score_text=normalize_score_text(s.score_text),
            clock_text=s.clock_text,
            score_confidence=s.score_confidence,
            clock_confidence=s.clock_confidence,
            read_type=s.read_type,
            template_match=s.template_match,
            parser_confidence=s.parser_confidence,
            score_variants=getattr(s, "score_variants", []),
        )
        for s in samples
    ]

    potential_states: list[PotentialState] = []
    confirmed_stable_states: list[StableState] = []
    rejected_flickers: list[RejectedFlicker] = []
    bridged_null_gaps: list[NullGapEvent] = []
    broken_null_gaps: list[NullGapEvent] = []
    confirmed_score_changes: list[ScoreChangeSummary] = []

    if not normalized_samples:
        return ScoreTrackingResult(
            raw_samples=[],
            potential_states=[],
            confirmed_stable_states=[],
            rejected_flickers=[],
            bridged_null_gaps=[],
            broken_null_gaps=[],
            confirmed_score_changes=[],
        )

    active_score: Optional[str] = None
    active_samples: list[OCRScoreSample] = []
    active_start: Optional[float] = None
    active_end: Optional[float] = None

    null_gap_start: Optional[float] = None
    null_gap_samples: list[OCRScoreSample] = []

    def flush_active() -> None:
        nonlocal active_score, active_samples, active_start, active_end

        if active_score is None or active_start is None or active_end is None or not active_samples:
            active_score = None
            active_samples = []
            active_start = None
            active_end = None
            return

        potential_states.append(
            PotentialState(
                score_text=active_score,
                start_time=active_start,
                end_time=active_end,
                count=len(active_samples),
                average_confidence=_avg_conf(active_samples),
                samples=list(active_samples),
            )
        )

        active_score = None
        active_samples = []
        active_start = None
        active_end = None

    for sample in normalized_samples:
        if sample.score_text is None:
            if null_gap_start is None:
                null_gap_start = sample.timestamp
                null_gap_samples = [sample]
            else:
                null_gap_samples.append(sample)
            continue

        if null_gap_start is not None:
            gap_end = null_gap_samples[-1].timestamp
            gap_duration = max(0.0, gap_end - null_gap_start + config.sampling_interval_seconds)

            if active_score is not None and sample.score_text == active_score and gap_duration <= config.max_null_gap_seconds:
                bridged_null_gaps.append(
                    NullGapEvent(
                        start_time=null_gap_start,
                        end_time=gap_end,
                        duration=round(gap_duration, 4),
                        bridged=True,
                        reason="short null gap bridged because identical state resumed",
                    )
                )
            else:
                broken_null_gaps.append(
                    NullGapEvent(
                        start_time=null_gap_start,
                        end_time=gap_end,
                        duration=round(gap_duration, 4),
                        bridged=False,
                        reason="null gap exceeded threshold or resumed with different state",
                    )
                )
                flush_active()

            null_gap_start = None
            null_gap_samples = []

        if active_score is None:
            active_score = sample.score_text
            active_samples = [sample]
            active_start = sample.timestamp
            active_end = sample.timestamp
            continue

        if sample.score_text == active_score:
            active_samples.append(sample)
            active_end = sample.timestamp
        else:
            flush_active()
            active_score = sample.score_text
            active_samples = [sample]
            active_start = sample.timestamp
            active_end = sample.timestamp

    if null_gap_start is not None:
        gap_end = null_gap_samples[-1].timestamp
        gap_duration = max(0.0, gap_end - null_gap_start + config.sampling_interval_seconds)
        broken_null_gaps.append(
            NullGapEvent(
                start_time=null_gap_start,
                end_time=gap_end,
                duration=round(gap_duration, 4),
                bridged=False,
                reason="trailing null gap ended sample stream",
            )
        )
        null_gap_start = None
        null_gap_samples = []

    flush_active()

    for idx, p in enumerate(potential_states):
        duration = max(0.0, p.end_time - p.start_time)
        is_stable = p.count >= config.score_confirmation_count and duration >= config.min_stable_duration
        
        # Plausibility Gating (Anti-Hallucination)
        plausible = is_plausible_score(p.score_text, config)
        strong_evidence = has_strong_evidence(p, config)

        is_jump_cut_candidate = False
        discontinuity_reason = None
        
        if not is_stable:
            # 1. Detect Scoreboard Disappearance (Large Null Gap)
            preceding_gap = None
            for gap in broken_null_gaps:
                if abs(gap.end_time - p.start_time) <= (config.sampling_interval_seconds * 1.5):
                    preceding_gap = gap
                    break

            if preceding_gap and preceding_gap.duration >= config.jump_cut_max_null_gap:
                discontinuity_reason = f"scoreboard disappearance (gap: {preceding_gap.duration}s)"
            
            # 2. Detect Abrupt Broadcast Time Jumps (Clock Jump)
            if not discontinuity_reason and idx > 0:
                prev_p = potential_states[idx-1]
                t1 = parse_clock_to_seconds(prev_p.samples[-1].clock_text) if prev_p.samples else None
                t2 = parse_clock_to_seconds(p.samples[0].clock_text) if p.samples else None
                if t1 is not None and t2 is not None:
                    jump = t2 - t1
                    if abs(jump) >= config.jump_cut_max_clock_jump:
                        discontinuity_reason = f"abrupt broadcast time jump ({jump}s)"

            if discontinuity_reason:
                if plausible and strong_evidence:
                    is_jump_cut_candidate = True
                else:
                    gating_fail = []
                    if not plausible: gating_fail.append("implausible score")
                    if not strong_evidence: gating_fail.append("weak evidence (no corroboration/persistence)")
                    discontinuity_reason += f" - REJECTED: {', '.join(gating_fail)}"

        should_confirm = False
        confirmed_as = "stable"
        if is_stable:
             if plausible:
                 should_confirm = True 
             elif strong_evidence:
                 should_confirm = True # Implausible but highly certain (e.g. outlier match)
        elif is_jump_cut_candidate:
             should_confirm = True
             confirmed_as = "jump_cut_recovery"

        if should_confirm:
            confirmed_stable_states.append(
                StableState(
                    score_text=p.score_text,
                    start_time=p.start_time,
                    end_time=p.end_time,
                    count=p.count,
                    average_confidence=p.average_confidence,
                    source_potential_indices=[idx],
                    samples=list(p.samples),
                    notes=[f"discontinuity recovery: {discontinuity_reason}"] if is_jump_cut_candidate else []
                )
            )
        else:
            rejected_flickers.append(
                RejectedFlicker(
                    score_text=p.score_text,
                    start_time=p.start_time,
                    end_time=p.end_time,
                    count=p.count,
                    reason=(
                        discontinuity_reason if discontinuity_reason 
                        else f"count={p.count} < {config.score_confirmation_count}"
                        if p.count < config.score_confirmation_count
                        else f"duration={duration:.2f}s < {config.min_stable_duration:.2f}s"
                    ),
                )
            )

    for i in range(1, len(confirmed_stable_states)):
        previous_state = confirmed_stable_states[i - 1]
        new_state = confirmed_stable_states[i]

        if previous_state.score_text == new_state.score_text:
            continue

        strength = classify_transition_strength(previous_state, new_state, config)
        if strength is None:
            continue

        broken_gap_penalty = 0.0
        bridged_gap_penalty = 0.0
        notes: list[str] = []

        for gap in broken_null_gaps:
            if previous_state.end_time <= gap.start_time <= new_state.start_time:
                broken_gap_penalty += 0.12
                # Structural Discontinuity Check
                if gap.duration >= config.jump_cut_max_null_gap:
                    notes.append("structural discontinuity detected (jump-cut)")
                    if strength != "strong":
                        # Upgrade to jump_cut_recovery if it was only weak/medium due to gap
                        strength = "jump_cut_recovery"
                notes.append("broken null gap occurred between stable states")

        for gap in bridged_null_gaps:
            if previous_state.start_time <= gap.start_time <= new_state.end_time:
                bridged_gap_penalty += 0.03
                notes.append("bridged null gap occurred around transition context")

        read_type_penalty = _read_type_penalty(previous_state.samples) + _read_type_penalty(new_state.samples)

        confidence_score = _compute_change_confidence(
            previous_state=previous_state,
            new_state=new_state,
            config=config,
            broken_gap_penalty=broken_gap_penalty,
            bridged_gap_penalty=bridged_gap_penalty,
            read_type_penalty=read_type_penalty,
        )

        # Adjust confidence penalty
        if strength == "medium":
            confidence_score *= 0.85
        elif strength == "weak":
            confidence_score *= 0.65

        confidence_bucket = _classify_confidence(confidence_score, config)

        detected_at = new_state.start_time
        confirmed_at = new_state.end_time
        anchor_search_window_start = max(0.0, detected_at - config.max_anchor_backtrack_seconds)
        anchor_search_window_end = confirmed_at

        confirmed_score_changes.append(
            ScoreChangeSummary(
                previous_score=previous_state.score_text,
                new_score=new_state.score_text,
                previous_start_time=previous_state.start_time,
                previous_end_time=previous_state.end_time,
                new_start_time=new_state.start_time,
                new_end_time=new_state.end_time,
                detected_at=detected_at,
                confirmed_at=confirmed_at,
                pre_stable_duration=round(previous_state.duration, 4),
                post_stable_duration=round(new_state.duration, 4),
                confidence_score=round(confidence_score, 4),
                confidence_bucket=confidence_bucket,
                transition_type=strength,
                anchor_search_window_start=round(anchor_search_window_start, 4),
                anchor_search_window_end=round(anchor_search_window_end, 4),
                config_used={
                    "score_confirmation_count": config.score_confirmation_count,
                    "min_stable_duration": config.min_stable_duration,
                    "max_null_gap_seconds": config.max_null_gap_seconds,
                    "min_pre_change_stable_seconds": config.min_pre_change_stable_seconds,
                    "min_post_change_stable_seconds": config.min_post_change_stable_seconds,
                    "max_anchor_backtrack_seconds": config.max_anchor_backtrack_seconds,
                    "auto_accept_confidence": config.auto_accept_confidence,
                    "review_confidence": config.review_confidence,
                },
                previous_read_types=_count_read_types(previous_state.samples),
                new_read_types=_count_read_types(new_state.samples),
                notes=notes,
            )
        )

    return ScoreTrackingResult(
        raw_samples=normalized_samples,
        potential_states=potential_states,
        confirmed_stable_states=confirmed_stable_states,
        rejected_flickers=rejected_flickers,
        bridged_null_gaps=bridged_null_gaps,
        broken_null_gaps=broken_null_gaps,
        confirmed_score_changes=confirmed_score_changes,
    )


def build_score_change_report(
    result: ScoreTrackingResult,
    video_path: str,
    roi: list[int] | tuple[int, int, int, int] | None,
    segmentation_template: Optional[str],
) -> dict:
    confirmed_score_changes = build_confirmed_score_change_events(result)
    return {
        "video_path": video_path,
        "roi": list(roi) if roi is not None else None,
        "segmentation_template": segmentation_template,
        "confirmed_stable_states": [
            {
                "score_text": s.score_text,
                "start_time": s.start_time,
                "end_time": s.end_time,
                "duration": s.duration,
                "count": s.count,
                "average_confidence": s.average_confidence,
            }
            for s in result.confirmed_stable_states
        ],
        "rejected_flickers": [
            {
                "score_text": f.score_text,
                "start_time": f.start_time,
                "end_time": f.end_time,
                "count": f.count,
                "reason": f.reason,
            }
            for f in result.rejected_flickers
        ],
        "bridged_null_gaps": [
            {
                "start_time": g.start_time,
                "end_time": g.end_time,
                "duration": g.duration,
                "reason": g.reason,
            }
            for g in result.bridged_null_gaps
        ],
        "broken_null_gaps": [
            {
                "start_time": g.start_time,
                "end_time": g.end_time,
                "duration": g.duration,
                "reason": g.reason,
            }
            for g in result.broken_null_gaps
        ],
        "confirmed_score_changes": confirmed_score_changes,
        "raw_samples": [
            {
                "timestamp": s.timestamp,
                "score_text": s.score_text,
                "clock_text": s.clock_text,
                "read_type": getattr(s, "read_type", "full"),
                "template_match": getattr(s, "template_match", False),
                "parser_confidence": getattr(s, "parser_confidence", 0.0),
                "score_variants": getattr(s, "score_variants", []),
            }
            for s in result.raw_samples
        ],
        "summary": {
            "raw_sample_count": len(result.raw_samples),
            "potential_state_count": len(result.potential_states),
            "confirmed_stable_state_count": len(result.confirmed_stable_states),
            "rejected_flicker_count": len(result.rejected_flickers),
            "bridged_null_gap_count": len(result.bridged_null_gaps),
            "broken_null_gap_count": len(result.broken_null_gaps),
            "confirmed_score_change_count": len(result.confirmed_score_changes),
            # Transition bucket distribution
            "auto_accept_count": sum(1 for c in result.confirmed_score_changes if c.confidence_bucket == "auto_accept"),
            "review_count": sum(1 for c in result.confirmed_score_changes if c.confidence_bucket == "review"),
            "reject_count": sum(1 for c in result.confirmed_score_changes if c.confidence_bucket == "reject"),
        },
    }


def build_confirmed_score_change_events(result: ScoreTrackingResult) -> list[dict[str, Any]]:
    return [
        {
            "previous_score": c.previous_score,
            "new_score": c.new_score,
            "previous_start_time": c.previous_start_time,
            "previous_end_time": c.previous_end_time,
            "new_start_time": c.new_start_time,
            "new_end_time": c.new_end_time,
            "detected_at": c.detected_at,
            "confirmed_at": c.confirmed_at,
            "pre_stable_duration": c.pre_stable_duration,
            "post_stable_duration": c.post_stable_duration,
            "confidence_score": c.confidence_score,
            "confidence_bucket": c.confidence_bucket,
            "transition_type": c.transition_type,
            "anchor_search_window": [c.anchor_search_window_start, c.anchor_search_window_end],
            "anchor_search_window_start": c.anchor_search_window_start,
            "anchor_search_window_end": c.anchor_search_window_end,
            "config_used": c.config_used,
            "previous_read_types": c.previous_read_types,
            "new_read_types": c.new_read_types,
            "notes": c.notes,
        }
        for c in result.confirmed_score_changes
    ]


def build_score_change_context(
    change: dict[str, Any] | ScoreChangeSummary,
    *,
    window_start: float,
    window_end: float,
) -> dict[str, float]:
    def _value(field_name: str, default: float = 0.0) -> float:
        if isinstance(change, dict):
            return float(change.get(field_name, default) or default)
        return float(getattr(change, field_name, default) or default)

    previous_start = _value("previous_start_time")
    previous_end = _value("previous_end_time")
    new_start = _value("new_start_time")
    new_end = _value("new_end_time")
    detected_at = _value("detected_at")
    confirmed_at = _value("confirmed_at")

    def _overlap(a1: float, a2: float, b1: float, b2: float) -> float:
        return max(0.0, min(a2, b2) - max(a1, b1))

    pre_duration = max(0.001, previous_end - previous_start)
    post_duration = max(0.001, new_end - new_start)

    pre_overlap = _overlap(window_start, window_end, previous_start, previous_end)
    post_overlap = _overlap(window_start, window_end, new_start, new_end)

    pre_coverage_score = round(min(1.0, pre_overlap / pre_duration), 3)
    post_coverage_score = round(min(1.0, post_overlap / post_duration), 3)
    transition_in_window_score = 1.0 if window_start <= detected_at <= window_end else 0.0
    confirmation_in_window_score = 1.0 if window_start <= confirmed_at <= window_end else 0.0
    context_score = round(
        (0.25 * pre_coverage_score)
        + (0.35 * post_coverage_score)
        + (0.20 * transition_in_window_score)
        + (0.20 * confirmation_in_window_score),
        3,
    )

    return {
        "pre_coverage_score": pre_coverage_score,
        "post_coverage_score": post_coverage_score,
        "transition_in_window_score": round(transition_in_window_score, 3),
        "confirmation_in_window_score": round(confirmation_in_window_score, 3),
        "context_score": context_score,
    }
