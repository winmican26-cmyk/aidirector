import json
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_replay_clustering_report
from football_pipeline.replay_clustering import (
    build_replay_clustering_report,
    cluster_replay_like_windows,
    generate_replay_candidate_windows,
)


def test_replay_candidate_generation() -> None:
    cfg = PipelineConfig(
        replay_clustering_window_sizes=[6.0, 8.0],
        replay_clustering_step_seconds=2.0,
    )
    broad = {"start_time": 130.0, "end_time": 150.0}
    windows = generate_replay_candidate_windows(broad, config=cfg)
    assert windows
    assert all(130.0 <= window["start_time"] < window["end_time"] <= 150.0 for window in windows)


def test_deterministic_replay_scoring_and_report() -> None:
    cfg = PipelineConfig(
        replay_clustering_window_sizes=[6.0, 8.0],
        replay_clustering_step_seconds=1.0,
        replay_clustering_shot_change_burst_threshold=0.40,
        replay_clustering_min_score=0.40,
        replay_clustering_delay_target_seconds=4.0,
    )
    broad = {"change_index": 0, "start_time": 130.0, "end_time": 150.0}
    celebration = {"start_time": 140.0, "end_time": 148.0}
    aftermath = {"start_time": 144.0, "end_time": 150.0}
    change = {"confirmed_at": 140.0}
    shot_change_overrides = {
        (144.0, 150.0): {"score": 1.0, "density": 0.8, "active_transitions": 5, "sampled_transitions": 6},
        (142.0, 148.0): {"score": 0.9, "density": 0.6, "active_transitions": 4, "sampled_transitions": 6},
        (140.0, 146.0): {"score": 0.4, "density": 0.2, "active_transitions": 2, "sampled_transitions": 6},
    }
    result1 = cluster_replay_like_windows(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        celebration_clip=celebration,
        aftermath_or_replay_clip=aftermath,
        config=cfg,
        shot_change_overrides=shot_change_overrides,
    )
    result2 = cluster_replay_like_windows(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        celebration_clip=celebration,
        aftermath_or_replay_clip=aftermath,
        config=cfg,
        shot_change_overrides=shot_change_overrides,
    )
    top1 = result1["replay_like_candidate"]
    top2 = result2["replay_like_candidate"]
    assert top1 is not None
    assert top1["start_time"] == top2["start_time"]
    report = build_replay_clustering_report(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        celebration_clip=celebration,
        aftermath_or_replay_clip=aftermath,
        clustering_result=result1,
        config=cfg,
    )
    out_dir = Path("temp_batch20_replay_clustering")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "replay_clustering_report.json"
    write_replay_clustering_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["replay_like_candidate"] is not None


def test_no_candidate_handling() -> None:
    cfg = PipelineConfig(
        replay_clustering_window_sizes=[6.0],
        replay_clustering_step_seconds=1.0,
        replay_clustering_min_score=0.95,
    )
    result = cluster_replay_like_windows(
        video_path="input/Sporting.mp4",
        confirmed_score_change={"confirmed_at": 140.0},
        broad_reaction_clip={"start_time": 130.0, "end_time": 138.0},
        celebration_clip=None,
        aftermath_or_replay_clip=None,
        config=cfg,
        shot_change_overrides={(130.0, 136.0): {"score": 0.2, "density": 0.1, "active_transitions": 1, "sampled_transitions": 6}},
    )
    assert result["replay_like_candidate"] is None
    assert result["blocker"]


if __name__ == "__main__":
    test_replay_candidate_generation()
    test_deterministic_replay_scoring_and_report()
    test_no_candidate_handling()
    print("PASS: test_batch20_replay_clustering")
