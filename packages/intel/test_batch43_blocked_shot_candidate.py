import json
import shutil
from pathlib import Path

from football_pipeline.caption_copy import generate_caption_candidates, select_caption_copy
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
        non_goal_label_ambiguity_threshold=0.08,
        non_goal_label_min_margin=0.05,
        non_goal_ambiguous_label_behavior="keep_higher_score",
        blocked_shot_candidate_min_render_threshold=0.75,
    )


def _audio_signals():
    return [
        type("Signal", (), {"t": 2.0, "zscore": 1.2})(),
        type("Signal", (), {"t": 4.0, "zscore": 1.8})(),
        type("Signal", (), {"t": 6.0, "zscore": 0.9})(),
    ]


def test_three_class_assignment_and_caption_templates() -> None:
    cfg = _cfg()
    blocked_summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=cfg,
        duration_sec=8.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides={
            (0.0, 8.0): {
                "audio_peak_score": 0.84,
                "audio_peak_zscore": 1.8,
                "shot_change_score": 0.84,
                "shot_change_density": 0.52,
                "motion_spike_score": 0.68,
                "motion_intensity": 6.0,
                "replay_like_support_score": 0.5,
            }
        },
    )
    save_summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=cfg,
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
        config=cfg,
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

    assert blocked_summary["candidate_events_found"][0]["event_type"] == "blocked_shot_candidate"
    assert save_summary["candidate_events_found"][0]["event_type"] == "save_candidate"
    assert near_miss_summary["candidate_events_found"][0]["event_type"] == "near_miss_candidate"
    assert "blocked_shot_candidate_score" in blocked_summary["candidate_events_found"][0]["label_scores"]

    clip_product = {"product_type": "blocked_shot_candidate_clip", "file_used": "input/Sporting.mp4"}
    candidates = generate_caption_candidates(clip_product, config=cfg)
    selected = select_caption_copy(
        clip_product,
        config=cfg,
        render_options={"caption_preset": "white_green_white", "clip_length_bias": "balanced"},
    )
    assert any("BLOCK" in " ".join(item["lines"]) for item in candidates)
    assert selected["selected_template_id"] in {
        "blocked_shot_stands_tall",
        "blocked_shot_denied",
        "blocked_shot_crowded_out",
    }


def test_three_class_ambiguity_and_summary_writing() -> None:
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
                "audio_peak_score": 0.86,
                "audio_peak_zscore": 1.8,
                "shot_change_score": 0.78,
                "shot_change_density": 0.50,
                "motion_spike_score": 0.7,
                "motion_intensity": 6.2,
                "replay_like_support_score": 0.58,
            }
        },
    )
    candidate = summary["candidate_events_found"][0]
    assert candidate["label_margin"] < cfg.non_goal_label_ambiguity_threshold
    assert candidate["label_ambiguous"] is True
    assert candidate["blocker"] in {"non_goal_label_is_ambiguous", "non_goal_label_margin_is_weak"}

    root = Path("temp_batch43_blocked_shot")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    write_non_goal_event_summary(root / "non_goal_event_summary.json", summary)
    saved = json.loads((root / "non_goal_event_summary.json").read_text(encoding="utf-8"))
    assert saved["candidate_events_found"][0]["assigned_label"] == saved["candidate_events_found"][0]["event_type"]
    assert "blocked_shot_candidate_score" in saved["candidate_events_found"][0]["label_scores"]

    orchestrator = FootballPipelineOrchestrator(_cfg())
    render_summary = orchestrator._run_non_goal_render_summary(
        job_dir=root,
        cross_asset_summary={"assets_tested": ["input/Sporting.mp4"]},
        non_goal_event_summary={
            "asset_summaries": [
                {
                    "asset_used": "input/Sporting.mp4",
                    "candidate_events_found": summary["candidate_events_found"],
                    "blockers": [],
                }
            ]
        },
    )
    assert render_summary["candidates_considered"][0]["label_rationale"]
    assert "label_margin" in render_summary["ranking_order"][0]


if __name__ == "__main__":
    test_three_class_assignment_and_caption_templates()
    test_three_class_ambiguity_and_summary_writing()
    print("PASS: test_batch43_blocked_shot_candidate")
