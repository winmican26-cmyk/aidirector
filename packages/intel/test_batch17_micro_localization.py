import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_micro_localization_report
from football_pipeline.micro_localization import (
    build_micro_localization_report,
    generate_micro_windows,
    localize_micro_action_window,
)


def _change():
    return {
        "previous_score": "0-0",
        "new_score": "1-0",
        "previous_start_time": 120.0,
        "previous_end_time": 123.0,
        "new_start_time": 132.0,
        "new_end_time": 151.0,
        "detected_at": 132.0,
        "confirmed_at": 151.0,
    }


def _tightened():
    return {
        "start_time": 128.0,
        "end_time": 144.0,
        "window_duration_seconds": 16.0,
    }


def _audio_signal(t: float, zscore: float):
    return type("AudioSignalStub", (), {"t": t, "zscore": zscore})()


def test_micro_window_generation():
    cfg = PipelineConfig(
        micro_window_sizes=[4.0, 6.0, 8.0],
        micro_window_step_seconds=1.0,
        micro_localization_preferred_max_clip_length=8.0,
    )
    windows = generate_micro_windows(_tightened(), config=cfg)
    assert windows
    assert all(128.0 <= w["start_time"] < w["end_time"] <= 144.0 for w in windows)
    assert all(w["window_duration_seconds"] <= 8.0 for w in windows)


def test_deterministic_localized_winner_selection():
    cfg = PipelineConfig(
        micro_window_sizes=[4.0, 5.0, 6.0, 7.0, 8.0],
        micro_window_step_seconds=1.0,
        micro_localization_preferred_max_clip_length=8.0,
    )
    overrides = {
        (130.0, 136.0): {"score": 1.0, "density": 0.6, "active_transitions": 6, "sampled_transitions": 10},
        (129.0, 135.0): {"score": 0.92, "density": 0.55, "active_transitions": 5, "sampled_transitions": 9},
    }
    result1 = localize_micro_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        tightened_goal_action_candidate=_tightened(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.8), _audio_signal(133.0, 2.6)],
        shot_change_overrides=overrides,
    )
    result2 = localize_micro_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        tightened_goal_action_candidate=_tightened(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.8), _audio_signal(133.0, 2.6)],
        shot_change_overrides=overrides,
    )
    top1 = result1["localized_micro_action_candidate"]
    top2 = result2["localized_micro_action_candidate"]
    assert top1 == top2
    assert top1 is not None
    assert top1["window_duration_seconds"] < 16.0


def test_report_writing():
    cfg = PipelineConfig(
        micro_window_sizes=[4.0, 5.0, 6.0],
        micro_window_step_seconds=1.0,
        micro_localization_preferred_max_clip_length=8.0,
    )
    result = localize_micro_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        tightened_goal_action_candidate=_tightened(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.8), _audio_signal(133.0, 2.6)],
        shot_change_overrides={(130.0, 136.0): {"score": 1.0, "density": 0.6, "active_transitions": 6, "sampled_transitions": 10}},
    )
    report = build_micro_localization_report(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        tightened_goal_action_candidate=_tightened(),
        localization_result=result,
        config=cfg,
    )
    out_dir = Path("temp_batch17_micro_localization")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "micro_localization_report.json"
    write_micro_localization_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["file_used"] == "input/Sporting.mp4"
    assert saved["tightened_action_window_used"] is not None
    assert saved["localized_micro_action_candidate"] is not None
    assert saved["why_it_won"]


if __name__ == "__main__":
    test_micro_window_generation()
    test_deterministic_localized_winner_selection()
    test_report_writing()
    print("PASS: test_batch17_micro_localization")
