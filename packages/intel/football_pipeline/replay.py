from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

from .models import ReplaySignal


class ReplayDetector:
    def __init__(self, template_paths: List[str], threshold: float = 0.74):
        self.threshold = threshold
        self.templates: List[Tuple[str, np.ndarray]] = []
        for path in template_paths:
            image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if image is not None:
                self.templates.append((Path(path).stem, image))

    def detect(self, frame, t: float) -> ReplaySignal:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        best_score = 0.0
        best_name = None

        for name, template in self.templates:
            if gray.shape[0] < template.shape[0] or gray.shape[1] < template.shape[1]:
                continue
            res = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            if max_val > best_score:
                best_score = float(max_val)
                best_name = name

        return ReplaySignal(t=t, score=best_score, matched_template=best_name)
