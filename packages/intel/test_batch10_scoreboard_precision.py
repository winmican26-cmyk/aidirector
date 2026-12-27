import json
import shutil
import unittest
from pathlib import Path

import numpy as np

from football_pipeline.io import write_scoreboard_precision_report
from football_pipeline.models import OcrReadDebug, ScoreboardState
from football_pipeline.scoreboard import evaluate_precision_variants


ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / "workspace_batch10_test"


class _FakeOCR:
    name = "fake"


class _FakeReader:
    def __init__(self):
        self.roi = (0, 0, 40, 20)
        self.upscale_factor = 2.0
        self.blur_ksize = 3
        self.adaptive_block_size = 11
        self.adaptive_c = 2
        self.subcrop_refinement_margin = 4
        self.preprocess_variants = ["gray", "upscale_otsu"]
        self.ocr = _FakeOCR()

    def read(self, frame, t, *, frame_index=None, variant_name=None, subcrop_label="full"):
        good = variant_name == "upscale_otsu" and subcrop_label == "tight"
        if good:
            home, away = (0, 0)
            parse_valid = True
        elif variant_name == "gray":
            home, away = ((8, 5) if frame_index != 1 else (1, 6))
            parse_valid = True
        else:
            home = away = None
            parse_valid = False

        state = ScoreboardState(
            t=t,
            home_score=home if parse_valid else None,
            away_score=away if parse_valid else None,
            clock_text="33:42" if parse_valid else None,
            raw_text="33:42 SPO 0 0 BOD" if parse_valid else "",
            confidence=0.9 if parse_valid else 0.0,
            normalized_text="33:42 SPO 0 0 BOD" if parse_valid else "",
            warnings=[],
            parse_valid=parse_valid,
            failure_reason=None if parse_valid else "scoreboard_parse_failed",
            ocr_backend="fake",
            roi=self.roi,
            frame_index=frame_index,
            preprocess_variant=variant_name,
            subcrop_label=subcrop_label,
        )
        debug = OcrReadDebug(
            t=t,
            frame_index=frame_index,
            roi=self.roi,
            raw_text=state.raw_text,
            normalized_text=state.normalized_text,
            parsed_home=state.home_score,
            parsed_away=state.away_score,
            parse_valid=parse_valid,
            ocr_confidence=0.9 if parse_valid else 0.0,
            backend="fake",
            failure_reason=state.failure_reason,
            contributed_to_confirmed=False,
            preprocess_variant=variant_name,
            subcrop_label=subcrop_label,
        )
        return state, debug


class Batch10ScoreboardPrecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)
        WORKSPACE.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)

    def _frames(self):
        frames = []
        for idx, ts in enumerate([100.0, 102.0, 104.0]):
            frame = np.full((40, 80, 3), 220 - idx * 20, dtype=np.uint8)
            frames.append((idx, ts, frame))
        return frames

    def test_preprocessing_variant_comparison(self):
        summary = evaluate_precision_variants(
            reader=_FakeReader(),
            frames=self._frames(),
            variant_names=["gray", "upscale_otsu"],
            subcrop_labels=["full", "tight"],
            representative_dir=WORKSPACE / "crops",
            confirmation_count=2,
            baseline_success_rate=0.05,
            precision_target=0.10,
            max_tolerated_nonsense_state_count=3,
            file_path="input/Sporting.mp4",
        )

        self.assertEqual(summary.best_variant, "upscale_otsu:tight")
        self.assertTrue(summary.precision_improved)

    def test_nonsense_state_counting(self):
        summary = evaluate_precision_variants(
            reader=_FakeReader(),
            frames=self._frames(),
            variant_names=["gray"],
            subcrop_labels=["full"],
            representative_dir=WORKSPACE / "gray_crops",
            confirmation_count=2,
            baseline_success_rate=0.05,
            precision_target=0.10,
            max_tolerated_nonsense_state_count=0,
            file_path="input/Sporting.mp4",
        )
        variant = summary.variants_tested[0]
        self.assertEqual(variant.nonsense_state_count, 1)
        self.assertEqual(summary.blocker, "nonsense_state_count_above_tolerance:1>0")

    def test_precision_report_writing(self):
        summary = evaluate_precision_variants(
            reader=_FakeReader(),
            frames=self._frames(),
            variant_names=["gray", "upscale_otsu"],
            subcrop_labels=["full", "tight"],
            representative_dir=WORKSPACE / "report_crops",
            confirmation_count=2,
            baseline_success_rate=0.05,
            precision_target=0.10,
            max_tolerated_nonsense_state_count=3,
            file_path="input/Sporting.mp4",
        )
        report_path = write_scoreboard_precision_report(WORKSPACE, summary.to_dict())
        self.assertTrue(report_path.exists())
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["file_used"], "input/Sporting.mp4")
        self.assertIn("preprocessing_variants_tested", report)

    def test_representative_crop_artifact_writing(self):
        crop_dir = WORKSPACE / "artifact_crops"
        summary = evaluate_precision_variants(
            reader=_FakeReader(),
            frames=self._frames(),
            variant_names=["upscale_otsu"],
            subcrop_labels=["tight"],
            representative_dir=crop_dir,
            confirmation_count=2,
            baseline_success_rate=0.05,
            precision_target=0.10,
            max_tolerated_nonsense_state_count=3,
            file_path="input/Sporting.mp4",
        )
        variant = summary.variants_tested[0]
        self.assertTrue(variant.representative_crops)
        for path in variant.representative_crops:
            self.assertTrue(Path(path).exists())


if __name__ == "__main__":
    unittest.main()
