from __future__ import annotations

import cv2
import numpy as np
import re
from dataclasses import dataclass
from collections import Counter
from typing import List, Optional, Tuple, Any

from .digit_recognizer import ScoreTokenTemplateRecognizer
from .ocr_backends import DigitOnlyTesseractOCREngine
from .scoreboard_parser import parse_scoreboard_read, ParsedScoreboardRead


@dataclass
class ScoreVariantResult:
    variant_name: str
    crop_id: str
    box: Tuple[int, int, int, int]
    raw_text: str
    parsed: ParsedScoreboardRead
    selected_backend: str
    easyocr_raw_text: str
    easyocr_parsed: ParsedScoreboardRead
    tesseract_raw_text: str = ""
    tesseract_parsed: Optional[ParsedScoreboardRead] = None
    digit_recognizer_raw_text: str = ""
    digit_recognizer_parsed: Optional[ParsedScoreboardRead] = None
    selected_winner: bool = False
    rejection_reason: Optional[str] = None


_CLOCKISH_TEXT = re.compile(r"\d{1,3}[:.]\d{2}")


class ScoreRegionVoter:
    """
    Runs multiple preprocessing variants AND multiple sub-crop refinements
    on a score ROI and selects the best candidate.
    """

    def __init__(self, ocr_engine):
        self.ocr = ocr_engine
        secondary = DigitOnlyTesseractOCREngine()
        self.secondary_ocr = secondary if secondary.is_available else None
        self.digit_recognizer = ScoreTokenTemplateRecognizer()

    @staticmethod
    def _candidate_rank(
        parsed: ParsedScoreboardRead,
        raw_text: str,
        *,
        strict_isolation: bool,
    ) -> tuple[Any, ...]:
        score_exists = parsed.score_text is not None
        score_text = parsed.score_text or ""
        compact = (raw_text or "").replace(" ", "")
        clock_bleed_penalty = 1 if strict_isolation and _CLOCKISH_TEXT.search(raw_text or "") else 0
        oversized_digit_penalty = 1 if strict_isolation and re.search(r"\d[- ]\d{2}\b", compact) else 0
        exact_two_digit_score = 1 if re.fullmatch(r"\d-\d", score_text) else 0
        return (
            score_exists,
            exact_two_digit_score,
            -clock_bleed_penalty,
            -oversized_digit_penalty,
            parsed.parser_confidence,
            len((raw_text or "").strip()) < 10,
        )

    @staticmethod
    def _clip_box(
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        w: int,
        h: int,
    ) -> Optional[Tuple[int, int, int, int]]:
        x1 = max(0, min(w - 1, x1))
        y1 = max(0, min(h - 1, y1))
        x2 = max(x1 + 1, min(w, x2))
        y2 = max(y1 + 1, min(h, y2))
        if x2 <= x1 or y2 <= y1:
            return None
        return (x1, y1, x2, y2)

    def _generate_variants(self, crop: np.ndarray) -> List[Tuple[str, np.ndarray]]:
        """Produces preprocessing variants for a specific crop."""
        variants = []
        
        gray = crop
        if len(gray.shape) == 3:
            gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
        
        variants.append(("raw_gray", gray))

        # 1. Otsu Threshold
        _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        variants.append(("otsu_threshold", otsu))

        # 2. Adaptive Threshold
        adaptive = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
        )
        variants.append(("adaptive_threshold", adaptive))

        # 3. 2x Upscale + Otsu
        upscale2 = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        _, up2_otsu = cv2.threshold(upscale2, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        variants.append(("upscale_2x_otsu", up2_otsu))

        # 4. 3x Upscale + Adaptive
        upscale3 = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        up3_adaptive = cv2.adaptiveThreshold(
            upscale3, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 2
        )
        variants.append(("upscale_3x_adaptive", up3_adaptive))

        return variants

    @staticmethod
    def _is_clean_score_candidate(result: ScoreVariantResult) -> bool:
        if not result.parsed.score_text:
            return False
        try:
            home_str, away_str = result.parsed.score_text.split("-")
            if int(home_str) > 9 or int(away_str) > 9:
                return False
        except Exception:
            return False
        raw_text = (result.raw_text or "").strip()
        if not raw_text:
            return False
        if _CLOCKISH_TEXT.search(raw_text):
            return False

        digit_count = sum(ch.isdigit() for ch in raw_text)
        alpha_count = sum(ch.isalpha() for ch in raw_text)
        if digit_count > 4:
            return False
        if alpha_count > 2:
            return False

        score_patterns = [
            re.fullmatch(r"\s*\d{1,2}\s*[-:]\s*\d{1,2}\s*", raw_text),
            re.fullmatch(r"\s*\d{1,2}\s+\d{1,2}\s*", raw_text),
        ]
        return any(pattern is not None for pattern in score_patterns)

    def _read_with_backend(
        self,
        backend,
        image: np.ndarray,
        timestamp: float,
        template_match: bool,
    ) -> tuple[str, ParsedScoreboardRead]:
        try:
            ocr_res = backend.read_text(image)
            raw_text = ocr_res.raw_text
        except Exception:
            raw_text = ""

        parsed = parse_scoreboard_read(
            timestamp=timestamp,
            raw_text=raw_text,
            template_match=template_match,
            allow_score_only=True,
        )
        return raw_text, parsed

    def _generate_crop_candidates(
        self,
        segment_crop: np.ndarray,
        *,
        template_name: Optional[str] = None,
        segment_label: Optional[str] = None,
        strict_isolation: bool = False,
    ) -> List[Tuple[str, np.ndarray, Tuple[int, int, int, int]]]:
        """
        Generates narrow digit-box refinements around the expected score area.
        """
        h, w = segment_crop.shape[:2]
        candidate_specs: List[Tuple[str, Tuple[int, int, int, int]]] = []

        def add_candidate(name: str, x1: float, y1: float, x2: float, y2: float) -> None:
            box = self._clip_box(int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)), w, h)
            if box is None:
                return
            candidate_specs.append((name, box))

        # Baseline candidates
        add_candidate("std", 0, 0, w, h)
        add_candidate("narrow", w * 0.10, 0, w * 0.90, h)
        add_candidate("very_narrow", w * 0.20, 0, w * 0.80, h)
        add_candidate("surgical_trim_right", 0, 0, w * 0.65, h)
        add_candidate("surgical_trim_left", w * 0.35, 0, w, h)
        add_candidate("top_center", w * 0.10, 0, w * 0.90, h * 0.80)

        # Template-aware candidates for the wide left/mid/right scoreboard family.
        if strict_isolation and template_name == "left_mid_right" and segment_label and "score" in segment_label:
            add_candidate("slot_guard_left", w * 0.06, h * 0.08, w * 0.56, h * 0.92)
            add_candidate("slot_guard_left_tight", w * 0.10, h * 0.10, w * 0.50, h * 0.88)
            add_candidate("slot_guard_left_top", w * 0.08, 0, w * 0.54, h * 0.76)
            add_candidate("slot_guard_center", w * 0.18, h * 0.08, w * 0.58, h * 0.92)
            add_candidate("digit_window_a", w * 0.12, h * 0.12, w * 0.44, h * 0.86)
            add_candidate("digit_window_b", w * 0.18, h * 0.12, w * 0.48, h * 0.86)
            add_candidate("digit_window_c", w * 0.10, 0, w * 0.42, h * 0.72)

        deduped: List[Tuple[str, np.ndarray, Tuple[int, int, int, int]]] = []
        seen_boxes: set[Tuple[int, int, int, int]] = set()
        for crop_id, box in candidate_specs:
            if box in seen_boxes:
                continue
            seen_boxes.add(box)
            x1, y1, x2, y2 = box
            crop = segment_crop[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            deduped.append((crop_id, crop, box))
        return deduped

    def vote(
        self,
        score_crop: np.ndarray,
        timestamp: float,
        template_match: bool,
        *,
        template_name: Optional[str] = None,
        segment_label: Optional[str] = None,
        strict_isolation: bool = False,
    ) -> Tuple[Optional[ScoreVariantResult], List[ScoreVariantResult]]:
        """
        Executes multi-crop + multi-variant OCR and ranks the results.
        """
        crop_candidates = self._generate_crop_candidates(
            score_crop,
            template_name=template_name,
            segment_label=segment_label,
            strict_isolation=strict_isolation,
        )
        results: List[ScoreVariantResult] = []

        for crop_id, crop_img, box in crop_candidates:
            variants = self._generate_variants(crop_img)
            for var_name, final_img in variants:
                easy_raw_text, easy_parsed = self._read_with_backend(
                    self.ocr,
                    final_img,
                    timestamp,
                    template_match,
                )
                selected_backend = self.ocr.name
                selected_raw_text = easy_raw_text
                selected_parsed = easy_parsed
                tesseract_raw_text = ""
                tesseract_parsed: Optional[ParsedScoreboardRead] = None
                digit_recognizer_raw_text = ""
                digit_recognizer_parsed: Optional[ParsedScoreboardRead] = None

                if strict_isolation and self.secondary_ocr is not None:
                    tesseract_raw_text, tesseract_parsed = self._read_with_backend(
                        self.secondary_ocr,
                        final_img,
                        timestamp,
                        template_match,
                    )
                    if self._candidate_rank(
                        tesseract_parsed,
                        tesseract_raw_text,
                        strict_isolation=strict_isolation,
                    ) > self._candidate_rank(
                        easy_parsed,
                        easy_raw_text,
                        strict_isolation=strict_isolation,
                    ):
                        selected_backend = self.secondary_ocr.name
                        selected_raw_text = tesseract_raw_text
                        selected_parsed = tesseract_parsed

                if strict_isolation:
                    digit_result = self.digit_recognizer.read_score_token(final_img)
                    digit_recognizer_raw_text = digit_result.raw_text
                    digit_recognizer_parsed = parse_scoreboard_read(
                        timestamp=timestamp,
                        raw_text=digit_result.score_text or "",
                        template_match=template_match,
                        allow_score_only=True,
                    )
                    if self._candidate_rank(
                        digit_recognizer_parsed,
                        digit_recognizer_raw_text,
                        strict_isolation=strict_isolation,
                    ) > self._candidate_rank(
                        selected_parsed,
                        selected_raw_text,
                        strict_isolation=strict_isolation,
                    ):
                        selected_backend = "digit_recognizer"
                        selected_raw_text = digit_recognizer_raw_text
                        selected_parsed = digit_recognizer_parsed

                results.append(ScoreVariantResult(
                    variant_name=var_name,
                    crop_id=crop_id,
                    box=box,
                    raw_text=selected_raw_text,
                    parsed=selected_parsed,
                    selected_backend=selected_backend,
                    easyocr_raw_text=easy_raw_text,
                    easyocr_parsed=easy_parsed,
                    tesseract_raw_text=tesseract_raw_text,
                    tesseract_parsed=tesseract_parsed,
                    digit_recognizer_raw_text=digit_recognizer_raw_text,
                    digit_recognizer_parsed=digit_recognizer_parsed,
                ))

        # Ranking logic:
        # 1. Prefer plausible score transitions (no 1-7 or 2-20)
        # 2. Prefer valid score parsing (score_text not None)
        # 3. Prefer variants that didn't include clock-bleed (if identifiable)
        # 4. Higher parser confidence
        
        def score_rank(r: ScoreVariantResult):
            return self._candidate_rank(
                r.parsed,
                r.raw_text,
                strict_isolation=strict_isolation,
            )

        sorted_results = sorted(results, key=score_rank, reverse=True)

        winner = None
        if strict_isolation:
            clean_scores = Counter(
                candidate.parsed.score_text
                for candidate in sorted_results
                if self._is_clean_score_candidate(candidate) and candidate.parsed.score_text
            )
            for candidate in sorted_results:
                if (
                    self._is_clean_score_candidate(candidate)
                    and candidate.parsed.score_text
                    and clean_scores[candidate.parsed.score_text] >= 2
                ):
                    winner = candidate
                    break
        else:
            for candidate in sorted_results:
                if candidate.parsed.score_text is not None:
                    winner = candidate
                    break
        if winner is None and sorted_results:
            winner = sorted_results[0]
        if winner is not None:
            winner.selected_winner = True
            if strict_isolation and winner.parsed.score_text:
                if not self._is_clean_score_candidate(winner):
                    winner.rejection_reason = "selected_for_telemetry_only_unclean_score_candidate"
                elif clean_scores.get(winner.parsed.score_text, 0) < 2:
                    winner.rejection_reason = "selected_for_telemetry_only_no_cross_crop_consensus"

        # Tag others with reasons
        clean_scores = Counter(
            candidate.parsed.score_text
            for candidate in results
            if strict_isolation and self._is_clean_score_candidate(candidate) and candidate.parsed.score_text
        )
        for r in results:
            if r is not winner:
                if r.parsed.score_text is None:
                    r.rejection_reason = "no valid score text parsed"
                elif strict_isolation and r.parsed.score_text and clean_scores[r.parsed.score_text] < 2:
                    r.rejection_reason = "clean_score_missing_cross_crop_consensus"
                elif strict_isolation and not self._is_clean_score_candidate(r):
                    r.rejection_reason = "parsed_score_not_isolated_from_adjacent_overlay_digits"
                elif strict_isolation and _CLOCKISH_TEXT.search(r.raw_text):
                    r.rejection_reason = "clock_digits_bled_into_score_crop"
                elif strict_isolation and re.search(r"\d[- ]\d{2}\b", (r.raw_text or "").replace(" ", "")):
                    r.rejection_reason = "adjacent_digits_expanded_score_token"
                else:
                    r.rejection_reason = "lower rank / lower confidence"

        return winner, results
