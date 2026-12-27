import json
import shutil
import unittest
from pathlib import Path

from football_pipeline.asset_intake import inspect_video
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / "workspace_batch8_test"
SHORT_VIDEO = ROOT / "temp_work" / "batch8_short.mp4"
REAL_VIDEO = ROOT / "input" / "Sporting.mp4"


def _ensure_short_video() -> None:
    if SHORT_VIDEO.exists():
        return
    SHORT_VIDEO.parent.mkdir(parents=True, exist_ok=True)
    import subprocess

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:d=12",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=12",
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(SHORT_VIDEO),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class Batch8AssetIntakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_short_video()
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)
        WORKSPACE.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        if WORKSPACE.exists():
            shutil.rmtree(WORKSPACE)

    def test_explicit_file_path_intake(self):
        result = inspect_video(str(SHORT_VIDEO))
        self.assertTrue(result.file_exists)
        self.assertTrue(result.is_video)
        self.assertGreater(result.duration_sec, 0.0)
        self.assertGreater(result.width, 0)
        self.assertGreater(result.height, 0)

    def test_missing_file_handling(self):
        result = inspect_video(str(ROOT / "missing_match.mp4"))
        self.assertFalse(result.file_exists)
        self.assertEqual(result.classification, "missing")
        self.assertIsNotNone(result.rejection_reason)

    def test_metadata_inspection_marks_short_clip_unusable(self):
        result = inspect_video(str(SHORT_VIDEO))
        self.assertFalse(result.usable_for_broadcast)
        self.assertEqual(result.classification, "too_short")

    def test_validation_handoff_for_missing_file(self):
        cfg = PipelineConfig(workspace_dir=WORKSPACE, explicit_input_path=str(ROOT / "missing_match.mp4"))
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)
        result = orchestrator.analyze_configured_input()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["source"], "explicit_file_path")
        self.assertIn("file_not_found", result["warnings"][0])

    def test_artifact_writing_for_real_asset_if_present(self):
        if not REAL_VIDEO.exists():
            self.skipTest("Real broadcast asset not present: input/Sporting.mp4")

        cfg = PipelineConfig(
            workspace_dir=WORKSPACE,
            explicit_input_path=str(REAL_VIDEO),
            validation_timestamps=[119.996, 120.997, 121.999],
            ocr_validation_frames=3,
            ocr_sample_count=3,
            sample_fps=0.5,
            calibration_mode="auto",
            validation_mode="auto",
            ocr_backend="tesseract",
        )
        orchestrator = FootballPipelineOrchestrator(cfg=cfg)
        result = orchestrator.analyze_configured_input()

        self.assertEqual(result["source"], "explicit_file_path")
        self.assertIn("asset_intake", result)
        self.assertIn("input_validation", result)

        job_dir = WORKSPACE / result["job_id"]
        debug_dir = job_dir / "debug"
        self.assertTrue((debug_dir / "asset_intake_report.json").exists())
        self.assertTrue((debug_dir / "input_validation_report.json").exists())
        self.assertTrue((debug_dir / "runtime_diagnostic_report.json").exists())
        self.assertTrue((debug_dir / "ocr_validation_report.json").exists())
        self.assertTrue((debug_dir / "roi_calibration_report.json").exists())

        calibration = json.loads((debug_dir / "roi_calibration_report.json").read_text(encoding="utf-8"))
        validation = json.loads((debug_dir / "input_validation_report.json").read_text(encoding="utf-8"))

        self.assertGreaterEqual(calibration["parse_success_count"], 1)
        self.assertIn("0-0", calibration["unique_scores"])
        self.assertEqual(validation["classification"], "valid_broadcast_candidate")
        self.assertGreaterEqual(validation["frames_with_scores"], 1)


if __name__ == "__main__":
    unittest.main()
