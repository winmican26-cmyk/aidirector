import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from football_pipeline.config import PipelineConfig
from football_pipeline.goal_windows import (
    build_goal_candidate_report,
    generate_goal_candidate_windows,
)
from football_pipeline.io import write_goal_candidate_report


def _sample_change(**overrides):
    base = {
        "previous_score": "0-0",
        "new_score": "1-0",
        "detected_at": 132.0,
        "confirmed_at": 151.0,
        "confidence_score": 0.84,
        "confidence_bucket": "review",
        "transition_type": "strong",
        "anchor_search_window_start": 112.0,
        "anchor_search_window_end": 151.0,
        "notes": ["structural discontinuity detected (jump-cut)"],
    }
    base.update(overrides)
    return base


def test_candidate_window_generation():
    cfg = PipelineConfig(
        goal_candidate_pre_window_seconds=20.0,
        goal_candidate_post_window_seconds=12.0,
        goal_candidate_tight_window_seconds=8.0,
        goal_candidate_variants_per_change=3,
    )
    windows = generate_goal_candidate_windows(
        [_sample_change()],
        video_duration=300.0,
        config=cfg,
    )

    assert len(windows) == 3
    assert [window.window_type for window in windows] == [
        "pre_change_attack",
        "tight_goal_window",
        "post_change_reaction",
    ]
    assert windows[0].start_time == 112.0
    assert windows[0].end_time == 154.0
    assert windows[1].start_time == 124.0
    assert windows[2].end_time == 163.0


def test_edge_clamping_near_video_bounds():
    cfg = PipelineConfig(
        goal_candidate_pre_window_seconds=20.0,
        goal_candidate_post_window_seconds=15.0,
        goal_candidate_tight_window_seconds=10.0,
        goal_candidate_variants_per_change=3,
    )
    windows = generate_goal_candidate_windows(
        [
            _sample_change(detected_at=5.0, confirmed_at=9.0),
            _sample_change(previous_score="1-0", new_score="2-0", detected_at=96.0, confirmed_at=99.0),
        ],
        video_duration=100.0,
        config=cfg,
    )

    assert min(window.start_time for window in windows) == 0.0
    assert max(window.end_time for window in windows) == 100.0


def test_multiple_window_variants_per_score_change():
    cfg = PipelineConfig(goal_candidate_variants_per_change=2)
    windows = generate_goal_candidate_windows(
        [_sample_change(), _sample_change(previous_score="1-0", new_score="2-0", detected_at=240.0, confirmed_at=252.0)],
        video_duration=400.0,
        config=cfg,
    )

    assert len(windows) == 4
    assert all(window.window_type != "post_change_reaction" for window in windows)
    assert {window.change_index for window in windows} == {0, 1}


def test_report_writing(tmp_path: Path):
    cfg = PipelineConfig(goal_candidate_variants_per_change=3)
    change = _sample_change()
    windows = generate_goal_candidate_windows([change], video_duration=300.0, config=cfg)
    report = build_goal_candidate_report(
        video_path="input/Sporting.mp4",
        backend_name="tesseract",
        roi=[38, 40, 418, 85],
        segmentation_template="left_mid_right",
        confirmed_score_changes=[change],
        candidate_windows=windows,
        config=cfg,
    )

    report_path = tmp_path / "debug" / "goal_candidate_report.json"
    write_goal_candidate_report(report_path, report)

    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["file_used"] == "input/Sporting.mp4"
    assert saved["backend_used"] == "tesseract"
    assert saved["segmentation_template_used"] == "left_mid_right"
    assert len(saved["confirmed_score_changes_used"]) == 1
    assert len(saved["candidate_windows_generated"]) == 3
    assert saved["blocker"] is None


if __name__ == "__main__":
    test_candidate_window_generation()
    test_edge_clamping_near_video_bounds()
    test_multiple_window_variants_per_score_change()
    temp_dir = Path("temp_batch13_goal_candidate_test")
    temp_dir.mkdir(parents=True, exist_ok=True)
    test_report_writing(temp_dir)

    print("PASS: test_batch13_goal_candidate_windows")
