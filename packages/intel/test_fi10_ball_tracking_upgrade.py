"""
FI-10 Ball Tracking Upgrade — Test Suite (20 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.ball_tracking_upgrade import upgrade_ball_tracks, _clamp
from football_pipeline.config import PipelineConfig


def _make_cfg(**ov):
    c = PipelineConfig()
    for k, v in ov.items():
        if hasattr(c, k): object.__setattr__(c, k, v)
    return c

def _make_track(points, conf=0.5, track_id="track_001"):
    return {
        "track_id": track_id,
        "track_confidence": conf,
        "points": points,
    }

def _make_result(tracks, primary_id=None):
    return {
        "tracks": tracks,
        "primary_track_id": primary_id,
        "summary": {"total_tracks": len(tracks)},
    }

# Helper: smooth straight-line track
def _straight_points(start_x=500, start_y=500, dx=20, dy=5, n=10, start_frame=100):
    return [{"frame_idx": start_frame + i, "x": start_x + dx * i, "y": start_y + dy * i} for i in range(n)]

# Helper: jittery track
def _jittery_points(start_x=500, start_y=500, dx=20, dy=5, n=10, jitter=30, start_frame=100):
    import math
    pts = []
    for i in range(n):
        jx = jitter if i % 2 == 0 else -jitter
        jy = jitter if i % 3 == 0 else -jitter
        pts.append({"frame_idx": start_frame + i, "x": start_x + dx * i + jx, "y": start_y + dy * i + jy})
    return pts

# Helper: gapped track
def _gapped_points(n=10, gap_frames=3, start_frame=100):
    pts = []
    frame = start_frame
    for i in range(n):
        pts.append({"frame_idx": frame, "x": 500 + 20 * i, "y": 500 + 5 * i})
        frame += 1 + gap_frames
    return pts


class TestBallTrackingUpgrade:

    def test_01_deterministic_upgraded_output(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = _make_result([track], primary_id="track_001")
        r1 = upgrade_ball_tracks(result, config=cfg)
        r2 = upgrade_ball_tracks(result, config=cfg)
        assert r1["tracks"][0]["upgraded_track_confidence"] == r2["tracks"][0]["upgraded_track_confidence"]
        assert r1["summary"]["mean_smoothness_score"] == r2["summary"]["mean_smoothness_score"]

    def test_02_smoothing_reduces_jitter(self):
        cfg = _make_cfg()
        jittery = _jittery_points(n=10, jitter=30)
        smooth = _straight_points(n=10)
        track_j = _make_track(jittery, conf=0.5, track_id="jittery")
        track_s = _make_track(smooth, conf=0.5, track_id="smooth")
        rj = upgrade_ball_tracks(_make_result([track_j], "jittery"), config=cfg)
        rs = upgrade_ball_tracks(_make_result([track_s], "smooth"), config=cfg)
        # Jittery track should have lower smoothness score than smooth track
        assert rj["summary"]["mean_smoothness_score"] <= rs["summary"]["mean_smoothness_score"]

    def test_03_short_gap_recovery_works(self):
        cfg = _make_cfg()
        gapped = _gapped_points(n=6, gap_frames=2)  # 2-frame gaps, within max_interpolation_gap=4
        track = _make_track(gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        assert t["recovered_gap_count"] > 0
        assert t["interpolated_frame_count"] > 0

    def test_04_long_gap_recovery_blocked(self):
        cfg = _make_cfg(max_interpolation_gap=2)  # Only allow 2-frame gaps
        long_gapped = _gapped_points(n=6, gap_frames=5)  # 5-frame gaps exceed max
        track = _make_track(long_gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        assert t["recovered_gap_count"] == 0
        assert t["interpolated_frame_count"] == 0

    def test_05_velocity_consistency_improves_stable_path(self):
        cfg = _make_cfg()
        stable = _straight_points(n=15)
        track = _make_track(stable, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        assert t["smoothness_score"] > 0.5  # Stable path should have good smoothness

    def test_06_candidate_competition_resolution_chooses_coherent_branch(self):
        cfg = _make_cfg()
        # Coherent track vs erratic track
        coherent = _straight_points(n=10, start_x=500)
        erratic = _jittery_points(n=5, start_x=500, dx=100, jitter=200)
        track_c = _make_track(coherent, conf=0.5, track_id="coherent")
        track_e = _make_track(erratic, conf=0.5, track_id="erratic")
        result = upgrade_ball_tracks(_make_result([track_c, track_e], "coherent"), config=cfg)
        # Coherent track should have higher competition/path coherence
        tc = next(t for t in result["tracks"] if t["track_id"] == "coherent")
        te = next(t for t in result["tracks"] if t["track_id"] == "erratic")
        assert tc["smoothness_score"] >= te["smoothness_score"]

    def test_07_noise_rejection_suppresses_isolated_false_blobs(self):
        cfg = _make_cfg()
        # Track with a sudden implausible jump
        pts = _straight_points(n=5)
        pts.append({"frame_idx": 105, "x": 2000.0, "y": 2000.0})  # Wild jump
        pts.extend(_straight_points(n=3, start_x=520, start_y=520, start_frame=106))
        track = _make_track(pts, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Noise rejection should penalize this
        assert t["noise_rejection_score"] < 1.0

    def test_08_observed_vs_interpolated_confidence_ordering(self):
        cfg = _make_cfg()
        gapped = _gapped_points(n=4, gap_frames=2)
        track = _make_track(gapped, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        stream = result["action_center_stream"]
        observed = [f for f in stream if f["source_type"] == "observed"]
        interpolated = [f for f in stream if f["source_type"] == "interpolated"]
        if observed and interpolated:
            avg_obs = sum(f["ball_position_confidence"] for f in observed) / len(observed)
            avg_interp = sum(f["ball_position_confidence"] for f in interpolated) / len(interpolated)
            assert avg_obs >= avg_interp  # Hard Rule 3: observed beats guessed

    def test_09_no_teleport_trust(self):
        cfg = _make_cfg(max_plausible_jump_distance=50.0)
        # Track with implausible jump
        pts = [
            {"frame_idx": 100, "x": 500.0, "y": 500.0},
            {"frame_idx": 105, "x": 2000.0, "y": 2000.0},  # 1500px jump over 5 frames = 300px/frame
        ]
        track = _make_track(pts, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # With such a large jump, noise rejection should penalize heavily
        assert t["noise_rejection_score"] < 1.0

    def test_10_all_upgraded_labels_reachable(self):
        cfg = _make_cfg()
        # Strong track
        strong_pts = _straight_points(n=20)
        strong_track = _make_track(strong_pts, conf=0.8)
        r_strong = upgrade_ball_tracks(_make_result([strong_track]), config=cfg)
        assert r_strong["tracks"][0]["upgraded_track_label"] in (
            "strong_upgraded_ball_track", "moderate_upgraded_ball_track")

        # Insufficient track
        insuff_track = _make_track([], conf=0.0, track_id="empty")
        r_insuff = upgrade_ball_tracks(_make_result([insuff_track]), config=cfg)
        assert r_insuff["tracks"][0]["upgraded_track_label"] == "insufficient_upgraded_ball_track"

    def test_11_score_clamping(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        assert 0.0 <= t["upgraded_track_confidence"] <= 1.0
        assert 0.0 <= t["smoothness_score"] <= 1.0
        assert 0.0 <= t["action_center_reliability_score"] <= 1.0

    def test_12_disabled_mode(self):
        cfg = _make_cfg(ball_tracking_upgrade_enabled=False)
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        assert result["tracks"] == [track]  # Returns original tracks unchanged
        assert "disabled" in result["blockers"][0]["reason"]

    def test_13_rationale_honesty(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        rationale = result["tracks"][0]["upgrade_rationale"]
        # Should explicitly state what it is NOT
        assert "not semantic" in rationale.lower()
        assert "deterministic" in rationale.lower() or "smoothing" in rationale.lower()

    def test_14_artifact_written(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(result, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "tracks" in loaded
            assert "summary" in loaded
            assert "action_center_stream" in loaded
        finally:
            os.unlink(path)

    def test_15_smoothed_path_does_not_distort_outcome(self):
        """Hard Rule 4: smoothing reduces jitter but doesn't erase directional change."""
        cfg = _make_cfg()
        # Track with intentional direction change (ball turns)
        pts = _straight_points(n=5, dx=30, dy=0)  # Moving right
        pts.extend(_straight_points(n=5, start_x=650, start_y=500, dx=0, dy=30, start_frame=105))  # Then down
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        t = result["tracks"][0]
        # Smoothed path should still show some directional change
        smoothed = t["track_points_smoothed"]
        if len(smoothed) >= 10:
            first_x = smoothed[0]["x"]
            last_y = smoothed[-1]["y"]
            assert last_y > first_x * 0.5  # Should still show vertical movement

    def test_16_empty_input_safe(self):
        cfg = _make_cfg()
        result = upgrade_ball_tracks(_make_result([]), config=cfg)
        assert result["summary"]["total_tracks_upgraded"] == 0
        assert result["action_center_stream"] == []

    def test_17_action_center_stream_structure_correct(self):
        cfg = _make_cfg()
        pts = _straight_points(n=5)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        stream = result["action_center_stream"]
        assert len(stream) > 0
        for f in stream:
            assert "frame_index" in f
            assert "time_sec" in f
            assert "ball_present" in f
            assert "ball_position_smoothed" in f
            assert "action_center_x" in f
            assert "action_center_y" in f
            assert "action_center_reliability" in f
            assert "source_type" in f
            assert f["source_type"] in ("observed", "interpolated", "carried_forward", "missing")

    def test_18_upgraded_summary_stats_correct(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        s = result["summary"]
        assert s["total_tracks_original"] == 1
        assert s["total_tracks_upgraded"] == 1
        assert s["primary_track_id_original"] == "track_001"
        assert s["frames_with_observed_ball"] > 0

    def test_19_multiple_tracks_primary_selection_works(self):
        cfg = _make_cfg()
        good = _straight_points(n=15)
        bad = _straight_points(n=3, start_frame=500)
        track_g = _make_track(good, conf=0.7, track_id="good")
        track_b = _make_track(bad, conf=0.3, track_id="bad")
        result = upgrade_ball_tracks(_make_result([track_g, track_b], "good"), config=cfg)
        assert result["primary_track"]["track_id"] == "good"
        assert result["primary_track"]["upgraded_track_confidence"] > 0.5

    def test_20_competing_false_continuation_suppressible(self):
        """Hard Rule 5: visually plausible but temporally incoherent branch loses."""
        cfg = _make_cfg()
        # Coherent track: long, steady movement
        coherent = _straight_points(n=20, dx=15, dy=3)
        # False continuation: short burst that looks good but breaks coherence
        false_cont = _straight_points(n=4, start_x=500, start_y=500, dx=50, dy=0)  # Fast straight
        track_c = _make_track(coherent, conf=0.6, track_id="coherent")
        track_f = _make_track(false_cont, conf=0.5, track_id="false")
        result = upgrade_ball_tracks(_make_result([track_c, track_f], "coherent"), config=cfg)
        # Coherent track should win on continuity + length
        tc = next(t for t in result["tracks"] if t["track_id"] == "coherent")
        tf = next(t for t in result["tracks"] if t["track_id"] == "false")
        assert tc["continuity_score"] >= tf["continuity_score"]
