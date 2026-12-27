import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_non_goal_event_summary
from football_pipeline.non_goal_events import detect_non_goal_events
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def _cfg() -> PipelineConfig:
    return PipelineConfig(
        enable_non_goal_event_detection=True,
        non_goal_audio_spike_threshold=0.7,
        non_goal_motion_spike_threshold=5.0,
        non_goal_shot_change_threshold=0.45,
        non_goal_aftermath_no_score_change_window=12.0,
        non_goal_candidate_min_score=0.5,
        max_non_goal_events_to_return=4,
        non_goal_duplicate_suppression_gap=10.0,
        non_goal_label_ambiguity_threshold=0.08,
        non_goal_label_min_margin=0.05,
        non_goal_ambiguous_label_behavior="keep_higher_score",
    )


def _audio_signals():
    return [
        type("Signal", (), {"t": 6.0, "zscore": 1.4})(),
        type("Signal", (), {"t": 8.0, "zscore": 2.1})(),
        type("Signal", (), {"t": 20.0, "zscore": 1.8})(),
        type("Signal", (), {"t": 22.0, "zscore": 0.9})(),
    ]


def _visual_overrides():
    return {
        (0.0, 8.0): {
            "audio_peak_score": 0.95,
            "audio_peak_zscore": 2.1,
            "shot_change_score": 0.46,
            "shot_change_density": 0.48,
            "motion_spike_score": 0.62,
            "motion_intensity": 6.4,
            "replay_like_support_score": 1.0,
        },
        (10.0, 18.0): {
            "audio_peak_score": 0.86,
            "audio_peak_zscore": 1.8,
            "shot_change_score": 0.89,
            "shot_change_density": 0.57,
            "motion_spike_score": 0.78,
            "motion_intensity": 6.9,
            "replay_like_support_score": 0.22,
        },
    }


def test_deterministic_label_split_and_rationale() -> None:
    save_summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides={
            (0.0, 8.0): {
                "audio_peak_score": 0.82,
                "audio_peak_zscore": 1.7,
                "shot_change_score": 0.46,
                "shot_change_density": 0.28,
                "motion_spike_score": 0.55,
                "motion_intensity": 5.8,
                "replay_like_support_score": 1.0,
            }
        },
    )
    near_miss_summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides={
            (0.0, 8.0): {
                "audio_peak_score": 0.95,
                "audio_peak_zscore": 2.1,
                "shot_change_score": 0.9,
                "shot_change_density": 0.57,
                "motion_spike_score": 0.78,
                "motion_intensity": 6.9,
                "replay_like_support_score": 0.18,
            }
        },
    )
    assert save_summary["candidate_events_found"][0]["event_type"] == "save_candidate"
    assert near_miss_summary["candidate_events_found"][0]["event_type"] == "near_miss_candidate"
    assert save_summary["candidate_events_found"][0]["label_rationale"]
    assert near_miss_summary["candidate_events_found"][0]["label_rationale"]
    rerun = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides={
            (0.0, 8.0): {
                "audio_peak_score": 0.82,
                "audio_peak_zscore": 1.7,
                "shot_change_score": 0.46,
                "shot_change_density": 0.28,
                "motion_spike_score": 0.55,
                "motion_intensity": 5.8,
                "replay_like_support_score": 1.0,
            }
        },
    )
    assert rerun["candidate_events_found"][0]["event_type"] == "save_candidate"


def test_ambiguity_handling_is_explicit() -> None:
    cfg = PipelineConfig(
        **{
            **_cfg().__dict__,
            "non_goal_label_ambiguity_threshold": 0.12,
            "non_goal_label_min_margin": 0.1,
        }
    )
    summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=cfg,
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides={
            (0.0, 8.0): {
                "audio_peak_score": 0.88,
                "audio_peak_zscore": 1.9,
                "shot_change_score": 0.76,
                "shot_change_density": 0.48,
                "motion_spike_score": 0.7,
                "motion_intensity": 6.2,
                "replay_like_support_score": 0.75,
            }
        },
    )
    candidate = summary["candidate_events_found"][0]
    assert candidate["label_margin"] < cfg.non_goal_label_ambiguity_threshold
    assert candidate["label_ambiguous"] is True
    assert candidate["blocker"] in {"non_goal_label_is_ambiguous", "non_goal_label_margin_is_weak"}


def test_summary_writing_and_render_summary_fields() -> None:
    root = Path("temp_batch42_non_goal_split")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    event_summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=18.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=_visual_overrides(),
    )
    write_non_goal_event_summary(root / "non_goal_event_summary.json", event_summary)
    saved = json.loads((root / "non_goal_event_summary.json").read_text(encoding="utf-8"))
    assert saved["candidate_events_found"][0]["label_rationale"]
    assert "label_margin" in saved["candidate_events_found"][0]

    orchestrator = FootballPipelineOrchestrator(_cfg())
    render_summary = orchestrator._run_non_goal_render_summary(
        job_dir=root,
        cross_asset_summary={"assets_tested": ["input/Sporting.mp4"]},
        non_goal_event_summary={
            "asset_summaries": [
                {
                    "asset_used": "input/Sporting.mp4",
                    "candidate_events_found": event_summary["candidate_events_found"][:2],
                    "blockers": [],
                }
            ]
        },
    )
    assert render_summary["candidates_considered"][0]["label_rationale"]
    assert "label_margin" in render_summary["ranking_order"][0]


if __name__ == "__main__":
    test_deterministic_label_split_and_rationale()
    test_ambiguity_handling_is_explicit()
    test_summary_writing_and_render_summary_fields()
    print("PASS: test_batch42_non_goal_label_split")
