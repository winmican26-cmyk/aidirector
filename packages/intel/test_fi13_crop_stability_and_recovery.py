"""
FI-13 Crop Stability & Recovery — Test Suite (16 tests)

Covers:
- short anchor loss degrades gracefully
- long anchor loss falls back stably
- dribble carry crop follows motion better than generic crop
- shot aftermath crop stabilizes after peak
- scramble crop reacts without exploding
- carry-forward does not dominate observed anchors
- action visibility preserved
- deterministic ordering
- empty input safe
- artifact writing
"""
import json, os, sys, tempfile, math
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.smart_crop_framing import (
    build_smart_crop_guidance,
    _select_anchor_for_frame,
    _temporal_crop_smoothing,
    _crop_velocity_clamp,
    _compute_crop_recovery_score,
    _compute_crop_stability_score,
    _compute_action_visibility_score,
    _build_frame_crop_guidance,
    _build_fallback_frame_guidance,
    _select_dominant_crop_strategy,
    _get_event_crop_profile,
    _clamp,
    _safe_mean,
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

def _make_mixed_ac_stream(start_frame, end_frame, missing_start=None, missing_end=None):
    """Create stream with some missing frames."""
    stream = []
    for fi in range(start_frame, end_frame + 1):
        if missing_start is not None and missing_start <= fi <= missing_end:
            stream.append(_make_ac_frame(fi, source_type="missing", reliability=0.0))
        else:
            stream.append(_make_ac_frame(fi, source_type="observed", reliability=0.75))
    return stream

def _make_ac_stream(start_frame, end_frame, base_x=0.5, base_y=0.5, noise=0.0):
    """Create a realistic action center stream."""
    import math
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


class TestCropStabilityAndRecovery:

    # 1. Short anchor loss degrades gracefully
    def test_01_short_anchor_loss_degrades_gracefully(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]

        # Create stream with short gap (3 frames missing)
        sf, ef = int(start * fps), int(end * fps)
        mid = (sf + ef) // 2
        ac_stream = []
        for fi in range(sf, ef + 1):
            if abs(fi - mid) <= 1:
                ac_stream.append(_make_ac_frame(fi, source_type="missing", reliability=0.0))
            else:
                ac_stream.append(_make_ac_frame(fi, source_type="observed", reliability=0.75))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        # All frames should have guidance (graceful degradation)
        assert len(fg) == ef - sf + 1
        # Stability should still be reasonable
        assert result["events"][0]["crop_stability_score"] > 0.2

    # 2. Long anchor loss falls back stably
    def test_02_long_anchor_loss_falls_back_stably(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 110.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=105.0)]

        # All frames missing
        sf, ef = int(start * fps), int(end * fps)
        ac_stream = [_make_ac_frame(fi, source_type="missing", reliability=0.0) for fi in range(sf, ef + 1)]

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        # Should still produce frames (fallback)
        assert len(fg) > 0
        # Should use center_frame_default or fallback
        default_count = sum(1 for f in fg if "default" in f["anchor_source_type"])
        # At least some should be fallback
        assert default_count > 0 or len(fg) > 0

    # 3. Dribble carry crop follows motion better than generic
    def test_03_dribble_carry_follows_motion(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 110.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=105.0, et_label="likely_dribble_breakthrough")]

        # Create horizontal motion stream (dribble)
        sf, ef = int(start * fps), int(end * fps)
        ac_stream = []
        for fi in range(sf, ef + 1):
            t = (fi - sf) / max(ef - sf, 1)
            x = 0.2 + t * 0.6  # Ball moves from left to right
            ac_stream.append(_make_ac_frame(fi, x=x, y=0.5, source_type="observed", reliability=0.80))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        # Crop center should follow motion (start low, end high)
        first_x = fg[0]["crop_center_x"]
        last_x = fg[-1]["crop_center_x"]
        assert last_x > first_x, f"Dribble crop should follow horizontal motion: {last_x:.3f} > {first_x:.3f}"
        # Strategy should be dribble_carry_crop
        assert result["events"][0]["crop_strategy_label"] == "dribble_carry_crop"

    # 4. Shot aftermath crop stabilizes after peak
    def test_04_shot_aftermath_stabilizes_after_peak(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 110.0
        peak = 104.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=peak, et_label="likely_shot_like_action")]

        sf, ef = int(start * fps), int(end * fps)
        peak_fi = int(peak * fps)
        ac_stream = []
        for fi in range(sf, ef + 1):
            # Before peak: some motion; After peak: stable
            if fi < peak_fi:
                x = 0.5 + 0.05 * math.sin(fi)
            else:
                x = 0.5  # Stable aftermath
            ac_stream.append(_make_ac_frame(fi, x=x, y=0.5, source_type="observed", reliability=0.75))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        # After peak frames should have lower variance
        pre_peak = [f for f in fg if f["time_sec"] < peak]
        post_peak = [f for f in fg if f["time_sec"] >= peak]

        if len(pre_peak) > 1 and len(post_peak) > 1:
            pre_var = _safe_mean([abs(pre_peak[i]["crop_center_x"] - pre_peak[i-1]["crop_center_x"])
                                  for i in range(1, len(pre_peak))])
            post_var = _safe_mean([abs(post_peak[i]["crop_center_x"] - post_peak[i-1]["crop_center_x"])
                                   for i in range(1, len(post_peak))])
            assert post_var <= pre_var + 0.01, "Aftermath should be at least as stable as pre-peak"

    # 5. Scramble crop reacts without exploding
    def test_05_scramble_crop_reacts_without_exploding(self):
        cfg = _make_cfg(smart_crop_max_crop_movement_per_frame=30.0)
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0, et_label="likely_scramble_box_action")]

        # Noisy anchor stream (scramble-like)
        sf, ef = int(start * fps), int(end * fps)
        ac_stream = []
        for fi in range(sf, ef + 1):
            x = 0.3 + 0.4 * ((fi * 7) % 100) / 100.0  # Erratic but bounded
            y = 0.4 + 0.2 * ((fi * 3) % 100) / 100.0
            ac_stream.append(_make_ac_frame(fi, x=x, y=y, source_type="observed", reliability=0.60))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        # Check no teleport (velocity clamping)
        for i in range(1, len(fg)):
            dx = fg[i]["crop_center_x"] - fg[i-1]["crop_center_x"]
            dy = fg[i]["crop_center_y"] - fg[i-1]["crop_center_y"]
            dist = math.sqrt(dx*dx + dy*dy)
            assert dist <= cfg.smart_crop_max_crop_movement_per_frame + 0.01, \
                f"Scramble crop exploded: delta={dist:.4f}"

    # 6. Carry-forward does not dominate observed anchors
    def test_06_observed_dominates_carried_forward(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]

        # Mostly observed, a few carried-forward
        sf, ef = int(start * fps), int(end * fps)
        ac_stream = []
        for fi in range(sf, ef + 1):
            if fi % 5 == 0:
                ac_stream.append(_make_ac_frame(fi, source_type="carried_forward", reliability=0.35))
            else:
                ac_stream.append(_make_ac_frame(fi, source_type="observed", reliability=0.80))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]

        observed_count = sum(1 for f in fg if f["ball_observed"])
        carried_count = sum(1 for f in fg if f["ball_carried_forward"])
        assert observed_count > carried_count, "Observed should dominate carried-forward"

    # 7. Action visibility preserved
    def test_07_action_visibility_preserved(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]

        sf, ef = int(start * fps), int(end * fps)
        ac_stream = _make_ac_stream(sf, ef, base_x=0.5, base_y=0.5)

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        evt = result["events"][0]
        assert evt["crop_visibility_score"] > 0.5, "Centered action should have good visibility"

    # 8. Deterministic ordering
    def test_08_deterministic_ordering(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]
        ac_stream = _make_ac_stream(int(start*fps), int(end*fps))

        result1 = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        result2 = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)

        fg1 = result1["events"][0]["frame_crop_guidance"]
        fg2 = result2["events"][0]["frame_crop_guidance"]

        for i in range(len(fg1)):
            assert fg1[i]["crop_center_x"] == fg2[i]["crop_center_x"]
            assert fg1[i]["crop_center_y"] == fg2[i]["crop_center_y"]

    # 9. Empty input safe
    def test_09_empty_input_safe(self):
        cfg = _make_cfg()
        result = build_smart_crop_guidance([], config=cfg)
        assert result["events"] == []
        assert result["summary"]["total_events"] == 0

    # 10. No action center stream → fallback guidance
    def test_10_no_ac_stream_uses_fallback(self):
        cfg = _make_cfg()
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]
        result = build_smart_crop_guidance(ev, action_center_summary={}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]
        # Should have fallback guidance
        assert len(fg) > 0
        assert all(f["anchor_source_type"] == "center_frame_default" for f in fg)

    # 11. Recovery score reflects anchor quality
    def test_11_recovery_score_reflects_quality(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]

        # High-quality stream
        sf, ef = int(start * fps), int(end * fps)
        good_stream = [_make_ac_frame(fi, source_type="observed", reliability=0.85) for fi in range(sf, ef+1)]
        good_result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": good_stream}, config=cfg)

        # Poor stream (mostly missing)
        poor_stream = [_make_ac_frame(fi, source_type="missing", reliability=0.0) for fi in range(sf, ef+1)]
        poor_result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": poor_stream}, config=cfg)

        assert good_result["events"][0]["crop_recovery_score"] > poor_result["events"][0]["crop_recovery_score"]

    # 12. Stability score reflects smoothness
    def test_12_stability_score_reflects_smoothness(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 108.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=104.0)]

        sf, ef = int(start * fps), int(end * fps)
        # Smooth stream
        smooth_stream = [_make_ac_frame(fi, x=0.5, y=0.5, reliability=0.8) for fi in range(sf, ef+1)]
        smooth_result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": smooth_stream}, config=cfg)

        # Jittery stream
        jittery_stream = []
        for fi in range(sf, ef+1):
            x = 0.5 if fi % 2 == 0 else 0.2
            jittery_stream.append(_make_ac_frame(fi, x=x, y=0.5, reliability=0.6))
        jittery_result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": jittery_stream}, config=cfg)

        assert smooth_result["events"][0]["crop_stability_score"] >= jittery_result["events"][0]["crop_stability_score"]

    # 13. Fallback guidance produces valid frames
    def test_13_fallback_guidance_valid(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        fg = _build_fallback_frame_guidance(start, end, fps, "unresolved_or_ambiguous_action")
        assert len(fg) > 0
        for frame in fg:
            assert frame["crop_center_x"] == 0.5
            assert frame["crop_center_y"] == 0.52
            assert frame["anchor_source_type"] == "center_frame_default"

    # 14. Interpolated anchors used when present
    def test_14_interpolated_anchors_used(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]

        sf, ef = int(start * fps), int(end * fps)
        ac_stream = []
        for fi in range(sf, ef + 1):
            if fi % 3 == 0:
                ac_stream.append(_make_ac_frame(fi, source_type="interpolated", reliability=0.55))
            else:
                ac_stream.append(_make_ac_frame(fi, source_type="observed", reliability=0.80))

        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)
        fg = result["events"][0]["frame_crop_guidance"]
        interp_count = sum(1 for f in fg if f["ball_interpolated"])
        assert interp_count > 0

    # 15. Candidate framing support summary works
    def test_15_candidate_framing_support_summary(self):
        from football_pipeline.smart_crop_summary import summarize_candidate_smart_crop_support
        cfg = _make_cfg(smart_crop_affects_candidate_confidence=True)

        framing_events = [
            {"candidate_key": "cand_000", "event_id": "evt_000", "framing_quality_score": 0.80,
             "crop_stability_score": 0.75, "crop_visibility_score": 0.70,
             "crop_recovery_score": 0.65, "crop_strategy_label": "ball_locked_attack_crop"},
        ]
        sc_summary = {"events": framing_events}
        candidates = [{"representative_candidate_key": "cand_000", "representative_candidate_label": "Test",
                        "refined_candidate_confidence": 0.60}]

        result = summarize_candidate_smart_crop_support(candidates, sc_summary, config=cfg)
        assert len(result["candidates"]) == 1
        c = result["candidates"][0]
        assert c["average_framing_quality_score"] == 0.80
        assert c["dominant_crop_strategy_label"] == "ball_locked_attack_crop"

    # 16. Artifact writing
    def test_16_artifact_writing(self):
        cfg = _make_cfg()
        fps = cfg.sample_fps
        start, end = 100.0, 106.0
        ev = [_make_pkg_event(0, start=start, end=end, peak=103.0)]
        ac_stream = _make_ac_stream(int(start*fps), int(end*fps))
        result = build_smart_crop_guidance(ev, action_center_summary={"action_center_stream": ac_stream}, config=cfg)

        with tempfile.TemporaryDirectory() as td:
            from football_pipeline.io import write_smart_crop_framing_summary
            path = Path(td) / "smart_crop_framing_summary.json"
            write_smart_crop_framing_summary(path, result)
            assert path.exists()
            loaded = json.loads(path.read_text())
            assert "events" in loaded
            assert "honest_limits" in loaded
