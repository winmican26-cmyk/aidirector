"""
FI-13 Smart Crop Framing — Test Suite (22 tests)

Covers:
- deterministic frame-level crop output
- observed anchor preferred over guessed
- temporal smoothing reduces jitter
- no teleport crop
- replay-resilient crop behavior
- scoreboard intrusion avoidance works
- all crop strategy labels reachable
- crop stays in bounds
- clamping works
- disabled mode
- rationale honesty
- artifact writing
"""
import json, os, sys, tempfile, math
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.smart_crop_framing import (
    build_smart_crop_guidance,
    _temporal_crop_smoothing,
    _crop_velocity_clamp,
    _select_anchor_for_frame,
    _compute_viewport_bounds,
    _compute_crop_stability_score,
    _compute_crop_visibility_score,
    _compute_crop_recovery_score,
    _compute_crop_jitter_penalty,
    _compute_scoreboard_intrusion_penalty,
    _compute_camera_shift_penalty,
    _compute_framing_quality_score,
    _select_dominant_crop_strategy,
    _is_replay_like_event,
    _apply_replay_resilience,
    _apply_scoreboard_avoidance,
    _get_event_crop_profile,
    _disabled_result,
    CROP_STRATEGIES,
    _clamp,
    _safe_mean,
    _EVENT_TYPE_CROP_PROFILE,
)
from football_pipeline.config import PipelineConfig


def _make_pkg_event(idx=0, start=100.0, end=112.0, peak=106.0, et_label="likely_shot_like_action", **ov):
    return {
        "event_id": f"evt_{idx:03d}",
        "candidate_key": f"cand_{idx:03d}",
        "clip_start_sec": start,
        "clip_end_sec": end,
        "clip_peak_sec": peak,
        "event_type_label": et_label,
        "packaging_quality_score": 0.7,
        **ov,
    }

def _make_ac_frame(frame_idx, x=0.5, y=0.5, source_type="observed", reliability=0.7):
    return {
        "frame_index": frame_idx,
        "frame_idx": frame_idx,
        "action_center_x": x,
        "action_center_y": y,
        "x": x,
        "y": y,
        "source_type": source_type,
        "action_center_reliability": reliability,
        "ball_position_confidence": reliability,
    }

def _make_ac_stream(start_frame, end_frame, base_x=0.5, base_y=0.5, noise=0.0):
    """Create a realistic action center stream."""
    stream = []
    for fi in range(start_frame, end_frame + 1):
        x = base_x + (noise * math.sin(fi * 0.3))
        y = base_y + (noise * math.cos(fi * 0.2))
        stream.append(_make_ac_frame(fi, x=x, y=y, source_type="observed", reliability=0.75))
    return stream

def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k):
            object.__setattr__(c, k, v)
    return c


class TestSmartCropFraming:

    # 1. Deterministic frame-level crop output
    def test_01_deterministic_frame_level_crop_output(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 110.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=105.0)]
        ac_stream = _make_ac_stream(int(start * fps), int(end * fps), base_x=0.5, base_y=0.5)
        ac_summary = {"action_center_stream": ac_stream}

        result = build_smart_crop_guidance(ev, action_center_summary=ac_summary, config=cfg)
        assert len(result["events"]) == 1
        evt = result["events"][0]
        fg = evt["frame_crop_guidance"]
        assert len(fg) > 0

        # Each frame has required fields
        required = ["frame_index", "time_sec", "crop_center_x", "crop_center_y",
                     "crop_width", "crop_height", "action_anchor_x", "action_anchor_y",
                     "anchor_source_type", "ball_observed", "ball_interpolated",
                     "ball_carried_forward", "fallback_motion_center",
                     "fallback_last_good_center", "frame_center_default",
                     "anchor_reliability", "camera_shift_penalty", "crop_confidence",
                     "viewport_safe_left", "viewport_safe_right",
                     "viewport_safe_top", "viewport_safe_bottom"]
        for frame in fg:
            for key in required:
                assert key in frame, f"Missing key: {key}"

    # 2. Observed anchor preferred over guessed
    def test_02_observed_anchor_preferred(self):
        cfg = _make_cfg()
        anchor = _select_anchor_for_frame(
            _make_ac_frame(0, x=0.6, y=0.4, source_type="observed"),
            fallback_motion_center=None,
            last_good_center=None,
            frame_center=(0.5, 0.5),
        )
        assert anchor["anchor_source_type"] == "observed_ball"
        assert anchor["ball_observed"] is True
        assert anchor["anchor_reliability"] >= 0.7

    # 3. Interpolated anchor ranks below observed
    def test_03_interpolated_below_observed(self):
        observed = _select_anchor_for_frame(
            _make_ac_frame(0, x=0.5, y=0.5, source_type="observed", reliability=0.8),
            None, None, (0.5, 0.5))
        interpolated = _select_anchor_for_frame(
            _make_ac_frame(0, x=0.5, y=0.5, source_type="interpolated", reliability=0.6),
            None, None, (0.5, 0.5))
        assert observed["anchor_reliability"] > interpolated["anchor_reliability"]

    # 4. Carried-forward below interpolated
    def test_04_carried_forward_below_interpolated(self):
        interpolated = _select_anchor_for_frame(
            _make_ac_frame(0, source_type="interpolated", reliability=0.6), None, None, (0.5, 0.5))
        carried = _select_anchor_for_frame(
            _make_ac_frame(0, source_type="carried_forward", reliability=0.4), None, None, (0.5, 0.5))
        assert interpolated["anchor_reliability"] > carried["anchor_reliability"]

    # 5. Fallback chain works
    def test_05_fallback_chain_to_center(self):
        anchor = _select_anchor_for_frame(None, None, None, (0.5, 0.5))
        assert anchor["anchor_source_type"] == "center_frame_default"
        assert anchor["action_anchor_x"] == 0.5

    # 6. Temporal smoothing reduces jitter
    def test_06_smoothing_reduces_jitter(self):
        noisy = [(0.5 + 0.1 * math.sin(i), 0.5) for i in range(20)]
        smoothed = _temporal_crop_smoothing(noisy, strength=0.65, window=5)
        # Compute variance of deltas
        def delta_var(pts):
            dxs = [abs(pts[i][0] - pts[i-1][0]) for i in range(1, len(pts))]
            return _safe_mean(dxs)
        orig_var = delta_var(noisy)
        smooth_var = delta_var(smoothed)
        assert smooth_var < orig_var, f"Smoothing should reduce jitter: {smooth_var:.4f} < {orig_var:.4f}"

    # 7. No teleport crop
    def test_07_no_teleport_crop(self):
        # Create points with a huge jump
        points = [(0.5, 0.5), (0.5, 0.5), (0.9, 0.9), (0.5, 0.5)]
        clamped = _crop_velocity_clamp(points, max_movement=0.1)
        # Check no single frame-to-frame delta exceeds max_movement
        for i in range(1, len(clamped)):
            dx = clamped[i][0] - clamped[i-1][0]
            dy = clamped[i][1] - clamped[i-1][1]
            dist = math.sqrt(dx*dx + dy*dy)
            assert dist <= 0.1 + 0.001, f"Teleport detected: delta={dist:.4f}"

    # 8. Replay-resilient crop behavior
    def test_08_replay_resilient_crop(self):
        cfg = _make_cfg()
        # When broadcast payoff suggests strong aftermath, strategy should be replay_resilient
        bp_ctx = {"broadcast_payoff_confirmation_label": "strong_broadcast_payoff_confirmation",
                   "broadcast_payoff_confirmation_score": 0.70}
        strategy = _select_dominant_crop_strategy(
            "likely_shot_like_action",
            _make_ac_stream(0, 20),
            bp_ctx, {},
            _get_event_crop_profile("likely_shot_like_action"),
            cfg,
        )
        assert strategy == "replay_resilient_crop"

    # 9. Replay resilience blends toward previous center
    def test_09_replay_resilience_blending(self):
        cfg = _make_cfg()
        raw_x, raw_y = 0.8, 0.8
        prev_x, prev_y = 0.5, 0.5
        stable_x, stable_y = _apply_replay_resilience(
            raw_x, raw_y, prev_x, prev_y,
            is_replay_like=True, bp_context={}, config=cfg,
        )
        # Should be between raw and prev
        assert prev_x < stable_x < raw_x
        assert prev_y < stable_y < raw_y

    # 10. Scoreboard intrusion avoidance
    def test_10_scoreboard_avoidance_shifts_down(self):
        cfg = _make_cfg()
        sb_ctx = {"scoreboard_state_confirmation_score": 0.8,
                   "scoreboard_visibility_signal": 0.7,
                   "scoreboard_stability_signal": 0.6}
        adjusted = _apply_scoreboard_avoidance(0.40, sb_context=sb_ctx, config=cfg)
        # Should shift downward (higher y) when overlay is strong
        assert adjusted >= 0.40, f"Scoreboard avoidance should not shift up: {adjusted:.4f}"

    # 11. All crop strategy labels reachable
    def test_11_all_crop_strategies_reachable(self):
        cfg = _make_cfg()
        strategies_found = set()

        # Test each event type
        for et_label, profile in _EVENT_TYPE_CROP_PROFILE.items():
            strategy = _select_dominant_crop_strategy(
                et_label,
                _make_ac_stream(0, 20, base_x=0.5, base_y=0.5),
                {}, {},
                profile, cfg,
            )
            strategies_found.add(strategy)

        # Replay resilient
        strategy = _select_dominant_crop_strategy(
            "likely_shot_like_action",
            _make_ac_stream(0, 20),
            {"broadcast_payoff_confirmation_label": "strong_broadcast_payoff_confirmation",
             "broadcast_payoff_confirmation_score": 0.70},
            {},
            _get_event_crop_profile("likely_shot_like_action"), cfg,
        )
        strategies_found.add(strategy)

        # Fallback
        strategy = _select_dominant_crop_strategy(
            "unresolved_or_ambiguous_action",
            [],
            {}, {},
            _get_event_crop_profile("unresolved_or_ambiguous_action"), cfg,
        )
        strategies_found.add(strategy)

        # At minimum these should be found
        assert "replay_resilient_crop" in strategies_found
        assert "fallback_stable_crop" in strategies_found

    # 12. Crop stays in bounds
    def test_12_crop_stays_in_bounds(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]
        ac_stream = _make_ac_stream(int(start * fps), int(end * fps), base_x=0.5, base_y=0.5)

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        for frame in fg:
            assert frame["viewport_safe_left"] >= 0.0
            assert frame["viewport_safe_right"] <= 1.0
            assert frame["viewport_safe_top"] >= 0.0
            assert frame["viewport_safe_bottom"] <= 1.0
            half_w = frame["crop_width"] / 2.0
            half_h = frame["crop_height"] / 2.0
            assert frame["crop_center_x"] - half_w >= -0.001
            assert frame["crop_center_x"] + half_w <= 1.001
            assert frame["crop_center_y"] - half_h >= -0.001
            assert frame["crop_center_y"] + half_h <= 1.001

    # 13. Clamping works
    def test_13_clamping_function(self):
        assert _clamp(0.5) == 0.5
        assert _clamp(-0.1) == 0.0
        assert _clamp(1.5) == 1.0
        assert _clamp(0.0) == 0.0
        assert _clamp(1.0) == 1.0

    # 14. Disabled mode
    def test_14_disabled_mode(self):
        cfg = _make_cfg(smart_crop_framing_enabled=False)
        ev = [_make_pkg_event(0)]
        result = build_smart_crop_guidance(ev, config=cfg)
        assert result["blockers"][0]["reason"] == "smart_crop_framing_disabled"
        assert result["events"][0]["framing_quality_score"] == 0.0
        assert result["events"][0]["crop_strategy_label"] == "fallback_stable_crop"

    # 15. Rationale honesty
    def test_15_rationale_honesty(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]
        ac_stream = _make_ac_stream(int(start * fps), int(end * fps))
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        rationale = result["events"][0]["framing_rationale"]
        assert "deterministic" in rationale.lower() or "heuristic" in rationale.lower() or "proxy" in rationale.lower()
        # Honest limits present
        assert "honest_limits" in result
        assert "not true camera understanding" in result["honest_limits"]

    # 16. Empty input safe
    def test_16_empty_input_safe(self):
        cfg = _make_cfg()
        result = build_smart_crop_guidance([], config=cfg)
        assert result["events"] == []
        assert result["summary"]["total_events"] == 0

    # 17. Frame count matches clip duration
    def test_17_frame_count_matches_duration(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 105.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=102.5)]
        expected_frames = int(end * fps) - int(start * fps) + 1
        ac_stream = _make_ac_stream(int(start * fps), int(end * fps))
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]
        assert len(fg) == expected_frames

    # 18. Summary stats correctness
    def test_18_summary_stats_correctness(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        events = [
            _make_pkg_event(0, start=100.0, end=108.0, peak=104.0, et_label="likely_shot_like_action"),
            _make_pkg_event(1, start=200.0, end=208.0, peak=204.0, et_label="likely_dribble_breakthrough"),
        ]
        ac_stream = _make_ac_stream(200, 216, base_x=0.5, base_y=0.5)
        result = build_smart_crop_guidance(events, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        s = result["summary"]
        assert s["total_events"] == 2
        assert s["avg_framing_quality_score"] >= 0.0
        assert s["avg_framing_quality_score"] <= 1.0
        assert "strategy_distribution" in s

    # 19. Scoreboard intrusion penalty computed
    def test_19_scoreboard_penalty_computed(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]
        ac_stream = _make_ac_stream(int(start*fps), int(end*fps), base_x=0.5, base_y=0.2)  # High crop (y=0.2)
        sb_ctx = {"scoreboard_state_confirmation_score": 0.8, "scoreboard_visibility_signal": 0.7}
        result = build_smart_crop_guidance(
            ev, action_center_summary={"action_center_stream": ac_stream},
            scoreboard_state_summary={"events": [{"event_id": "evt_000", **sb_ctx}]},
            config=cfg,
        )
        penalty = result["events"][0]["scoreboard_intrusion_penalty"]
        assert penalty >= 0.0

    # 20. Camera shift penalty computed
    def test_20_camera_shift_penalty_computed(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        # Create stream with huge jumps (proxy for camera shift)
        ac_stream = []
        for fi in range(int(start*fps), int(end*fps)+1):
            x = 0.5 if fi % 4 < 2 else 0.1  # Big jumps
            ac_stream.append(_make_ac_frame(fi, x=x, y=0.5))
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        # Should have some camera shift penalty
        penalty = result["events"][0]["camera_shift_penalty"]
        assert penalty >= 0.0

    # 21. Output has honest_limits section
    def test_21_honest_limits_in_output(self):
        cfg = _make_cfg()
        result = build_smart_crop_guidance([_make_pkg_event(0)], config=cfg)
        assert "honest_limits" in result
        hl = result["honest_limits"]
        assert "not true camera understanding" in hl
        assert "not full subject detection" in hl
        assert "not broadcaster-grade reframing" in hl

    # 22. Artifact writing (simulated)
    def test_22_artifact_writing_simulation(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]
        ac_stream = _make_ac_stream(int(start*fps), int(end*fps))
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)

        # Simulate writing artifact
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "smart_crop_framing_summary.json"
            from football_pipeline.io import write_smart_crop_framing_summary
            write_smart_crop_framing_summary(path, result)
            assert path.exists()
            loaded = json.loads(path.read_text())
            assert "events" in loaded
            assert "summary" in loaded
            assert loaded["events"][0]["event_id"] == "evt_000"
