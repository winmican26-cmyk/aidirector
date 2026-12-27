"""Tests for football_pipeline.dynamic_crop_engine."""
import math

import pytest

from football_pipeline.dynamic_crop_engine import (
    interpolate_crop_keyframes,
    _interpolate_at_time,
    _lerp,
    _ease_in_out,
    _replicate_single_keyframe,
    _default_crop_frames,
    apply_motion_smoothing,
    _moving_average,
    apply_velocity_clamp,
    enforce_viewport_safety,
    analyze_crop_motion,
    _clamp,
    _safe_mean,
)
from football_pipeline.config import PipelineConfig


def _make_kf(time_sec, cx=0.5, cy=0.5, w=0.56, h=1.0, conf=0.7):
    return {
        "time_sec": time_sec,
        "center_x": cx,
        "center_y": cy,
        "width": w,
        "height": h,
        "confidence": conf,
        "source_type": "ball_observed",
    }


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestDynamicCropEngine:

    # ------------------------------------------------------------------
    # 1. interpolation_correctness
    # ------------------------------------------------------------------
    def test_interpolation_correctness(self):
        kfs = [
            _make_kf(0.0, cx=0.3, cy=0.4),
            _make_kf(2.0, cx=0.7, cy=0.6),
        ]
        frames = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=2.0, fps=30.0)
        assert len(frames) == 60  # 2 * 30

        # First frame should match first keyframe
        assert frames[0]["center_x"] == pytest.approx(0.3, abs=1e-6)
        assert frames[0]["center_y"] == pytest.approx(0.4, abs=1e-6)

        # Last frame time is set to end_sec but position is at t=59/30
        # Verify first frame and midpoint correctness instead
        mid = frames[30]
        assert mid["center_x"] == pytest.approx(0.5, abs=1e-4)
        assert mid["center_y"] == pytest.approx(0.5, abs=1e-4)

        # Verify monotonic interpolation (center_x increases steadily)
        for i in range(1, len(frames)):
            assert frames[i]["center_x"] > frames[i - 1]["center_x"] - 1e-9

    # ------------------------------------------------------------------
    # 2. no_teleport_jumps
    # ------------------------------------------------------------------
    def test_no_teleport_jumps(self):
        kfs = [
            _make_kf(0.0, cx=0.2, cy=0.2),
            _make_kf(3.0, cx=0.8, cy=0.8),
        ]
        frames = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=3.0, fps=30.0)

        max_delta = 0.05
        for i in range(1, len(frames)):
            dx = frames[i]["center_x"] - frames[i - 1]["center_x"]
            dy = frames[i]["center_y"] - frames[i - 1]["center_y"]
            dist = math.sqrt(dx * dx + dy * dy)
            assert dist < max_delta, (
                f"Jump of {dist:.4f} between frames {i - 1} and {i}"
            )

    # ------------------------------------------------------------------
    # 3. velocity_clamping_works
    # ------------------------------------------------------------------
    def test_velocity_clamping_works(self):
        frames = [
            {"center_x": 0.1 + i * 0.08, "center_y": 0.5}
            for i in range(20)
        ]
        max_delta = 0.04
        clamped = apply_velocity_clamp(frames, max_delta=max_delta)

        for i in range(1, len(clamped)):
            dx = clamped[i]["center_x"] - clamped[i - 1]["center_x"]
            dy = clamped[i]["center_y"] - clamped[i - 1]["center_y"]
            dist = math.sqrt(dx * dx + dy * dy)
            assert dist <= max_delta + 1e-9, (
                f"Clamped frame {i} moved {dist:.4f} (max {max_delta})"
            )

    # ------------------------------------------------------------------
    # 4. smoothing_reduces_jitter
    # ------------------------------------------------------------------
    def test_smoothing_reduces_jitter(self):
        # Create jittery center_x values
        base = [0.5 + 0.01 * i for i in range(30)]
        jittery = [b + 0.05 * ((-1) ** i) for i, b in enumerate(base)]

        cx_vals = list(jittery)
        cy_vals = [0.5] * 30
        frames = [
            {"center_x": cx_vals[i], "center_y": cy_vals[i]}
            for i in range(len(cx_vals))
        ]
        smoothed = apply_motion_smoothing(frames, strength=0.8, window=5)

        orig_var = _variance(cx_vals)
        smooth_var = _variance([f["center_x"] for f in smoothed])
        assert smooth_var < orig_var, (
            f"Smoothing did not reduce variance: {smooth_var:.6f} >= {orig_var:.6f}"
        )

    # ------------------------------------------------------------------
    # 5. bounds_respected
    # ------------------------------------------------------------------
    def test_bounds_respected(self):
        frames = [
            {"center_x": -0.2, "center_y": 1.5, "width": 0.56, "height": 1.0},
            {"center_x": 1.3, "center_y": -0.1, "width": 0.56, "height": 1.0},
        ]
        safe = enforce_viewport_safety(frames, source_width=1920, source_height=1080)

        for f in safe:
            half_w = f["width"] / 2
            half_h = f["height"] / 2
            assert f["center_x"] - half_w >= 0.0
            assert f["center_x"] + half_w <= 1.0
            assert f["center_y"] - half_h >= 0.0
            assert f["center_y"] + half_h <= 1.0
            assert f.get("viewport_safe") is True

    # ------------------------------------------------------------------
    # 6. determinism
    # ------------------------------------------------------------------
    def test_determinism(self):
        kfs = [
            _make_kf(0.0, cx=0.3, cy=0.4),
            _make_kf(1.0, cx=0.7, cy=0.6),
        ]
        run1 = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=1.0, fps=30.0)
        run2 = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=1.0, fps=30.0)
        assert len(run1) == len(run2)
        for a, b in zip(run1, run2):
            for key in ("center_x", "center_y", "width", "height"):
                assert a[key] == pytest.approx(b[key], abs=1e-9)

    # ------------------------------------------------------------------
    # 7. multi_keyframe_behavior
    # ------------------------------------------------------------------
    def test_multi_keyframe_behavior(self):
        kfs = [
            _make_kf(0.0, cx=0.2, cy=0.3),
            _make_kf(1.0, cx=0.5, cy=0.5),
            _make_kf(2.0, cx=0.8, cy=0.7),
        ]
        frames = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=2.0, fps=30.0)

        # First frame should match first keyframe
        first = frames[0]
        assert first["center_x"] == pytest.approx(0.2, abs=1e-4)
        assert first["center_y"] == pytest.approx(0.3, abs=1e-4)

        # Frame at t=1.0 should be near middle keyframe (frame index 30)
        kf1_frame = frames[30]
        assert kf1_frame["center_x"] == pytest.approx(0.5, abs=1e-3)
        assert kf1_frame["center_y"] == pytest.approx(0.5, abs=1e-3)

        # Mid between kf0 and kf1 (frame ~15, t~0.5)
        mid = frames[15]
        assert 0.2 < mid["center_x"] < 0.5
        assert 0.3 < mid["center_y"] < 0.5

    # ------------------------------------------------------------------
    # 8. fallback_only_for_single_keyframe
    # ------------------------------------------------------------------
    def test_fallback_only_for_single_keyframe(self):
        kf = _make_kf(1.0, cx=0.6, cy=0.6)
        frames = _replicate_single_keyframe(kf, start_sec=0.0, end_sec=1.0, fps=30.0)

        assert len(frames) == 30
        for f in frames:
            assert f["center_x"] == pytest.approx(0.6, abs=1e-6)
            assert f["center_y"] == pytest.approx(0.6, abs=1e-6)

    # ------------------------------------------------------------------
    # 9. ease_interpolation
    # ------------------------------------------------------------------
    def test_ease_interpolation(self):
        assert _ease_in_out(0.0) == pytest.approx(0.0, abs=1e-9)
        assert _ease_in_out(1.0) == pytest.approx(1.0, abs=1e-9)
        assert _ease_in_out(0.5) == pytest.approx(0.5, abs=1e-9)

        # Ease should produce S-curve: values near 0 and 1 are dampened
        assert _ease_in_out(0.1) < 0.1
        assert _ease_in_out(0.9) > 0.9

    # ------------------------------------------------------------------
    # 10. lerp_correctness
    # ------------------------------------------------------------------
    def test_lerp_correctness(self):
        assert _lerp(0.0, 10.0, 0.0) == pytest.approx(0.0)
        assert _lerp(0.0, 10.0, 1.0) == pytest.approx(10.0)
        assert _lerp(0.0, 10.0, 0.5) == pytest.approx(5.0)
        assert _lerp(2.0, 8.0, 0.25) == pytest.approx(3.5)
        assert _lerp(100.0, 200.0, 0.75) == pytest.approx(175.0)

    # ------------------------------------------------------------------
    # 11. moving_average_smooths
    # ------------------------------------------------------------------
    def test_moving_average_smooths(self):
        noisy = [0.5, 0.9, 0.5, 0.9, 0.5, 0.9, 0.5, 0.9, 0.5, 0.9]
        smoothed = _moving_average(noisy, window=3, strength=0.5)
        assert len(smoothed) == len(noisy)

        # Smoothed should have less variance than original
        orig_var = _variance(noisy)
        smooth_var = _variance(smoothed)
        assert smooth_var < orig_var

    # ------------------------------------------------------------------
    # 12. viewport_safety_clamps_edges
    # ------------------------------------------------------------------
    def test_viewport_safety_clamps_edges(self):
        # Crop center near the right edge with a wide crop that extends past it
        frames = [
            {"center_x": 0.9, "center_y": 0.1, "width": 0.56, "height": 1.0},
        ]
        safe = enforce_viewport_safety(frames, source_width=1920, source_height=1080)

        f = safe[0]
        # Crop box must be fully within bounds in pixel space
        left_px = (f["center_x"] - f["width"] / 2) * 1920
        right_px = (f["center_x"] + f["width"] / 2) * 1920
        top_px = (f["center_y"] - f["height"] / 2) * 1080
        bottom_px = (f["center_y"] + f["height"] / 2) * 1080

        assert left_px >= 0.0
        assert right_px <= 1920.0
        assert top_px >= 0.0
        assert bottom_px <= 1080.0

    # ------------------------------------------------------------------
    # 13. analyze_motion_healthy
    # ------------------------------------------------------------------
    def test_analyze_motion_healthy(self):
        frames = [
            {"center_x": 0.01 + 0.02 * i, "center_y": 0.5}
            for i in range(50)
        ]
        result = analyze_crop_motion(frames)
        assert "motion_healthy" in result["visual_quality_flags"]
        assert result["jitter_score"] > 0.5
        assert result["continuity_score"] > 0.5

    # ------------------------------------------------------------------
    # 14. analyze_motion_detects_jitter
    # ------------------------------------------------------------------
    def test_analyze_motion_detects_jitter(self):
        # Erratic motion: velocities jump between small and large
        positions = [0.5]
        for i in range(50):
            if i % 3 == 0:
                positions.append(positions[-1] + 0.08)  # big jump
            else:
                positions.append(positions[-1] + 0.002)  # tiny move

        frames = [{"center_x": positions[i], "center_y": 0.5} for i in range(len(positions))]
        result = analyze_crop_motion(frames)
        assert result["jitter_score"] < 0.5
        assert "high_jitter" in result["visual_quality_flags"]

    # ------------------------------------------------------------------
    # 15. analyze_motion_single_frame
    # ------------------------------------------------------------------
    def test_analyze_motion_single_frame(self):
        frames = [{"center_x": 0.5, "center_y": 0.5}]
        result = analyze_crop_motion(frames)
        assert result["avg_velocity"] == 0.0
        assert result["max_velocity"] == 0.0
        assert "static_crop" in result["visual_quality_flags"]

    # ------------------------------------------------------------------
    # 16. empty_keyframes_default
    # ------------------------------------------------------------------
    def test_empty_keyframes_default(self):
        frames = interpolate_crop_keyframes(
            [], start_sec=0.0, end_sec=1.0, fps=30.0
        )
        assert len(frames) == 30
        for f in frames:
            assert f["center_x"] == pytest.approx(0.5, abs=1e-6)
            assert f["center_y"] == pytest.approx(0.5, abs=1e-6)
            assert f["width"] == pytest.approx(0.5625, abs=1e-6)
            assert f["height"] == pytest.approx(1.0, abs=1e-6)

    # ------------------------------------------------------------------
    # 17. single_keyframe_replication
    # ------------------------------------------------------------------
    def test_single_keyframe_replication(self):
        kf = _make_kf(0.5, cx=0.65, cy=0.35)
        frames = interpolate_crop_keyframes(
            [kf], start_sec=0.0, end_sec=1.0, fps=30.0
        )
        assert len(frames) == 30
        for f in frames:
            assert f["center_x"] == pytest.approx(0.65, abs=1e-6)
            assert f["center_y"] == pytest.approx(0.35, abs=1e-6)
            assert f["source_type"] == "ball_observed"

    # ------------------------------------------------------------------
    # 18. velocity_clamp_preserves_direction
    # ------------------------------------------------------------------
    def test_velocity_clamp_preserves_direction(self):
        frames = [
            {"center_x": 0.1 + i * 0.06, "center_y": 0.5}
            for i in range(10)
        ]
        clamped = apply_velocity_clamp(frames, max_delta=0.04)

        # Direction should be preserved: center_x should be non-decreasing
        for i in range(1, len(clamped)):
            assert clamped[i]["center_x"] >= clamped[i - 1]["center_x"] - 1e-9

    # ------------------------------------------------------------------
    # 19. smoothing_does_not_erase_intent
    # ------------------------------------------------------------------
    def test_smoothing_does_not_erase_intent(self):
        # Strong rightward movement
        frames = [
            {"center_x": 0.1 + 0.02 * i, "center_y": 0.5}
            for i in range(30)
        ]
        smoothed = apply_motion_smoothing(frames, strength=0.5, window=5)

        # Net displacement should still be significant (not erased)
        net_before = frames[-1]["center_x"] - frames[0]["center_x"]
        net_after = smoothed[-1]["center_x"] - smoothed[0]["center_x"]
        assert net_after > 0.4 * net_before, (
            f"Smoothing erased intent: net_after={net_after:.4f}, net_before={net_before:.4f}"
        )

    # ------------------------------------------------------------------
    # 20. crop_interpolation_at_boundaries
    # ------------------------------------------------------------------
    def test_crop_interpolation_at_boundaries(self):
        kfs = [
            _make_kf(1.0, cx=0.4, cy=0.5),
            _make_kf(3.0, cx=0.6, cy=0.5),
        ]

        # Time before first keyframe should return first keyframe
        before = _interpolate_at_time(kfs, t=0.0, mode="linear")
        assert before["center_x"] == pytest.approx(0.4, abs=1e-6)
        assert before["center_y"] == pytest.approx(0.5, abs=1e-6)

        # Time after last keyframe should return last keyframe
        after = _interpolate_at_time(kfs, t=5.0, mode="linear")
        assert after["center_x"] == pytest.approx(0.6, abs=1e-6)
        assert after["center_y"] == pytest.approx(0.5, abs=1e-6)

    # ------------------------------------------------------------------
    # 21. default_crop_frames_valid
    # ------------------------------------------------------------------
    def test_default_crop_frames_valid(self):
        frames = _default_crop_frames(start_sec=0.0, end_sec=2.0, fps=30.0)
        assert len(frames) == 60
        for f in frames:
            assert 0.0 <= f["center_x"] <= 1.0
            assert 0.0 <= f["center_y"] <= 1.0
            assert f["width"] > 0
            assert f["height"] > 0
            assert f["source_type"] == "center_default"
        # First and last time values
        assert frames[0]["time_sec"] == pytest.approx(0.0, abs=1e-3)
        assert frames[-1]["time_sec"] == pytest.approx(2.0, abs=1e-3)

    # ------------------------------------------------------------------
    # 22. clamp_and_safe_mean_helpers
    # ------------------------------------------------------------------
    def test_clamp_and_safe_mean_helpers(self):
        assert _clamp(0.5, 0.0, 1.0) == pytest.approx(0.5)
        assert _clamp(-0.3, 0.0, 1.0) == pytest.approx(0.0)
        assert _clamp(1.5, 0.0, 1.0) == pytest.approx(1.0)
        assert _clamp(5.0, 0.0, 10.0) == pytest.approx(5.0)
        assert _clamp(-2.0, 0.0, 10.0) == pytest.approx(0.0)
        assert _clamp(12.0, 0.0, 10.0) == pytest.approx(10.0)

        assert _safe_mean([1.0, 2.0, 3.0]) == pytest.approx(2.0)
        assert _safe_mean([]) == pytest.approx(0.0)
        assert _safe_mean([42.0]) == pytest.approx(42.0)

    # ------------------------------------------------------------------
    # 23. multi_keyframe_linear_interpolation
    # ------------------------------------------------------------------
    def test_multi_keyframe_linear_interpolation(self):
        kfs = [
            _make_kf(0.0, cx=0.0, cy=0.0),
            _make_kf(2.0, cx=1.0, cy=1.0),
        ]
        frames = interpolate_crop_keyframes(kfs, start_sec=0.0, end_sec=2.0, fps=30.0)

        # At t=1.0 (frame 30), values should be exactly midpoint
        mid_frame = frames[30]
        assert mid_frame["center_x"] == pytest.approx(0.5, abs=1e-4)
        assert mid_frame["center_y"] == pytest.approx(0.5, abs=1e-4)

        # At t=0.5 (frame 15), values should be 0.25
        quarter_frame = frames[15]
        assert quarter_frame["center_x"] == pytest.approx(0.25, abs=1e-3)
        assert quarter_frame["center_y"] == pytest.approx(0.25, abs=1e-3)

    # ------------------------------------------------------------------
    # 24. motion_continuity_score
    # ------------------------------------------------------------------
    def test_motion_continuity_score(self):
        # Perfectly smooth, constant-velocity motion
        frames = [
            {"center_x": 0.001 * i, "center_y": 0.5}
            for i in range(50)
        ]
        result = analyze_crop_motion(frames)
        assert result["continuity_score"] == pytest.approx(1.0, abs=1e-4), (
            f"Expected 1.0 continuity for smooth motion, got {result['continuity_score']}"
        )


# ------------------------------------------------------------------
# Helper
# ------------------------------------------------------------------
def _variance(values):
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return sum((v - mean) ** 2 for v in values) / len(values)
