import json
import shutil
import unittest
from pathlib import Path

from football_pipeline.io import write_scoreboard_stability_report
from football_pipeline.scoreboard import (
    ScoreboardStabilityTracker,
)
from football_pipeline.models import ScoreboardState


ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / "workspace_batch9_test"


def _state(t: float, home: int | None, away: int | None, valid: bool = True) -> ScoreboardState:
    return ScoreboardState(
        t=t,
        home_score=home,
        away_score=away,
        clock_text=None,
        raw_text="",
        confidence=0.9 if valid else 0.0,
        normalized_text="",
        warnings=[],
        parse_valid=valid,
        failure_reason=None if valid else "parse_failed",
        ocr_backend="tesseract",
        roi=(0, 0, 420, 80),
        frame_index=None,
    )


class Batch9ScoreboardStabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)
        WORKSPACE.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)

    def test_repeated_state_aggregation(self):
        tracker = ScoreboardStabilityTracker(confirmation_count=2)
        tracker.update(_state(0.0, 0, 0))
        tracker.update(_state(2.0, 0, 0))
        tracker.update(_state(4.0, 0, 0))

        summary = tracker.build_summary(
            file_path="input/Sporting.mp4",
            backend_name="tesseract",
            roi=(0, 0, 420, 80),
            timestamps_sampled=[0.0, 2.0, 4.0],
            min_success_rate=0.1,
        )

        self.assertEqual(summary.repeated_state_counts["0-0"], 3)
        self.assertEqual(len(summary.confirmed_stable_states), 1)
        self.assertEqual(summary.confirmed_stable_states[0].state, (0, 0))

    def test_confirmed_state_handling(self):
        tracker = ScoreboardStabilityTracker(confirmation_count=2)
        tracker.update(_state(0.0, 0, 0))
        tracker.update(_state(2.0, 0, 0))
        tracker.update(_state(4.0, None, None, valid=False))
        tracker.update(_state(6.0, 0, 0))

        summary = tracker.build_summary(
            file_path="input/Sporting.mp4",
            backend_name="tesseract",
            roi=(0, 0, 420, 80),
            timestamps_sampled=[0.0, 2.0, 4.0, 6.0],
            min_success_rate=0.1,
        )

        self.assertEqual(len(summary.confirmed_stable_states), 1)
        self.assertEqual(summary.confirmed_stable_states[0].read_count, 2)
        self.assertIsNone(summary.blocker)

    def test_score_change_confirmation_logic(self):
        tracker = ScoreboardStabilityTracker(confirmation_count=2)
        tracker.update(_state(0.0, 0, 0))
        tracker.update(_state(2.0, 0, 0))
        tracker.update(_state(4.0, 1, 0))
        tracker.update(_state(6.0, 1, 0))

        summary = tracker.build_summary(
            file_path="input/Sporting.mp4",
            backend_name="tesseract",
            roi=(0, 0, 420, 80),
            timestamps_sampled=[0.0, 2.0, 4.0, 6.0],
            min_success_rate=0.1,
        )

        self.assertEqual(len(summary.confirmed_stable_states), 2)
        self.assertEqual(len(summary.confirmed_score_changes), 1)
        self.assertEqual(summary.confirmed_score_changes[0].before, (0, 0))
        self.assertEqual(summary.confirmed_score_changes[0].after, (1, 0))

    def test_stability_report_writing(self):
        tracker = ScoreboardStabilityTracker(confirmation_count=2)
        tracker.update(_state(0.0, 0, 0))
        tracker.update(_state(2.0, 0, 0))
        payload = tracker.build_summary(
            file_path="input/Sporting.mp4",
            backend_name="tesseract",
            roi=(0, 0, 420, 80),
            timestamps_sampled=[0.0, 2.0],
            min_success_rate=0.1,
        ).to_dict()

        report_path = write_scoreboard_stability_report(WORKSPACE, payload)
        self.assertTrue(report_path.exists())

        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["file_used"], "input/Sporting.mp4")
        self.assertEqual(report["backend_used"], "tesseract")
        self.assertEqual(report["parse_attempts"], 2)
        self.assertEqual(report["parse_successes"], 2)
        self.assertEqual(report["repeated_state_counts"]["0-0"], 2)


if __name__ == "__main__":
    unittest.main()
