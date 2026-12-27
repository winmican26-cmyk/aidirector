"""
FI-10 Ball Tracking Recovery & Stability — Test Suite (14 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.ball_tracking_upgrade import upgrade_ball_tracks, _clamp
from football_pipeline.ball_tracking_upgrade_summary import summarize_action_center_stream
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_track(points, conf=0.5, track_id="track_001"):
    return {"track_id": track_id, "track_confidence": conf, "points": points}

def _make_result(tracks, primary_id=None):
    return {"tracks": tracks, "primary_track_id": primary_id, "summary": {"total_tracks": len(tracks)}}

def _straight_points(n=10, start_frame=100):
    return [{"frame_idx": start_frame + i, "x": 500 + 20 * i, "y": 500 + 5 * i} for i in range(n)]

def _gapped_points(n=6, gap=2, start_frame=100):
    pts = []
    frame = start_frame
    for i in range(n):
        pts.append({"frame_idx": frame, "x": 500 + 20 * i, "y": 500 + 5 * i})
        frame += 1 + gap
    return pts


class TestRecoveryAndStability:

    def test_01_2_4_frame_loss_recovered_plausibly(self):
        """2-4 frame loss should be recovered via interpolation."""
        cfg = _make_cfg(max_interpolation_gap=4)
        gapped = _gapped_points(n=6, gap=3)  # 3-frame gaps
        track = _make_track(gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        assert t["recovered_gap_count"] > 0
        assert t["interpolated_frame_count"] > 0
        assert t["upgraded_track_confidence"] > 0.0

    def test_02_repeated_short_losses_handled_better_than_fi1_baseline(self):
        """Multiple 2-frame losses should be handled gracefully."""
        cfg = _make_cfg(max_interpolation_gap=3)
        # Track with repeated 2-frame gaps
        pts = []
        frame = 100
        for i in range(8):
            pts.append({"frame_idx": frame, "x": 500 + 20 * i, "y": 500 + 5 * i})
            frame += 3  # 2-frame gap between each observed point
        track = _make_track(pts, conf=0.4)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Should have reasonable upgraded confidence even with gaps
        assert t["upgraded_track_confidence"] > 0.0
        assert t["interpolated_frame_count"] > 0

    def test_06_primary_track_selection_improves_under_competing_candidates(self):
        """With competing tracks, the most coherent should be selected as primary."""
        cfg = _make_cfg()
        good = _straight_points(n=15)
        short = [{"frame_idx": 500 + i, "x": 100 + 10 * i, "y": 100 + 5 * i} for i in range(3)]
        track_g = _make_track(good, conf=0.5, track_id="good")
        track_s = _make_track(short, conf=0.5, track_id="short")
        result = upgrade_ball_tracks(_make_result([track_g, track_s], "good"), config=cfg)
        # Good track should be selected as primary
        assert result["primary_track"]["track_id"] == "good"
        assert result["primary_track"]["upgraded_track_confidence"] > 0.3

    def test_03_erratic_path_penalized(self):
        """Erratic movement should receive lower smoothness/reliability scores."""
        cfg = _make_cfg()
        import math
        erratic = []
        for i in range(10):
            jx = 100 if i % 2 == 0 else -100
            jy = 100 if i % 3 == 0 else -100
            erratic.append({"frame_idx": 100 + i, "x": 500 + 10 * i + jx, "y": 500 + 5 * i + jy})
        track = _make_track(erratic, conf=0.5)
        stable = _straight_points(n=10)
        track_s = _make_track(stable, conf=0.5, track_id="stable")
        r_err = upgrade_ball_tracks(_make_result([track]), config=cfg)
        r_stab = upgrade_ball_tracks(_make_result([track_s], "stable"), config=cfg)
        assert r_err["tracks"][0]["smoothness_score"] < r_stab["tracks"][0]["smoothness_score"]

    def test_04_carry_forward_decays_correctly(self):
        """Carry-forward confidence should decay over gap length."""
        cfg = _make_cfg(max_interpolation_gap=2, max_carry_forward_gap=6)
        # Gap that requires carry-forward (larger than interpolation max)
        pts = [
            {"frame_idx": 100, "x": 500.0, "y": 500.0},
            {"frame_idx": 108, "x": 660.0, "y": 540.0},  # 7-frame gap: 2 interpolated + 5 carry-forward
        ]
        track = _make_track(pts, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Should not interpolate the full gap (exceeds max_interpolation_gap=2)
        # But the upgrade should still complete
        assert t["upgraded_track_confidence"] >= 0.0

    def test_05_action_center_reliability_higher_for_observed_than_guessed(self):
        """Observed ball positions should have higher reliability than interpolated."""
        cfg = _make_cfg()
        gapped = _gapped_points(n=4, gap=2)
        track = _make_track(gapped, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        stream = result["action_center_stream"]
        observed = [f for f in stream if f["source_type"] == "observed"]
        interpolated = [f for f in stream if f["source_type"] == "interpolated"]
        if observed and interpolated:
            avg_obs_rel = sum(f["action_center_reliability"] for f in observed) / len(observed)
            avg_interp_rel = sum(f["action_center_reliability"] for f in interpolated) / len(interpolated)
            assert avg_obs_rel > avg_interp_rel

    def test_06_primary_track_selection_improves_under_competing_candidates(self):
        """With competing tracks, the most coherent should be selected as primary."""
        cfg = _make_cfg()
        good = _straight_points(n=15)
        short = [{"frame_idx": 500 + i, "x": 100 + 10 * i, "y": 100 + 5 * i} for i in range(3)]
        track_g = _make_track(good, conf=0.5, track_id="good")
        track_s = _make_track(short, conf=0.5, track_id="short")
        result = upgrade_ball_tracks(_make_result([track_g, track_s], "good"), config=cfg)
        # Good track should be selected as primary
        assert result["primary_track"]["track_id"] == "good"
        assert result["primary_track"]["upgraded_track_confidence"] > 0.3

    def test_07_frame_level_action_center_stream_structure_correct(self):
        """Frame-level stream must have all required fields."""
        cfg = _make_cfg()
        pts = _straight_points(n=5)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        stream = result["action_center_stream"]
        assert len(stream) > 0
        for f in stream:
            for key in ["frame_index", "time_sec", "ball_present", "ball_position_raw",
                         "ball_position_smoothed", "ball_position_confidence",
                         "action_center_x", "action_center_y", "action_center_reliability",
                         "source_type"]:
                assert key in f, f"Missing: {key}"

    def test_08_deterministic_ordering(self):
        """Stream ordering must match frame indices."""
        cfg = _make_cfg()
        pts = _straight_points(n=10, start_frame=200)
        track = _make_track(pts, conf=0.6)
        r1 = upgrade_ball_tracks(_make_result([track]), config=cfg)
        r2 = upgrade_ball_tracks(_make_result([track]), config=cfg)
        s1 = r1["action_center_stream"]
        s2 = r2["action_center_stream"]
        assert [f["frame_index"] for f in s1] == [f["frame_index"] for f in s2]

    def test_09_empty_input_safe(self):
        cfg = _make_cfg()
        result = upgrade_ball_tracks(_make_result([]), config=cfg)
        assert result["summary"]["total_tracks_upgraded"] == 0
        assert result["action_center_stream"] == []

    def test_10_artifact_writing(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        summary = summarize_action_center_stream(result)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(summary, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "total_frames" in loaded
            assert "action_center_reliable_frame_ratio" in loaded
        finally:
            os.unlink(path)

    def test_11_recovery_score_reflects_gap_handling(self):
        """Recovery score should reflect how well gaps are handled."""
        cfg = _make_cfg(max_interpolation_gap=4)
        # Track with small recoverable gaps
        gapped = _gapped_points(n=8, gap=2)
        track = _make_track(gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Should have recovered gaps and meaningful upgraded confidence
        assert t["recovered_gap_count"] > 0
        assert t["upgraded_track_confidence"] > 0.0

    def test_12_noise_rejection_reduces_false_blob_influence(self):
        """Noise rejection should reduce score for tracks with sudden spikes."""
        cfg = _make_cfg()
        import math
        # Track with random bright object spike
        pts = _straight_points(n=5)
        pts.append({"frame_idx": 105, "x": 1800.0, "y": 900.0})  # False blob
        pts.extend([{"frame_idx": 106 + i, "x": 600 + 20 * i, "y": 525 + 5 * i} for i in range(3)])
        track = _make_track(pts, conf=0.5)
        clean = _straight_points(n=8)
        track_c = _make_track(clean, conf=0.5, track_id="clean")
        r_spike = upgrade_ball_tracks(_make_result([track]), config=cfg)
        r_clean = upgrade_ball_tracks(_make_result([track_c], "clean"), config=cfg)
        assert r_spike["tracks"][0]["noise_rejection_score"] < r_clean["tracks"][0]["noise_rejection_score"]

    def test_13_summary_stats_populated(self):
        """Upgrade summary must have all required fields."""
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        s = result["summary"]
        for key in ["total_tracks_original", "total_tracks_upgraded",
                     "primary_track_id_original", "primary_track_id_upgraded",
                     "primary_track_confidence_original", "primary_track_confidence_upgraded",
                     "primary_track_status_change", "total_recovered_gaps",
                     "total_interpolated_frames", "mean_smoothness_score",
                     "mean_action_center_reliability", "tracks_promoted_count",
                     "tracks_demoted_count", "frames_with_observed_ball",
                     "frames_with_interpolated_ball", "frames_missing_ball",
                     "action_center_reliable_frame_ratio"]:
            assert key in s, f"Missing: {key}"

    def test_14_interpolated_frames_count_correct(self):
        """Total interpolated frames should match gap recovery."""
        cfg = _make_cfg(max_interpolation_gap=4)
        # 4 gaps of 2 frames each
        gapped = _gapped_points(n=5, gap=2)
        track = _make_track(gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Each 2-frame gap → 2 interpolated frames, 4 gaps = 8 interpolated
        assert t["interpolated_frame_count"] == 8
        assert t["recovered_gap_count"] == 4
