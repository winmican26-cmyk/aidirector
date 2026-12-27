"""
Tests for RG-5 Visual Quality enhancements.

Covers: build_enhanced_text_filter, _adaptive_font_size, _style_params,
        _check_text_readability, build_enhanced_ffmpeg_cmd,
        compute_render_qc_score_v2, assess_visual_quality.
"""

import pytest
from football_pipeline.render_visual_enhancements import (
    build_enhanced_text_filter,
    _adaptive_font_size,
    _style_params,
    _check_text_readability,
    build_enhanced_ffmpeg_cmd,
    compute_render_qc_score_v2,
    assess_visual_quality,
)
from football_pipeline.config import PipelineConfig


def _make_text_overlay(text="BIG SHOT", style="viral_short_hook", conf=0.80):
    return {
        "text_id": "txt_001",
        "text_role": "primary",
        "text_content": text,
        "start_sec": 1.0,
        "end_sec": 4.0,
        "region_label": "lower_third_center",
        "text_box": {"x": 0.5, "y": 0.89, "w": 0.5, "h": 0.1},
        "style_label": style,
        "safe_layout_confidence": conf,
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestVisualQuality:

    # ------------------------------------------------------------------
    # 1. text_readability_improvements
    # ------------------------------------------------------------------
    def test_text_readability_improvements(self):
        """Enhanced text filter includes borderw (stroke) and shadowx/shadowy (shadow)."""
        plan = [_make_text_overlay()]
        cfg = _make_cfg()
        filter_str, warnings = build_enhanced_text_filter(plan, 1080, 1920, cfg)
        assert "borderw=" in filter_str
        assert "shadowx=" in filter_str
        assert "shadowy=" in filter_str

    # ------------------------------------------------------------------
    # 2. stroke_shadow_applied
    # ------------------------------------------------------------------
    def test_stroke_shadow_applied(self):
        """Filter string contains borderw and shadowx/shadowy."""
        plan = [_make_text_overlay(text="HELLO", style="reaction_punch")]
        filter_str, _ = build_enhanced_text_filter(plan, 1080, 1920)
        assert "borderw=4" in filter_str
        assert "shadowx=3" in filter_str
        assert "shadowy=3" in filter_str

    # ------------------------------------------------------------------
    # 3. layout_respected
    # ------------------------------------------------------------------
    def test_layout_respected(self):
        """Text overlay uses planned text_box coordinates."""
        plan = [_make_text_overlay()]
        plan[0]["text_box"] = {"x": 0.3, "y": 0.75, "w": 0.4, "h": 0.1}
        filter_str, _ = build_enhanced_text_filter(plan, 1080, 1920)
        # x = 0.3 * 1080 = 324, y = 0.75 * 1920 = 1440
        assert "x=324" in filter_str
        assert "y=1440" in filter_str

    # ------------------------------------------------------------------
    # 4. no_overlap_violations
    # ------------------------------------------------------------------
    def test_no_overlap_violations(self):
        """Multiple overlays don't produce conflicting filters."""
        plan = [
            _make_text_overlay(text="FIRST", conf=0.9),
            _make_text_overlay(text="SECOND", conf=0.85),
        ]
        plan[1]["text_id"] = "txt_002"
        plan[1]["text_box"] = {"x": 0.5, "y": 0.70, "w": 0.5, "h": 0.1}
        filter_str, warnings = build_enhanced_text_filter(plan, 1080, 1920)
        # Each overlay produces its own drawtext filter, separated by comma
        parts = filter_str.split(",")
        drawtext_parts = [p for p in parts if p.startswith("drawtext=")]
        assert len(drawtext_parts) == 2
        # No overlap warnings
        assert not any("overlap" in w for w in warnings)

    # ------------------------------------------------------------------
    # 5. qc_score_improves_vs_rg4_baseline
    # ------------------------------------------------------------------
    def test_qc_score_improves_vs_rg4_baseline(self):
        """compute_render_qc_score_v2 with good inputs > base_qc_score alone."""
        base = 0.60
        motion_stats = {
            "motion_smoothness": 0.9,
            "continuity_score": 0.85,
            "jitter_score": 0.95,
            "avg_velocity": 0.5,
            "total_frames": 30,
        }
        score = compute_render_qc_score_v2(
            base_qc_score=base,
            motion_stats=motion_stats,
            text_readability_ok=True,
            audio_present=True,
            visual_flags=[],
        )
        assert score > base

    # ------------------------------------------------------------------
    # 6. penalties_triggered_correctly
    # ------------------------------------------------------------------
    def test_penalties_triggered_correctly(self):
        """Jitter and silent clip penalties reduce QC score."""
        motion_stats_bad = {
            "motion_smoothness": 0.3,
            "continuity_score": 0.3,
            "jitter_score": 0.5,
            "avg_velocity": 0.01,
            "total_frames": 30,
        }
        score_good = compute_render_qc_score_v2(
            base_qc_score=0.80,
            motion_stats={"motion_smoothness": 0.9, "continuity_score": 0.9, "jitter_score": 0.95, "avg_velocity": 0.5, "total_frames": 30},
            text_readability_ok=True,
            audio_present=True,
            visual_flags=[],
        )
        score_bad = compute_render_qc_score_v2(
            base_qc_score=0.80,
            motion_stats=motion_stats_bad,
            text_readability_ok=False,
            audio_present=False,
            visual_flags=[],
        )
        assert score_bad < score_good

    # ------------------------------------------------------------------
    # 7. adaptive_font_size_scales_by_style
    # ------------------------------------------------------------------
    def test_adaptive_font_size_scales_by_style(self):
        """Different styles get different font sizes."""
        cfg = _make_cfg()
        h = 1920
        size_viral = _adaptive_font_size("viral_short_hook", h, cfg)
        size_calm = _adaptive_font_size("calm_descriptive", h, cfg)
        assert size_viral > size_calm

    # ------------------------------------------------------------------
    # 8. style_params_return_colors
    # ------------------------------------------------------------------
    def test_style_params_return_colors(self):
        """_style_params returns font_color, stroke_color, shadow_offset."""
        cfg = _make_cfg()
        for style in ["viral_short_hook", "reaction_punch", "minimal_clean"]:
            font_color, stroke_color, shadow_offset = _style_params(style, cfg)
            assert isinstance(font_color, str) and len(font_color) > 0
            assert isinstance(stroke_color, str) and len(stroke_color) > 0
            assert isinstance(shadow_offset, int) and shadow_offset > 0

    # ------------------------------------------------------------------
    # 9. text_readability_check
    # ------------------------------------------------------------------
    def test_text_readability_check(self):
        """_check_text_readability returns True for adequate sizes, False for too small."""
        # Adequate: font_size=60, output_height=1920, conf=0.8
        assert _check_text_readability(60, 1920, 0.8) is True
        # Too small: font_size=5, output_height=1920
        assert _check_text_readability(5, 1920, 0.8) is False
        # Low confidence
        assert _check_text_readability(60, 1920, 0.1) is False

    # ------------------------------------------------------------------
    # 10. enhanced_ffmpeg_cmd_includes_audio
    # ------------------------------------------------------------------
    def test_enhanced_ffmpeg_cmd_includes_audio(self):
        """build_enhanced_ffmpeg_cmd with audio produces -c:a flag."""
        cmd = build_enhanced_ffmpeg_cmd(
            crop_filter="crop=1080:1920:0:0",
            text_filter="",
            source_path="input.mp4",
            output_path="output.mp4",
            start_sec=0.0,
            duration=5.0,
            config=_make_cfg(),
            has_audio=True,
        )
        assert "-c:a" in cmd
        assert "aac" in cmd

    # ------------------------------------------------------------------
    # 11. enhanced_ffmpeg_cmd_mutes_without_audio
    # ------------------------------------------------------------------
    def test_enhanced_ffmpeg_cmd_mutes_without_audio(self):
        """Without audio produces -an flag."""
        cmd = build_enhanced_ffmpeg_cmd(
            crop_filter="crop=1080:1920:0:0",
            text_filter="",
            source_path="input.mp4",
            output_path="output.mp4",
            start_sec=0.0,
            duration=5.0,
            config=_make_cfg(),
            has_audio=False,
        )
        assert "-an" in cmd

    # ------------------------------------------------------------------
    # 12. enhanced_ffmpeg_cmd_uses_bitrate
    # ------------------------------------------------------------------
    def test_enhanced_ffmpeg_cmd_uses_bitrate(self):
        """Command includes -b:v with config bitrate."""
        cfg = _make_cfg(rg5_target_bitrate="6M")
        cmd = build_enhanced_ffmpeg_cmd(
            crop_filter="crop=1080:1920:0:0",
            text_filter="",
            source_path="input.mp4",
            output_path="output.mp4",
            start_sec=0.0,
            duration=5.0,
            config=cfg,
            has_audio=False,
        )
        assert "-b:v" in cmd
        assert "6M" in cmd

    # ------------------------------------------------------------------
    # 13. assess_visual_quality_flags
    # ------------------------------------------------------------------
    def test_assess_visual_quality_flags(self):
        """assess_visual_quality returns appropriate flags for given conditions."""
        render_result = {
            "applied_text_overlays": [{"rendered": True}],
            "render_style_profile": {},
            "audio_present": True,
        }
        motion_stats = {
            "jitter_score": 0.9,
            "continuity_score": 0.85,
            "motion_smoothness": 0.8,
        }
        result = assess_visual_quality(render_result, motion_stats)
        flags = result["visual_quality_flags"]
        assert "text_rendered" in flags
        assert "audio_present" in flags
        assert "visual_quality_acceptable" in flags
        assert "silent_clip" not in flags

    # ------------------------------------------------------------------
    # 14. motion_stats_in_qc
    # ------------------------------------------------------------------
    def test_motion_stats_in_qc(self):
        """Motion stats fields (smoothness, continuity) affect QC score."""
        base = 0.70
        motion_good = {
            "motion_smoothness": 0.95,
            "continuity_score": 0.90,
            "jitter_score": 0.95,
            "avg_velocity": 0.5,
            "total_frames": 30,
        }
        motion_bad = {
            "motion_smoothness": 0.10,
            "continuity_score": 0.15,
            "jitter_score": 0.95,
            "avg_velocity": 0.5,
            "total_frames": 30,
        }
        score_good = compute_render_qc_score_v2(
            base, motion_good, True, True, []
        )
        score_bad = compute_render_qc_score_v2(
            base, motion_bad, True, True, []
        )
        assert score_good > score_bad

    # ------------------------------------------------------------------
    # 15. audio_absent_penalized
    # ------------------------------------------------------------------
    def test_audio_absent_penalized(self):
        """audio_present=False reduces QC score via silent_clip_penalty."""
        motion_stats = {
            "motion_smoothness": 0.8,
            "continuity_score": 0.8,
            "jitter_score": 0.9,
            "avg_velocity": 0.5,
            "total_frames": 30,
        }
        score_with_audio = compute_render_qc_score_v2(
            0.75, motion_stats, True, audio_present=True, visual_flags=[]
        )
        score_without_audio = compute_render_qc_score_v2(
            0.75, motion_stats, True, audio_present=False, visual_flags=[]
        )
        assert score_without_audio < score_with_audio

    # ------------------------------------------------------------------
    # 16. text_readability_warning
    # ------------------------------------------------------------------
    def test_text_readability_warning(self):
        """Poor text readability adds warning flag."""
        plan = [_make_text_overlay(conf=0.1)]
        filter_str, warnings = build_enhanced_text_filter(
            plan, 1080, 1920, _make_cfg()
        )
        assert any("text_readability" in w for w in warnings)

    # ------------------------------------------------------------------
    # 17. multi_overlay_filter_chain
    # ------------------------------------------------------------------
    def test_multi_overlay_filter_chain(self):
        """Multiple overlays produce comma-separated filter chain."""
        plan = [
            _make_text_overlay(text="OVERLAY1", conf=0.9),
            _make_text_overlay(text="OVERLAY2", conf=0.85),
        ]
        plan[1]["text_id"] = "txt_002"
        plan[1]["text_box"] = {"x": 0.5, "y": 0.70, "w": 0.5, "h": 0.1}
        filter_str, warnings = build_enhanced_text_filter(plan, 1080, 1920)
        assert filter_str.count("drawtext=") == 2
        # The two drawtext filters are comma-separated
        assert "," in filter_str

    # ------------------------------------------------------------------
    # 18. empty_overlay_plan
    # ------------------------------------------------------------------
    def test_empty_overlay_plan(self):
        """Empty text_overlay_plan returns empty filter string."""
        filter_str, warnings = build_enhanced_text_filter(
            [], 1080, 1920, _make_cfg()
        )
        assert filter_str == ""
