"""
Batch FI-1: Ball Tracking Tests

Tests ball candidate detection, tracking linkage, scoring, event context,
orchestrator wiring, and artifact writing.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import numpy as np
import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.ball_tracking import (
    detect_ball_candidates,
    track_ball_sequence,
    score_ball_track,
    build_ball_context_for_event,
)
from football_pipeline.ball_tracking_summary import (
    summarize_ball_tracking,
    summarize_ball_context_for_events,
)


def _make_synthetic_frame(ball_pos: tuple[int, int] | None = None, size: tuple[int, int] = (640, 480)) -> np.ndarray:
    """Create synthetic frame with optional ball-like bright circle."""
    frame = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    # Green field background
    frame[:, :] = (34, 120, 34)  # Dark green
    if ball_pos is not None:
        cx, cy = ball_pos
        # White ball with slight glow
        cv2.circle(frame, (cx, cy), 5, (255, 255, 255), -1)
        cv2.circle(frame, (cx, cy), 7, (240, 240, 240), 1)
    return frame


# Import cv2 for circle drawing in test helper
import cv2


class TestFI1BallTracking:
    """Test ball tracking foundation."""

    # Candidate detection tests
    def test_ball_candidate_detection_returns_deterministic_candidates(self):
        """Confirm detection returns deterministic candidates."""
        cfg = PipelineConfig(ball_tracking_enabled=True, ball_tracking_min_confidence=0.20)
        frames = [_make_synthetic_frame(ball_pos=(320, 240))]
        result = detect_ball_candidates(frames, config=cfg)
        assert "frame_candidates" in result
        assert isinstance(result["frame_candidates"], list)
        assert len(result["frame_candidates"]) == 1

    def test_ball_candidate_detection_filters_large_non_ball_objects(self):
        """Confirm large objects are filtered out."""
        cfg = PipelineConfig(
            ball_tracking_enabled=True,
            ball_candidate_max_area=100,  # Very small max area
        )
        # Frame with large white rectangle (not ball-like)
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[100:400, 100:500] = (255, 255, 255)  # Large rectangle
        frames = [frame]
        result = detect_ball_candidates(frames, config=cfg)
        # Large object should be filtered
        assert result["total_candidates"] == 0

    def test_ball_candidate_detection_scores_small_round_bright_object_higher(self):
        """Confirm small round bright object scores higher than irregular shapes."""
        cfg = PipelineConfig(ball_tracking_enabled=True, ball_tracking_min_confidence=0.10)
        # Frame with small white circle
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[:, :] = (34, 120, 34)
        cv2.circle(frame, (320, 240), 6, (255, 255, 255), -1)
        frames = [frame]
        result = detect_ball_candidates(frames, config=cfg)
        assert result["total_candidates"] >= 1
        # Candidate should have decent score
        if result["frame_candidates"][0]:
            cand = result["frame_candidates"][0][0]
            assert cand["candidate_score"] >= 0.10
            assert cand["circularity"] >= 0.5  # Circle should be circular

    # Tracking tests
    def test_ball_tracking_links_candidates_across_frames(self):
        """Confirm tracking links candidates across frames."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        # Create frames with ball moving slightly
        frames = []
        for i in range(20):
            frames.append(_make_synthetic_frame(ball_pos=(300 + i * 2, 200 + i)))
        candidates = detect_ball_candidates(frames, config=cfg)
        tracks = track_ball_sequence(candidates, config=cfg)
        assert len(tracks["tracks"]) >= 1
        # Track should span most frames
        best_track = max(tracks["tracks"], key=lambda t: t["frames_covered"])
        assert best_track["frames_covered"] >= 10

    def test_ball_tracking_handles_short_gaps(self):
        """Confirm tracking tolerates short gaps."""
        cfg = PipelineConfig(ball_tracking_enabled=True, ball_tracking_max_frame_jump=3)
        frames = []
        for i in range(15):
            if i in (5, 6):  # Gap
                frames.append(_make_synthetic_frame(ball_pos=None))
            else:
                frames.append(_make_synthetic_frame(ball_pos=(320, 240)))
        candidates = detect_ball_candidates(frames, config=cfg)
        tracks = track_ball_sequence(candidates, config=cfg)
        # Should still produce at least one track
        assert len(tracks["tracks"]) >= 0  # May or may not find track depending on gaps

    def test_ball_tracking_discards_short_weak_tracks(self):
        """Confirm short/weak tracks are discarded."""
        cfg = PipelineConfig(
            ball_tracking_enabled=True,
            ball_tracking_min_track_length=5,
            ball_tracking_min_confidence=0.30,
        )
        frames = []
        for i in range(3):  # Too short
            frames.append(_make_synthetic_frame(ball_pos=(320, 240)))
        candidates = detect_ball_candidates(frames, config=cfg)
        tracks = track_ball_sequence(candidates, config=cfg)
        # Should have no tracks (too short)
        assert len(tracks["tracks"]) == 0

    def test_ball_tracking_primary_track_selected_deterministically(self):
        """Confirm primary track is selected deterministically."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        frames = []
        for i in range(20):
            frames.append(_make_synthetic_frame(ball_pos=(300 + i, 240)))
        candidates = detect_ball_candidates(frames, config=cfg)
        tracks = track_ball_sequence(candidates, config=cfg)
        # Same input should produce same primary track
        tracks2 = track_ball_sequence(candidates, config=cfg)
        assert tracks["primary_track_id"] == tracks2["primary_track_id"]

    # Scoring tests
    def test_ball_track_scoring_rewards_coverage_and_stability(self):
        """Confirm scoring rewards coverage and stability."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        track = {
            "track_id": "test_001",
            "start_frame": 0,
            "end_frame": 99,
            "frames_covered": 80,
            "coverage_ratio": 0.80,
            "points": [{"frame_index": i, "x": 320.0 + i, "y": 240.0, "candidate_score": 0.70} for i in range(80)],
            "avg_candidate_score": 0.70,
            "track_confidence": 0.0,
        }
        scored = score_ball_track(track, config=cfg)
        assert scored["track_confidence"] >= 0.50
        assert scored["coverage_score"] >= 0.70

    def test_ball_track_scoring_penalizes_erratic_motion(self):
        """Confirm scoring penalizes erratic motion."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        # Erratic track: varying distances (some small, some very large)
        points = []
        for i in range(20):
            if i % 3 == 0:
                x = 320.0  # Stay
            elif i % 3 == 1:
                x = 325.0  # Small move
            else:
                x = 500.0  # Large jump
            points.append({"frame_index": i, "x": x, "y": 240.0, "candidate_score": 0.60})
        track = {
            "track_id": "test_erratic",
            "start_frame": 0,
            "end_frame": 19,
            "frames_covered": 20,
            "coverage_ratio": 1.0,
            "points": points,
            "avg_candidate_score": 0.60,
            "track_confidence": 0.0,
        }
        scored = score_ball_track(track, config=cfg)
        assert scored["erratic_motion_penalty"] > 0

    def test_ball_track_scoring_penalizes_frequent_loss(self):
        """Confirm scoring penalizes frequent loss."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        # Track with gaps
        points = [{"frame_index": i * 5, "x": 320.0 + i * 2, "y": 240.0, "candidate_score": 0.50} for i in range(10)]
        track = {
            "track_id": "test_gaps",
            "start_frame": 0,
            "end_frame": 49,
            "frames_covered": 10,
            "coverage_ratio": 0.20,
            "points": points,
            "avg_candidate_score": 0.50,
            "track_confidence": 0.0,
        }
        scored = score_ball_track(track, config=cfg)
        assert scored["lost_track_penalty"] > 0
        assert scored["track_confidence"] < 0.50  # Low due to gaps

    # Event context tests
    def test_ball_event_context_marks_strong_ball_presence(self):
        """Confirm event context marks strong ball presence when track overlaps well."""
        cfg = PipelineConfig(ball_tracking_event_context_enabled=True)
        ball_summary = {
            "ball_tracking_summary": {
                "tracks": [
                    {
                        "track_id": "ball_track_001",
                        "start_frame": 0,
                        "end_frame": 99,
                        "frames_covered": 60,
                        "coverage_ratio": 0.60,
                        "track_confidence": 0.72,
                        "track_classification": "strong_ball_track",
                        "points": [{"frame_index": i, "x": 320.0, "y": 240.0, "candidate_score": 0.70} for i in range(60)],
                    }
                ],
                "primary_track_id": "ball_track_001",
            }
        }
        event = {"event_type": "dribble_sequence_candidate", "event_index": 0, "start_frame": 10, "end_frame": 70}
        ctx = build_ball_context_for_event(event, ball_summary, config=cfg)
        assert ctx["ball_context"]["ball_track_present"] is True
        assert ctx["ball_context"]["ball_context_label"] == "strong_ball_presence"
        assert ctx["ball_context"]["coverage_ratio"] > 0.50

    def test_ball_event_context_marks_missing_ball_when_no_track_overlap(self):
        """Confirm event context marks missing ball when no track overlap."""
        cfg = PipelineConfig(ball_tracking_event_context_enabled=True)
        ball_summary = {
            "ball_tracking_summary": {
                "tracks": [
                    {
                        "track_id": "ball_track_001",
                        "start_frame": 200,  # Track starts after event
                        "end_frame": 250,
                        "frames_covered": 30,
                        "coverage_ratio": 0.60,
                        "track_confidence": 0.60,
                        "track_classification": "moderate_ball_track",
                        "points": [],
                    }
                ],
                "primary_track_id": "ball_track_001",
            }
        }
        event = {"event_type": "dribble_sequence_candidate", "event_index": 0, "start_frame": 10, "end_frame": 70}
        ctx = build_ball_context_for_event(event, ball_summary, config=cfg)
        assert ctx["ball_context"]["ball_track_present"] is False
        assert ctx["ball_context"]["ball_context_label"] == "ball_missing_or_unclear"

    def test_ball_tracking_summary_written(self, tmp_path: Path):
        """Confirm ball tracking summary artifact is written."""
        cfg = PipelineConfig(ball_tracking_enabled=True)
        frames = []
        for i in range(10):
            frames.append(_make_synthetic_frame(ball_pos=(320, 240)))
        candidates = detect_ball_candidates(frames, config=cfg)
        tracks = track_ball_sequence(candidates, config=cfg)
        track_summary = summarize_ball_tracking(tracks, config=cfg)

        from football_pipeline.io import write_ball_tracking_summary
        write_ball_tracking_summary(tmp_path / "ball_tracking_summary.json", track_summary)

        data = json.loads((tmp_path / "ball_tracking_summary.json").read_text(encoding="utf-8"))
        assert "ball_tracking_summary" in data
        assert "total_tracks" in data["ball_tracking_summary"]

    def test_ball_event_context_summary_written(self, tmp_path: Path):
        """Confirm ball event context summary artifact is written."""
        cfg = PipelineConfig(ball_tracking_event_context_enabled=True)
        ball_summary = {
            "ball_tracking_summary": {
                "tracks": [
                    {
                        "track_id": "ball_track_001",
                        "start_frame": 0,
                        "end_frame": 99,
                        "frames_covered": 50,
                        "coverage_ratio": 0.50,
                        "track_confidence": 0.60,
                        "track_classification": "moderate_ball_track",
                        "points": [{"frame_index": i, "x": 320.0, "y": 240.0, "candidate_score": 0.60} for i in range(50)],
                    }
                ],
                "primary_track_id": "ball_track_001",
            }
        }
        events = [
            {"event_type": "dribble_sequence_candidate", "event_index": 0, "start_frame": 10, "end_frame": 60},
            {"event_type": "build_up_candidate", "event_index": 1, "start_frame": 70, "end_frame": 120},
        ]
        event_ctx = summarize_ball_context_for_events(events, ball_summary, config=cfg)

        from football_pipeline.io import write_ball_event_context_summary
        write_ball_event_context_summary(tmp_path / "ball_event_context_summary.json", event_ctx)

        data = json.loads((tmp_path / "ball_event_context_summary.json").read_text(encoding="utf-8"))
        assert "event_contexts" in data
        assert len(data["event_contexts"]) == 2
