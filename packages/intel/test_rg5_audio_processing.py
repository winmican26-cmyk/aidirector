"""
Tests for football_pipeline.audio_processing (RG-5 batch).
"""
from __future__ import annotations

import os
import unittest
from unittest import mock
from pathlib import Path

from football_pipeline.audio_processing import (
    probe_source_audio,
    build_audio_filter,
    build_audio_ffmpeg_args,
    trim_audio_segment,
    check_audio_video_sync,
    compute_audio_presence_score,
)
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestAudioProcessing(unittest.TestCase):

    # -- 1. audio_present_in_output --
    def test_audio_present_in_output(self):
        args, included = build_audio_ffmpeg_args(
            start_sec=0.0, duration=10.0, source_has_audio=True
        )
        self.assertTrue(included)
        codec_args = [a for a in args if a in ("-c:a", "-b:a", "-ar")]
        self.assertGreater(len(codec_args), 0, "Should contain audio codec args")
        self.assertIn("-c:a", args)
        self.assertIn("aac", args)

    # -- 2. audio_trimmed_correctly --
    def test_audio_trimmed_correctly(self):
        flt, present = build_audio_filter(
            start_sec=5.0, end_sec=15.0, source_has_audio=True
        )
        self.assertTrue(present)
        self.assertIn("atrim=start=5.0:end=15.0", flt)

    # -- 3. mute_fallback_works --
    def test_mute_fallback_works(self):
        # source_has_audio=False
        args, included = build_audio_ffmpeg_args(
            start_sec=0.0, duration=10.0, source_has_audio=False
        )
        self.assertFalse(included)
        self.assertIn("-an", args)

        # config disabled
        cfg = _make_cfg(rg5_audio_enabled=False)
        args2, included2 = build_audio_ffmpeg_args(
            start_sec=0.0, duration=10.0, source_has_audio=True, config=cfg
        )
        self.assertFalse(included2)
        self.assertIn("-an", args2)

    # -- 4. normalization_optional --
    def test_normalization_optional(self):
        # Default config has normalization disabled
        flt_no_norm, _ = build_audio_filter(
            start_sec=0.0, end_sec=10.0, source_has_audio=True
        )
        self.assertNotIn("loudnorm", flt_no_norm)

        # With normalization enabled
        cfg = _make_cfg(rg5_audio_normalization_enabled=True)
        flt_norm, _ = build_audio_filter(
            start_sec=0.0, end_sec=10.0, source_has_audio=True, config=cfg
        )
        self.assertIn("loudnorm", flt_norm)

    # -- 5. no_desync --
    def test_no_desync(self):
        flt, _ = build_audio_filter(
            start_sec=0.0, end_sec=10.0, source_has_audio=True
        )
        self.assertIn("aresample=async=1", flt)

    # -- 6. deterministic_behavior --
    def test_deterministic_behavior(self):
        results = []
        for _ in range(5):
            flt, present = build_audio_filter(
                start_sec=2.5, end_sec=12.5, source_has_audio=True
            )
            results.append((flt, present))
        self.assertEqual(len(set(r[0] for r in results)), 1, "Filter string should be deterministic")
        self.assertTrue(all(r[1] for r in results))

    # -- 7. probe_source_audio_returns_structure --
    @mock.patch("football_pipeline.audio_processing.subprocess.run")
    def test_probe_source_audio_returns_structure(self, mock_run):
        mock_run.return_value = mock.Mock(
            returncode=0,
            stdout='{"streams": [{"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}]}',
        )
        result = probe_source_audio("dummy.mp4")
        self.assertIsInstance(result, dict)
        self.assertIn("has_audio", result)
        self.assertTrue(result["has_audio"])

    # -- 8. probe_nonexistent_file --
    def test_probe_nonexistent_file(self):
        result = probe_source_audio("this_file_does_not_exist_xyz.mp4")
        self.assertIsInstance(result, dict)
        self.assertIn("has_audio", result)
        self.assertFalse(result["has_audio"])

    # -- 9. build_audio_filter_empty_when_disabled --
    def test_build_audio_filter_empty_when_disabled(self):
        cfg = _make_cfg(rg5_audio_enabled=False)
        flt, present = build_audio_filter(
            start_sec=0.0, end_sec=10.0, source_has_audio=True, config=cfg
        )
        self.assertEqual(flt, "")
        self.assertFalse(present)

    # -- 10. build_audio_filter_includes_loudnorm_when_normalization --
    def test_build_audio_filter_includes_loudnorm_when_normalization(self):
        cfg = _make_cfg(rg5_audio_normalization_enabled=True)
        flt, present = build_audio_filter(
            start_sec=1.0, end_sec=8.0, source_has_audio=True, config=cfg
        )
        self.assertTrue(present)
        self.assertIn("loudnorm=I=-16:TP=-1.5:LRA=11", flt)

    # -- 11. compute_audio_presence_score_full --
    def test_compute_audio_presence_score_full(self):
        score = compute_audio_presence_score(
            source_has_audio=True,
            audio_enabled=True,
            audio_normalization=True,
            trim_success=True,
        )
        self.assertGreaterEqual(score, 0.8)

    # -- 12. compute_audio_presence_score_no_source --
    def test_compute_audio_presence_score_no_source(self):
        score = compute_audio_presence_score(
            source_has_audio=False,
            audio_enabled=True,
            audio_normalization=False,
            trim_success=False,
        )
        self.assertAlmostEqual(score, 0.3, places=4)

    # -- 13. compute_audio_presence_score_disabled --
    def test_compute_audio_presence_score_disabled(self):
        score = compute_audio_presence_score(
            source_has_audio=True,
            audio_enabled=False,
            audio_normalization=False,
            trim_success=False,
        )
        self.assertAlmostEqual(score, 0.0, places=4)

    # -- 14. check_audio_video_sync_returns_structure --
    @mock.patch("football_pipeline.audio_processing.subprocess.run")
    def test_check_audio_video_sync_returns_structure(self, mock_run):
        mock_run.return_value = mock.Mock(
            returncode=0,
            stdout='{"streams": [{"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}]}',
        )
        result = check_audio_video_sync("dummy.mp4", start_sec=0.0, end_sec=10.0)
        self.assertIsInstance(result, dict)
        self.assertIn("has_audio", result)
        self.assertIn("video_duration_expected", result)
        self.assertIn("sync_check", result)
        self.assertAlmostEqual(result["video_duration_expected"], 10.0)

    # -- 15. trim_audio_segment_returns_structure --
    @mock.patch("football_pipeline.audio_processing.subprocess.run")
    def test_trim_audio_segment_returns_structure(self, mock_run):
        mock_run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("football_pipeline.audio_processing.Path.exists", return_value=True):
            result = trim_audio_segment(
                source_path="src.mp4",
                output_path="out.aac",
                start_sec=1.0,
                end_sec=6.0,
                normalize=False,
            )
        self.assertIsInstance(result, dict)
        self.assertIn("success", result)
        self.assertIn("output_path", result)
        self.assertIn("duration_sec", result)
        self.assertAlmostEqual(result["duration_sec"], 5.0)
        self.assertTrue(result["success"])

    # -- 16. audio_filter_duration_matches_clip --
    def test_audio_filter_duration_matches_clip(self):
        start = 3.0
        end = 13.0
        flt, _ = build_audio_filter(start_sec=start, end_sec=end, source_has_audio=True)
        expected_trim = f"atrim=start={start}:end={end}"
        self.assertIn(expected_trim, flt)


if __name__ == "__main__":
    unittest.main()
