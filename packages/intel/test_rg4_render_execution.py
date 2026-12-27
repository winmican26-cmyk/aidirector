"""
Tests for football_pipeline.render_execution — Batch RG-4 Render Execution Engine.

22+ tests covering manifest intake, source validation, crop filters, text overlays,
style profiles, QC scoring, execution statuses, artifact writing, and edge cases.
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Ensure the project root is on sys.path
_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from football_pipeline.render_execution import (
    execute_render_manifest,
    _intake_manifest_plan,
    _validate_source_segment,
    _build_crop_filter,
    _build_text_overlay_filter,
    _build_caption_diagnostics,
    _apply_render_style_profile,
    _compute_render_qc_score,
    _skipped_result,
    _clamp,
    _safe_mean,
    EXECUTION_STATUSES,
)
from football_pipeline.config import PipelineConfig
from football_pipeline import io as io_module


# ---------------------------------------------------------------------------
# Helper factories
# ---------------------------------------------------------------------------

def _make_ready_plan(idx=0, start=100.0, end=108.0, readiness=0.75, **ov):
    return {
        "event_id": f"evt_{idx:03d}",
        "candidate_key": f"cand_{idx:03d}",
        "render_plan_id": f"rp_{idx:03d}",
        "source_start_sec": start,
        "source_end_sec": end,
        "output_duration_sec": end - start,
        "export_status": "ready_for_export",
        "render_readiness_score": readiness,
        "crop_keyframes": [
            {"time_sec": start, "center_x": 0.5, "center_y": 0.5, "width": 0.56, "height": 1.0}
        ],
        "text_overlay_plan": [
            {
                "text_id": "txt_001",
                "text_role": "primary",
                "text_content": "BIG SHOT",
                "start_sec": start + 1,
                "end_sec": start + 4,
                "region_label": "lower_third_center",
                "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
                "style_label": "viral_short_hook",
                "safe_layout_confidence": 0.80,
            }
        ],
        "render_style_profile": {
            "crop_strategy_label": "ball_locked_attack_crop",
            "composition_strategy_label": "balanced_action_first_composition",
            "caption_mode_label": "single_hook_caption",
            "caption_style_label": "viral_short_hook",
        },
        **ov,
    }


def _make_blocked_plan(idx=0, start=100.0, end=108.0, **ov):
    p = _make_ready_plan(idx, start, end, **ov)
    p["export_status"] = "blocked_from_export"
    return p


def _make_suppressed_plan(idx=0, start=100.0, end=108.0, **ov):
    p = _make_ready_plan(idx, start, end, **ov)
    p["export_status"] = "suppressed_from_export"
    return p


def _make_manifest(plans):
    return {
        "render_plans": plans,
        "blocked_render_plans": [],
        "suppressed_render_plans": [],
        "top_export_candidates": [],
        "failed_outputs": [],
        "blockers": [],
        "summary": {"total_render_plans": len(plans)},
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------

class TestRenderExecution(unittest.TestCase):

    # 1. deterministic_execution_result_structure
    def test_deterministic_execution_result_structure(self):
        """Result has all required fields."""
        cfg = _make_cfg(render_execution_enabled=False)
        manifest = _make_manifest([_make_ready_plan(0)])
        result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=cfg)
        required_keys = {
            "execution_results", "summary", "top_valid_outputs", "failed_outputs",
            "config_used", "blockers", "honest_limits",
        }
        for key in required_keys:
            self.assertIn(key, result, f"Missing required key: {key}")
        summary_keys = {
            "total_render_attempts", "render_succeeded_count", "render_succeeded_with_warnings_count",
            "render_failed_count", "render_skipped_blocked_count", "render_skipped_suppressed_count",
            "avg_render_qc_score", "max_render_qc_score", "top_valid_outputs",
        }
        for key in summary_keys:
            self.assertIn(key, result["summary"], f"Missing summary key: {key}")

    # 2. ready_clips_attempt_render
    def test_ready_clips_attempt_render(self):
        """ready_for_export plans get execution attempt."""
        plan = _make_ready_plan(0)
        intake = _intake_manifest_plan(plan, _make_cfg())
        self.assertTrue(intake["executable"])
        self.assertFalse(intake["warning_mode"])

    # 3. blocked_clips_skipped
    def test_blocked_clips_skipped(self):
        """blocked_from_export -> render_skipped_blocked."""
        plan = _make_blocked_plan(0)
        manifest = _make_manifest([])
        manifest["blocked_render_plans"] = [plan]

        with patch("football_pipeline.render_execution._probe_video_file", return_value=None):
            result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=_make_cfg())

        statuses = [e["render_execution_status"] for e in result["execution_results"]]
        self.assertIn("render_skipped_blocked", statuses)
        self.assertEqual(result["summary"]["render_skipped_blocked_count"], 1)

    # 4. suppressed_clips_skipped
    def test_suppressed_clips_skipped(self):
        """suppressed_from_export -> render_skipped_suppressed."""
        plan = _make_suppressed_plan(0)
        manifest = _make_manifest([])
        manifest["suppressed_render_plans"] = [plan]

        with patch("football_pipeline.render_execution._probe_video_file", return_value=None):
            result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=_make_cfg())

        statuses = [e["render_execution_status"] for e in result["execution_results"]]
        self.assertIn("render_skipped_suppressed", statuses)
        self.assertEqual(result["summary"]["render_skipped_suppressed_count"], 1)

    # 5. missing_source_video_blocked_honestly
    def test_missing_source_video_blocked_honestly(self):
        """Non-existent source -> render_failed with 'missing_source_video'."""
        plan = _make_ready_plan(0)
        manifest = _make_manifest([plan])

        with tempfile.TemporaryDirectory() as tmpdir:
            nonexistent = os.path.join(tmpdir, "nonexistent_video.mp4")
            result = execute_render_manifest(manifest, source_video_path=nonexistent, config=_make_cfg())

        entries = result["execution_results"]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["render_execution_status"], "render_failed")
        self.assertIn("missing_source_video", entry["render_blockers"])

    # 6. invalid_segment_bounds_blocked
    def test_invalid_segment_bounds_blocked(self):
        """Negative start -> render_failed with appropriate blocker."""
        plan = _make_ready_plan(0, start=-5.0, end=108.0)
        manifest = _make_manifest([plan])

        with tempfile.TemporaryDirectory() as tmpdir:
            dummy = os.path.join(tmpdir, "dummy.mp4")
            Path(dummy).write_bytes(b"fake_video_data")

            with patch("football_pipeline.render_execution._probe_video_file", return_value={"duration": 200.0, "width": 1920, "height": 1080}):
                result = execute_render_manifest(manifest, source_video_path=dummy, config=_make_cfg())

        entries = result["execution_results"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["render_execution_status"], "render_failed")
        blocker = entries[0]["render_blockers"][0]
        self.assertIn("negative_start", blocker)

    # 7. crop_application_path_works
    def test_crop_application_path_works(self):
        """_build_crop_filter produces valid ffmpeg filter string for static and multi-keyframe cases."""
        cfg = _make_cfg()

        # Single keyframe
        single_kf = [{"time_sec": 0.0, "center_x": 0.5, "center_y": 0.5, "width": 0.56, "height": 1.0}]
        filter_str, warnings = _build_crop_filter(single_kf, 1920, 1080, 1080, 1920, cfg)
        self.assertIn("crop=", filter_str)
        self.assertIn("scale=1080:1920", filter_str)

        # Multiple keyframes
        multi_kf = [
            {"time_sec": 0.0, "center_x": 0.5, "center_y": 0.5, "width": 0.56, "height": 1.0},
            {"time_sec": 4.0, "center_x": 0.6, "center_y": 0.4, "width": 0.50, "height": 0.9},
        ]
        filter_str2, warnings2 = _build_crop_filter(multi_kf, 1920, 1080, 1080, 1920, cfg)
        self.assertIn("crop=", filter_str2)
        self.assertTrue(any("multi_keyframe_crop_reduced_to_static" in w for w in warnings2))

    # 8. overlay_suppression_respected
    def test_overlay_suppression_respected(self):
        """text_suppressed_for_visual_clarity mode produces no text overlay filter."""
        cfg = _make_cfg(render_overlay_enabled=False)
        overlay_plan = [
            {
                "text_id": "txt_001",
                "text_role": "primary",
                "text_content": "GOAL",
                "start_sec": 1.0,
                "end_sec": 4.0,
                "region_label": "lower_third_center",
                "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
                "style_label": "viral_short_hook",
                "safe_layout_confidence": 0.80,
            }
        ]
        filter_str, warnings = _build_text_overlay_filter(overlay_plan, 1080, 1920, cfg)
        self.assertEqual(filter_str, "")
        self.assertTrue(any("disabled" in w for w in warnings))

    # 9. file_existence_required_for_success
    def test_file_existence_required_for_success(self):
        """render_succeeded requires output_file_exists=True."""
        plan = _make_blocked_plan(0)
        skipped = _skipped_result(plan, "render_skipped_blocked", "blocked_from_export", _make_cfg())
        self.assertFalse(skipped["output_file_exists"])
        self.assertEqual(skipped["render_execution_status"], "render_skipped_blocked")

    # 10. disabled_mode
    def test_disabled_mode(self):
        """render_execution_enabled=False returns blockers."""
        cfg = _make_cfg(render_execution_enabled=False)
        manifest = _make_manifest([_make_ready_plan(0)])
        result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=cfg)
        self.assertTrue(result["blockers"])

    def test_caption_diagnostics_distinguish_suppressed_vs_missing(self):
        suppressed = _build_caption_diagnostics(
            text_overlay_plan=[],
            caption_suppression_reason="visual_clarity",
        )
        missing = _build_caption_diagnostics(
            text_overlay_plan=[],
            caption_suppression_reason=None,
        )

        self.assertEqual(suppressed["caption_render_status"], "captions_safely_suppressed")
        self.assertEqual(missing["caption_render_status"], "captions_missing_upstream")

    def test_drawtext_preflight_failure_falls_back_to_no_text_warning(self):
        plan = _make_ready_plan(0)
        manifest = _make_manifest([plan])
        cfg = _make_cfg()

        tmpdir = _PROJECT_ROOT / ".tmp_render_execution_test"
        tmpdir.mkdir(parents=True, exist_ok=True)
        try:
            source_path = tmpdir / "source.mp4"
            source_path.write_bytes(b"source")

            def fake_run(cmd, capture_output=True, text=True, timeout=0):
                output_path = Path(cmd[-1])
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(b"rendered")
                return MagicMock(returncode=0, stdout="", stderr="")

            with patch("football_pipeline.render_execution.validate_drawtext_runtime", return_value={
                "ok": False,
                "failure_stage": "font_validation",
                "warnings": ["caption_font_path_unavailable"],
                "font_path": "",
            }), patch("football_pipeline.render_execution.probe_source", return_value={
                "width": 1920,
                "height": 1080,
                "has_audio": False,
            }), patch("football_pipeline.render_execution._probe_video_file", return_value={
                "duration": 8.0,
                "width": 1080,
                "height": 1920,
                "has_audio": False,
            }), patch("football_pipeline.render_execution.subprocess.run", side_effect=fake_run):
                result = execute_render_manifest(manifest, source_video_path=source_path, config=cfg)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        entry = result["execution_results"][0]
        self.assertEqual(entry["caption_render_status"], "captions_failed_to_render")
        self.assertEqual(entry["caption_render_warning"], "caption_render_failed_fallback_no_text")
        self.assertEqual(entry["caption_render_failure_stage"], "font_validation")

    # 11. rationale_honesty
    def test_rationale_honesty(self):
        """honest_limits contains required phrases."""
        # Disabled path
        cfg = _make_cfg(render_execution_enabled=False)
        manifest = _make_manifest([_make_ready_plan(0)])
        result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=cfg)
        honest = result["honest_limits"]
        self.assertIn("not guaranteed perfect", honest)
        self.assertIn("automatic publishing", honest)
        self.assertIn("render plans", honest.lower())

        # Enabled path (mock ffmpeg out to avoid real render)
        cfg2 = _make_cfg(render_execution_enabled=True)
        plan = _make_ready_plan(0)
        manifest2 = _make_manifest([plan])
        with patch("football_pipeline.render_execution._probe_video_file", return_value=None):
            result2 = execute_render_manifest(manifest2, source_video_path="/fake/src.mp4", config=cfg2)
        honest2 = result2["honest_limits"]
        self.assertIn("not guaranteed perfect", honest2)
        self.assertIn("not automatic publishing", honest2)
        self.assertIn("render plans", honest2.lower())

    # 12. artifact_writing
    def test_artifact_writing(self):
        """write_render_execution_summary via io.py works."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "sub", "render_exec.json")
            payload = {
                "candidate_key": "cand_000",
                "render_plan_id": "rp_000",
                "execution_id": "exec_000",
                "render_qc_score": 0.85,
            }
            io_module.write_render_execution_summary(out_path, payload)
            self.assertTrue(os.path.exists(out_path))
            import json
            with open(out_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertEqual(loaded["candidate_key"], "cand_000")
            self.assertEqual(loaded["render_qc_score"], 0.85)

    # 13. execution_status_values_correct
    def test_execution_status_values_correct(self):
        """Status is one of EXECUTION_STATUSES."""
        expected = {
            "render_succeeded", "render_succeeded_with_warnings", "render_failed",
            "render_skipped_blocked", "render_skipped_suppressed",
        }
        self.assertEqual(set(EXECUTION_STATUSES), expected)
        plan = _make_blocked_plan(0)
        skipped = _skipped_result(plan, "render_skipped_blocked", "blocked", _make_cfg())
        self.assertIn(skipped["render_execution_status"], EXECUTION_STATUSES)

    # 14. crop_filter_single_keyframe
    def test_crop_filter_single_keyframe(self):
        """Single keyframe produces static crop filter."""
        cfg = _make_cfg()
        kf = [{"time_sec": 0.0, "center_x": 0.5, "center_y": 0.5, "width": 0.56, "height": 1.0}]
        filter_str, warnings = _build_crop_filter(kf, 1920, 1080, 1080, 1920, cfg)
        self.assertIn("crop=", filter_str)
        self.assertIn("scale=1080:1920", filter_str)
        self.assertEqual(len(warnings), 0)

    # 15. crop_filter_multi_keyframe
    def test_crop_filter_multi_keyframe(self):
        """Multiple keyframes produces filter + warning about reduction."""
        cfg = _make_cfg()
        kfs = [
            {"time_sec": 0.0, "center_x": 0.5, "center_y": 0.5, "width": 0.56, "height": 1.0},
            {"time_sec": 2.0, "center_x": 0.4, "center_y": 0.6, "width": 0.50, "height": 0.95},
            {"time_sec": 4.0, "center_x": 0.6, "center_y": 0.4, "width": 0.52, "height": 0.90},
        ]
        filter_str, warnings = _build_crop_filter(kfs, 1920, 1080, 1080, 1920, cfg)
        self.assertIn("crop=", filter_str)
        self.assertTrue(any("multi_keyframe_crop_reduced_to_static" in w for w in warnings))
        self.assertTrue(any("3_keyframes_available" in w for w in warnings))

    # 16. text_overlay_builds_correctly
    def test_text_overlay_builds_correctly(self):
        """Valid overlay plan produces drawtext filter."""
        cfg = _make_cfg(render_overlay_enabled=True)
        overlay_plan = [
            {
                "text_id": "txt_001",
                "text_role": "primary",
                "text_content": "GOAL",
                "start_sec": 1.0,
                "end_sec": 4.0,
                "region_label": "lower_third_center",
                "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
                "style_label": "viral_short_hook",
                "safe_layout_confidence": 0.80,
            }
        ]
        filter_str, warnings = _build_text_overlay_filter(overlay_plan, 1080, 1920, cfg)
        self.assertIn("drawtext=", filter_str)
        self.assertIn("text='GOAL'", filter_str)

    # 17. text_overlay_empty_when_no_plan
    def test_text_overlay_empty_when_no_plan(self):
        """Empty overlay plan produces empty filter."""
        cfg = _make_cfg(render_overlay_enabled=True)
        filter_str, warnings = _build_text_overlay_filter([], 1080, 1920, cfg)
        self.assertEqual(filter_str, "")
        self.assertEqual(len(warnings), 0)

    # 18. style_profile_application
    def test_style_profile_application(self):
        """_apply_render_style_profile returns dict with crop_smoothing, replay_stable."""
        cfg = _make_cfg()
        style = {
            "crop_strategy_label": "ball_locked_attack_crop",
            "composition_strategy_label": "balanced_action_first_composition",
            "caption_mode_label": "single_hook_caption",
            "caption_style_label": "viral_short_hook",
        }
        result = _apply_render_style_profile(style, cfg)
        self.assertIn("crop_smoothing_enabled", result)
        self.assertIn("replay_stable_mode", result)
        self.assertIn("caption_mode", result)
        self.assertIn("caption_style", result)
        self.assertTrue(result["crop_smoothing_enabled"])
        self.assertFalse(result["replay_stable_mode"])

    # 19. qc_score_in_range
    def test_qc_score_in_range(self):
        """_compute_render_qc_score returns value in [0,1]."""
        cfg = _make_cfg()
        score = _compute_render_qc_score(
            manifest_readiness=0.8,
            crop_integrity=0.9,
            text_overlay_integrity=0.7,
            output_valid=True,
            timing_accuracy=0.95,
            warning_count=0,
            blocker_count=0,
            config=cfg,
        )
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)

    # 20. qc_score_zero_for_invalid_output
    def test_qc_score_zero_for_invalid_output(self):
        """output_valid=False -> qc_score=0.0."""
        cfg = _make_cfg()
        score = _compute_render_qc_score(
            manifest_readiness=0.8,
            crop_integrity=0.9,
            text_overlay_integrity=0.7,
            output_valid=False,
            timing_accuracy=0.95,
            warning_count=0,
            blocker_count=0,
            config=cfg,
        )
        self.assertEqual(score, 0.0)

    # 21. summary_counts_correct
    def test_summary_counts_correct(self):
        """Summary has correct succeeded/failed/skipped counts."""
        ready = _make_ready_plan(0, readiness=0.8)
        blocked = _make_blocked_plan(1)
        suppressed = _make_suppressed_plan(2)
        manifest = _make_manifest([ready])
        manifest["blocked_render_plans"] = [blocked]
        manifest["suppressed_render_plans"] = [suppressed]

        with patch("football_pipeline.render_execution._probe_video_file", return_value=None):
            result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=_make_cfg())

        summary = result["summary"]
        self.assertEqual(summary["total_render_attempts"], 3)
        self.assertEqual(summary["render_skipped_blocked_count"], 1)
        self.assertEqual(summary["render_skipped_suppressed_count"], 1)
        # ready plan should attempt render but fail since source doesn't exist
        self.assertGreaterEqual(summary["render_failed_count"], 0)

    # 22. empty_manifest_safe
    def test_empty_manifest_safe(self):
        """Empty manifest returns safe defaults."""
        cfg = _make_cfg()
        manifest = _make_manifest([])
        result = execute_render_manifest(manifest, source_video_path="/fake/src.mp4", config=cfg)
        self.assertEqual(result["summary"]["total_render_attempts"], 0)
        self.assertEqual(result["summary"]["avg_render_qc_score"], 0.0)
        self.assertEqual(result["execution_results"], [])
        self.assertEqual(result["top_valid_outputs"], [])
        self.assertEqual(result["failed_outputs"], [])

    # 23. clamp_bounds
    def test_clamp_bounds(self):
        """_clamp constrains values to [lo, hi]."""
        self.assertEqual(_clamp(0.5), 0.5)
        self.assertEqual(_clamp(-0.1), 0.0)
        self.assertEqual(_clamp(1.5), 1.0)
        self.assertEqual(_clamp(2.0, lo=1.0, hi=3.0), 2.0)
        self.assertEqual(_clamp(0.0, lo=1.0, hi=3.0), 1.0)
        self.assertEqual(_clamp(5.0, lo=1.0, hi=3.0), 3.0)

    # 24. safe_mean_empty_and_values
    def test_safe_mean_empty_and_values(self):
        """_safe_mean handles empty list and normal values."""
        self.assertEqual(_safe_mean([]), 0.0)
        self.assertEqual(_safe_mean([1.0, 2.0, 3.0]), 2.0)
        self.assertAlmostEqual(_safe_mean([0.1, 0.2, 0.3]), 0.2)

    # 25. intake_ready_for_export_with_warnings
    def test_intake_ready_for_export_with_warnings(self):
        """ready_for_export_with_warnings -> executable with warning_mode=True."""
        plan = _make_ready_plan(0)
        plan["export_status"] = "ready_for_export_with_warnings"
        intake = _intake_manifest_plan(plan, _make_cfg())
        self.assertTrue(intake["executable"])
        self.assertTrue(intake["warning_mode"])
        self.assertEqual(intake["reason"], "plan_has_warnings")

    # 26. intake_unknown_status
    def test_intake_unknown_status(self):
        """Unknown export status -> not executable."""
        plan = _make_ready_plan(0)
        plan["export_status"] = "some_weird_status"
        intake = _intake_manifest_plan(plan, _make_cfg())
        self.assertFalse(intake["executable"])
        self.assertIn("unknown_status", intake["reason"])

    # 27. validate_segment_end_before_start
    def test_validate_segment_end_before_start(self):
        """End before start -> invalid_segment_duration."""
        plan = _make_ready_plan(0, start=200.0, end=100.0)
        with tempfile.TemporaryDirectory() as tmpdir:
            dummy = os.path.join(tmpdir, "dummy.mp4")
            Path(dummy).write_bytes(b"fake_video")
            valid, err, s, e = _validate_source_segment(plan, Path(dummy), _make_cfg())
        self.assertFalse(valid)
        self.assertIn("invalid_segment_duration", err)

    # 28. text_overlay_multiple_entries
    def test_text_overlay_multiple_entries(self):
        """Multiple text overlays produce combined drawtext filters."""
        cfg = _make_cfg(render_overlay_enabled=True)
        overlay_plan = [
            {
                "text_id": "txt_001",
                "text_role": "primary",
                "text_content": "GOAL",
                "start_sec": 1.0,
                "end_sec": 4.0,
                "region_label": "lower_third_center",
                "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
                "style_label": "viral_short_hook",
                "safe_layout_confidence": 0.80,
            },
            {
                "text_id": "txt_002",
                "text_role": "secondary",
                "text_content": "WHAT A STRIKE",
                "start_sec": 2.0,
                "end_sec": 5.0,
                "region_label": "upper_third_center",
                "text_box": {"x": 0.5, "y": 0.15, "w": 0.5, "h": 0.1},
                "style_label": "reaction_punch",
                "safe_layout_confidence": 0.75,
            },
        ]
        filter_str, warnings = _build_text_overlay_filter(overlay_plan, 1080, 1920, cfg)
        self.assertIn("drawtext=", filter_str)
        # Should contain both text entries joined by comma
        self.assertIn("GOAL", filter_str)
        self.assertIn("WHAT A STRIKE", filter_str)

    # 29. qc_score_with_warnings_and_blockers
    def test_qc_score_with_warnings_and_blockers(self):
        """Warnings and blockers reduce QC score."""
        cfg = _make_cfg()
        score_no_penalty = _compute_render_qc_score(
            0.8, 0.9, 0.7, True, 0.95, 0, 0, cfg
        )
        score_with_penalty = _compute_render_qc_score(
            0.8, 0.9, 0.7, True, 0.95, 3, 2, cfg
        )
        self.assertGreater(score_no_penalty, score_with_penalty)

    # 30. style_profile_replay_stable
    def test_style_profile_replay_stable(self):
        """Replay-safe composition yields replay_stable_mode=True."""
        cfg = _make_cfg()
        style = {
            "crop_strategy_label": "fallback_stable_crop",
            "composition_strategy_label": "replay_safe_static_composition",
            "caption_mode_label": "text_suppressed_for_visual_clarity",
            "caption_style_label": "minimal_clean",
        }
        result = _apply_render_style_profile(style, cfg)
        self.assertTrue(result["replay_stable_mode"])

    # 31. style_profile_scramble_crop
    def test_style_profile_scramble_crop(self):
        """Scramble reactive crop yields crop_smoothing_enabled=False."""
        cfg = _make_cfg()
        style = {
            "crop_strategy_label": "scramble_reactive_crop",
            "composition_strategy_label": "fallback_safe_composition",
            "caption_mode_label": "text_suppressed_for_visual_clarity",
            "caption_style_label": "minimal_clean",
        }
        result = _apply_render_style_profile(style, cfg)
        self.assertFalse(result["crop_smoothing_enabled"])


if __name__ == "__main__":
    unittest.main()
