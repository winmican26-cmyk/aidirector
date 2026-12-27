from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

import cv2
import numpy as np


@dataclass
class DigitRecognizerResult:
    raw_text: str
    score_text: Optional[str]
    confidence: float
    warnings: list[str]


class ScoreTokenTemplateRecognizer:
    """
    Template-based recognizer specialized for tiny scoreboard score tokens.
    It compares an isolated score crop against synthetic templates like 0-0, 2-2, etc.
    """

    def __init__(self, max_digit: int = 9):
        self.max_digit = max_digit

    def read_score_token(self, image: np.ndarray) -> DigitRecognizerResult:
        prepared = self._prepare(image)
        if prepared is None:
            return DigitRecognizerResult(raw_text="", score_text=None, confidence=0.0, warnings=["digit_template_empty"])

        best_token = None
        best_score = -1.0
        second_best = -1.0

        for token, template in self._token_templates(self.max_digit).items():
            score = self._similarity(prepared, template)
            if score > best_score:
                second_best = best_score
                best_score = score
                best_token = token
            elif score > second_best:
                second_best = score

        if best_token is None:
            return DigitRecognizerResult(raw_text="", score_text=None, confidence=0.0, warnings=["digit_template_no_match"])

        margin = max(0.0, best_score - max(second_best, 0.0))
        confidence = min(1.0, max(0.0, 0.65 * best_score + 0.35 * margin))
        warnings: list[str] = []
        if best_score < 0.58:
            warnings.append("digit_template_low_similarity")
        if margin < 0.12:
            warnings.append("digit_template_weak_margin")

        score_text = best_token if best_score >= 0.72 and margin >= 0.12 and confidence >= 0.70 else None
        return DigitRecognizerResult(
            raw_text=best_token,
            score_text=score_text,
            confidence=confidence,
            warnings=warnings,
        )

    def _prepare(self, image: np.ndarray) -> Optional[np.ndarray]:
        gray = image
        if len(gray.shape) == 3:
            gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)

        enlarged = cv2.resize(gray, (96, 40), interpolation=cv2.INTER_CUBIC)
        blurred = cv2.GaussianBlur(enlarged, (3, 3), 0)
        _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

        # Suppress tiny specks while keeping compact glyph strokes.
        kernel = np.ones((2, 2), dtype=np.uint8)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

        coords = cv2.findNonZero(binary)
        if coords is None:
            return None
        x, y, w, h = cv2.boundingRect(coords)
        roi = binary[y:y + h, x:x + w]
        if roi.size == 0:
            return None

        canvas = np.zeros((40, 96), dtype=np.uint8)
        scale = min(88 / max(w, 1), 32 / max(h, 1))
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        resized = cv2.resize(roi, (new_w, new_h), interpolation=cv2.INTER_AREA)
        x0 = (canvas.shape[1] - new_w) // 2
        y0 = (canvas.shape[0] - new_h) // 2
        canvas[y0:y0 + new_h, x0:x0 + new_w] = resized
        return canvas

    def _similarity(self, sample: np.ndarray, template: np.ndarray) -> float:
        sample_f = sample.astype(np.float32) / 255.0
        template_f = template.astype(np.float32) / 255.0
        intersection = np.minimum(sample_f, template_f).sum()
        union = np.maximum(sample_f, template_f).sum()
        if union <= 1e-6:
            return 0.0
        iou = intersection / union
        corr = cv2.matchTemplate(sample_f, template_f, cv2.TM_CCOEFF_NORMED)[0, 0]
        corr = max(0.0, float(corr))
        return 0.6 * float(iou) + 0.4 * corr

    @staticmethod
    @lru_cache(maxsize=1)
    def _token_templates(max_digit: int) -> dict[str, np.ndarray]:
        return {
            f"{home}-{away}": ScoreTokenTemplateRecognizer._render_token(f"{home}-{away}")
            for home in range(max_digit + 1)
            for away in range(max_digit + 1)
        }

    @staticmethod
    def _render_token(token: str) -> np.ndarray:
        canvas = np.zeros((40, 96), dtype=np.uint8)
        font = cv2.FONT_HERSHEY_SIMPLEX
        best = None
        best_fill = -1

        for scale in (0.75, 0.85, 0.95, 1.05):
            for thickness in (1, 2, 3):
                probe = np.zeros_like(canvas)
                size, baseline = cv2.getTextSize(token, font, scale, thickness)
                x = max(0, (canvas.shape[1] - size[0]) // 2)
                y = max(size[1] + 2, (canvas.shape[0] + size[1]) // 2)
                cv2.putText(probe, token, (x, y), font, scale, 255, thickness, cv2.LINE_AA)
                fill = int(np.count_nonzero(probe))
                if fill > best_fill:
                    best = probe
                    best_fill = fill

        return best if best is not None else canvas
