import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from football_pipeline.action_tightening import (
    build_action_tightening_report,
    generate_action_sub_windows,
    tighten_goal_action_window,
)
from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_action_tightening_report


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


def _broad_goal_action():
    return {
        "change_index": 0,
        "variant_rank": 1,
        "window_type": "pre_change_attack",
        "start_time": 112.0,
        "end_time": 154.0,
        "rank_score": 0.695,
    }


def _audio_signal(t: float, zscore: float):
    return type("AudioSignalStub", (), {"t": t, "zscore": zscore})()


def test_sub_window_generation():
    cfg = PipelineConfig(
        action_tightening_window_sizes=[8.0, 12.0],
        action_tightening_step_seconds=4.0,
        action_tightening_max_final_clip_length=12.0,
    )
    sub_windows = generate_action_sub_windows(_broad_goal_action(), config=cfg)
    assert sub_windows
    assert all(window["window_duration_seconds"] <= 12.0 for window in sub_windows)
    assert all(112.0 <= window["start_time"] < window["end_time"] <= 154.0 for window in sub_windows)


def test_deterministic_scoring_and_shorter_selection():
    cfg = PipelineConfig(
        action_tightening_window_sizes=[8.0, 10.0, 12.0],
        action_tightening_step_seconds=2.0,
        action_tightening_max_final_clip_length=12.0,
    )
    overrides = {
        (128.0, 136.0): {"score": 0.95, "density": 0.48, "active_transitions": 8, "sampled_transitions": 16},
        (126.0, 136.0): {"score": 0.90, "density": 0.45, "active_transitions": 9, "sampled_transitions": 20},
    }
    result1 = tighten_goal_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        broad_goal_action_candidate=_broad_goal_action(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.4), _audio_signal(134.0, 2.8)],
        shot_change_overrides=overrides,
    )
    result2 = tighten_goal_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        broad_goal_action_candidate=_broad_goal_action(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.4), _audio_signal(134.0, 2.8)],
        shot_change_overrides=overrides,
    )
    top1 = result1["tightened_goal_action_candidate"]
    top2 = result2["tightened_goal_action_candidate"]
    assert top1 == top2
    assert top1 is not None
    assert top1["window_duration_seconds"] < 42.0


def test_report_writing():
    cfg = PipelineConfig(
        action_tightening_window_sizes=[8.0, 10.0, 12.0],
        action_tightening_step_seconds=2.0,
        action_tightening_max_final_clip_length=12.0,
    )
    result = tighten_goal_action_window(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        broad_goal_action_candidate=_broad_goal_action(),
        config=cfg,
        audio_signals=[_audio_signal(132.0, 2.4), _audio_signal(134.0, 2.8)],
        shot_change_overrides={(128.0, 136.0): {"score": 0.95, "density": 0.48, "active_transitions": 8, "sampled_transitions": 16}},
    )
    report = build_action_tightening_report(
        video_path="input/Sporting.mp4",
        confirmed_score_change=_change(),
        broad_goal_action_candidate=_broad_goal_action(),
        tightening_result=result,
        config=cfg,
    )
    out_dir = Path("temp_batch16_action_tightening")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "action_tightening_report.json"
    write_action_tightening_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["file_used"] == "input/Sporting.mp4"
    assert saved["broad_goal_action_candidate"] is not None
    assert saved["tightened_goal_action_candidate"] is not None
    assert saved["why_it_won"]


if __name__ == "__main__":
    test_sub_window_generation()
    test_deterministic_scoring_and_shorter_selection()
    test_report_writing()
    print("PASS: test_batch16_action_tightening")
