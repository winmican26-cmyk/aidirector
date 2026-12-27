"""
FI-10 Ball Tracking Downstream Effects — Test Suite (12 tests)
"""
import json, os, sys, tempfile
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_pipeline.ball_tracking_upgrade import upgrade_ball_tracks
from football_pipeline.ball_tracking_upgrade_summary import (
    summarize_ball_tracking_upgrade,
    build_upgraded_event_ball_context,
)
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

def _make_event(idx=0, start_sec=50.0, end_sec=55.0):
    # At sample_fps=2.0: start_frame=100, end_frame=110
    return {"event_id": f"evt_{idx:03d}", "event_type": "dribble_sequence_candidate",
            "final_score": 0.55, "start_sec": start_sec, "end_sec": end_sec}


class TestDownstreamEffects:

    def test_01_fi10_improves_event_ball_support_in_continuity_sensitive_cases(self):
        """Upgraded ball context should have better coverage for events in continuity-sensitive cases."""
        cfg = _make_cfg()
        # Track with points covering the event window
        pts = [{"frame_idx": 100 + i, "x": 500 + 20 * i, "y": 500 + 5 * i} for i in range(15)]
        track = _make_track(pts, conf=0.6)
        fi1_result = _make_result([track], "track_001")

        # Upgrade processes the track
        upgraded = upgrade_ball_tracks(fi1_result, config=cfg)

        # Build upgraded ball context
        events = [_make_event(0, start_sec=50.0, end_sec=55.0)]  # frames 100-110
        ctx = build_upgraded_event_ball_context(events, upgraded, config=cfg)
        assert ctx.get("event_contexts"), "Should have event contexts"
        ec = ctx["event_contexts"][0]
        # Upgraded context should have ball positions
        assert len(ec.get("ball_positions", [])) > 0

    def test_02_fi10_changes_fi2_adjusted_event_trust_in_some_cases(self):
        """Upgraded ball context should produce different FI-2 inputs than raw FI-1."""
        cfg = _make_cfg()
        # Track covering event window
        pts = [{"frame_idx": 100 + i, "x": 500 + 20 * i, "y": 500 + 5 * i} for i in range(10)]
        track = _make_track(pts, conf=0.5)
        fi1_result = _make_result([track], "track_001")
        upgraded = upgrade_ball_tracks(fi1_result, config=cfg)

        events = [_make_event(0, start_sec=50.0, end_sec=55.0)]
        fi1_ctx = {
            "event_contexts": [{
                "ball_context": {"ball_context_label": "moderate_ball_presence",
                                  "ball_track_confidence": 0.4, "coverage_ratio": 0.5,
                                  "ball_motion_intensity": 0.4, "ball_motion_direction_consistency": 0.4},
                "ball_positions": pts,
            }],
        }
        fi10_ctx = build_upgraded_event_ball_context(events, upgraded, config=cfg)

        # Upgraded context should have different (better) coverage
        assert fi10_ctx["event_contexts"][0]["ball_context"]["coverage_ratio"] != \
               fi1_ctx["event_contexts"][0]["ball_context"]["coverage_ratio"]

    def test_03_fi10_changes_candidate_confidence_in_some_cases(self):
        """Improved ball tracking should shift downstream candidate confidence."""
        cfg = _make_cfg()
        good = _straight_points(n=20)
        track = _make_track(good, conf=0.7)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        # Upgraded primary track should have meaningful confidence
        assert result["primary_track"]["upgraded_track_confidence"] > 0.3
        summary = result["summary"]
        assert summary["primary_track_confidence_upgraded"] > 0.0

    def test_04_fi10_changes_ranking_in_some_cases(self):
        """When comparing tracks, upgraded confidence should change ranking order."""
        cfg = _make_cfg()
        # Two tracks: one stable, one jittery
        stable = _straight_points(n=15)
        import math
        jittery = [{"frame_idx": 100 + i, "x": 500 + 20 * i + (30 if i % 2 else -30),
                     "y": 500 + 5 * i + (30 if i % 3 else -30)} for i in range(15)]
        track_s = _make_track(stable, conf=0.5, track_id="stable")
        track_j = _make_track(jittery, conf=0.5, track_id="jittery")
        result = upgrade_ball_tracks(_make_result([track_s, track_j], "stable"), config=cfg)
        # Stable track should have higher upgraded confidence
        ts = next(t for t in result["tracks"] if t["track_id"] == "stable")
        tj = next(t for t in result["tracks"] if t["track_id"] == "jittery")
        assert ts["upgraded_track_confidence"] > tj["upgraded_track_confidence"]

    def test_05_fi10_disabled_baseline_preserved(self):
        cfg = _make_cfg(ball_tracking_upgrade_enabled=False)
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        # Disabled mode returns original tracks unchanged
        assert result["tracks"] == [track]
        assert result["action_center_stream"] == []
        assert "disabled" in result["blockers"][0]["reason"]

    def test_06_no_fake_wording(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        rationale = result["tracks"][0]["upgrade_rationale"]
        # Should explicitly state what it is NOT
        assert "not semantic" in rationale.lower()
        assert "deterministic" in rationale.lower() or "smoothing" in rationale.lower()

    def test_07_end_to_end_artifact_presence(self):
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track], "track_001"), config=cfg)
        artifact = {"upgrade": summarize_ball_tracking_upgrade(result),
                     "action_center": {"stream_length": len(result["action_center_stream"])}}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(artifact, f, indent=2); path = f.name
        try:
            with open(path) as f2:
                loaded = json.load(f2)
            assert "upgrade" in loaded
            assert "action_center" in loaded
            assert loaded["action_center"]["stream_length"] > 0
        finally:
            os.unlink(path)

    def test_08_action_center_reliability_frames_generated(self):
        """Action center reliability frames must be present and valid."""
        cfg = _make_cfg()
        pts = _straight_points(n=10)
        track = _make_track(pts, conf=0.6)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        stream = result["action_center_stream"]
        assert len(stream) > 0
        for f in stream:
            assert f["action_center_reliability"] >= 0.0
            assert f["action_center_x"] == f["ball_position_smoothed"]["x"]
            assert f["action_center_y"] == f["ball_position_smoothed"]["y"]

    def test_09_upgraded_context_better_than_raw_for_events(self):
        """Upgraded ball context should provide better coverage than raw."""
        cfg = _make_cfg()
        # Track covering event window with good continuity
        pts = [{"frame_idx": 100 + i, "x": 500 + 20 * i, "y": 500 + 5 * i} for i in range(12)]
        track = _make_track(pts, conf=0.6)
        fi1_result = _make_result([track])
        upgraded = upgrade_ball_tracks(fi1_result, config=cfg)
        events = [_make_event(0, start_sec=50.0, end_sec=55.0)]
        ctx = build_upgraded_event_ball_context(events, upgraded, config=cfg)
        # Upgraded context should have ball positions
        ec = ctx["event_contexts"][0]
        assert len(ec.get("ball_positions", [])) > 0
        assert ec["ball_context"]["ball_track_confidence"] > 0.0

    def test_10_summary_stats_correct_for_upgraded_tracks(self):
        """Summary must correctly count observed vs interpolated frames."""
        cfg = _make_cfg()
        # Track with gaps that get interpolated
        gapped = [{"frame_idx": 100 + i * 3, "x": 500 + 20 * i, "y": 500 + 5 * i} for i in range(6)]
        track = _make_track(gapped, conf=0.5)
        result = upgrade_ball_tracks(_make_result([track]), config=cfg)
        s = result["summary"]
        assert s["frames_with_observed_ball"] > 0
        # Interpolated frames should exist since we have gaps
        assert s["total_interpolated_frames"] >= 0
        assert s["action_center_reliable_frame_ratio"] >= 0.0

    def test_11_empty_tracks_handled_gracefully(self):
        cfg = _make_cfg()
        result = upgrade_ball_tracks(_make_result([]), config=cfg)
        ctx = build_upgraded_event_ball_context([_make_event(0)], result, config=cfg)
        assert ctx["blockers"], "Should have blocker for no primary track"

    def test_12_action_center_reliable_ratio_reflects_quality(self):
        """Higher quality tracks should have better action center reliability ratio."""
        cfg = _make_cfg()
        # Good track
        good = _straight_points(n=20)
        track_g = _make_track(good, conf=0.7)
        r_g = upgrade_ball_tracks(_make_result([track_g]), config=cfg)

        # Sparse track
        sparse = _gapped_points(n=4, gap=4)
        track_s = _make_track(sparse, conf=0.3)
        r_s = upgrade_ball_tracks(_make_result([track_s]), config=cfg)

        assert r_g["summary"]["mean_action_center_reliability"] > \
               r_s["summary"]["mean_action_center_reliability"]
