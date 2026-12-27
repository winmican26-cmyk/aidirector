import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_match_render_summary, write_non_goal_event_summary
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
        non_goal_audio_weight=0.3,
        non_goal_motion_weight=0.2,
        non_goal_shot_change_weight=0.2,
        non_goal_replay_like_support_weight=0.15,
        non_goal_scoreboard_non_change_weight=0.15,
    )


def _audio_signals():
    return [
        type("Signal", (), {"t": 4.0, "zscore": 0.2})(),
        type("Signal", (), {"t": 8.0, "zscore": 2.1})(),
        type("Signal", (), {"t": 20.0, "zscore": 1.8})(),
    ]


def _visual_overrides():
    return {
        (0.0, 8.0): {
            "audio_peak_score": 0.95,
            "audio_peak_zscore": 2.1,
            "shot_change_score": 0.46,
            "shot_change_density": 0.5,
            "motion_spike_score": 0.62,
            "motion_intensity": 6.8,
            "replay_like_support_score": 1.0,
        },
        (10.0, 18.0): {
            "audio_peak_score": 0.82,
            "audio_peak_zscore": 1.8,
            "shot_change_score": 0.9,
            "shot_change_density": 0.46,
            "motion_spike_score": 0.78,
            "motion_intensity": 5.7,
            "replay_like_support_score": 0.18,
        },
    }


def test_non_goal_candidate_generation_and_label_split() -> None:
    summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=18.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=_visual_overrides(),
    )
    assert len(summary["candidate_events_found"]) >= 1
    assert summary["candidate_events_found"][0]["event_type"] in {"save_candidate", "near_miss_candidate"}
    assert summary["candidate_events_found"][0]["label_rationale"]


def test_no_score_change_gating() -> None:
    summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[{"detected_at": 14.0, "confirmed_at": 15.0, "previous_score": "0-0", "new_score": "1-0"}],
        config=_cfg(),
        duration_sec=30.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=_visual_overrides(),
    )
    assert summary["candidate_events_found"] == []


def test_duplicate_suppression_and_deterministic_ordering() -> None:
    summary = detect_non_goal_events(
        video_path="input/Sporting.mp4",
        asset_path="input/Sporting.mp4",
        confirmed_score_changes=[],
        config=_cfg(),
        duration_sec=18.0,
        audio_signals=_audio_signals(),
        visual_signal_overrides=_visual_overrides(),
    )
    starts = [item["start_time"] for item in summary["candidate_events_found"]]
    assert starts == sorted(starts)
    assert starts == [0.0] or starts == [5.0] or starts == [10.0]


def test_summary_writing() -> None:
    root = Path("temp_batch38_non_goal_summary")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    payload = {
        "asset_used": "input/Sporting.mp4",
        "candidate_events_found": [{"event_type": "save_candidate"}],
    }
    write_non_goal_event_summary(root / "non_goal_event_summary.json", payload)
    saved = json.loads((root / "non_goal_event_summary.json").read_text(encoding="utf-8"))
    assert saved["candidate_events_found"][0]["event_type"] == "save_candidate"


def test_orchestrator_summary_integration() -> None:
    root = Path("temp_batch38_orchestrator")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    match_summary_path = root / "asset_000" / "match_render_summary.json"
    match_summary_path.parent.mkdir(parents=True, exist_ok=True)
    write_match_render_summary(
        match_summary_path,
        {
            "processed_events": [
                {
                    "event_index": 0,
                    "confidence_tier": "high_confidence",
                    "outputs_generated": [],
                    "event_evidence_card": {"trust_class": "trusted_baseline"},
                }
            ]
        },
    )
    non_goal_payload = {
        "candidate_events_found": [
            {
                "event_type": "save_candidate",
                "event_evidence_card": {"trust_class": "non_goal_candidate"},
            }
        ]
    }
    write_non_goal_event_summary(root / "non_goal_event_summary.json", non_goal_payload)

    orchestrator = FootballPipelineOrchestrator(PipelineConfig())
    cards_summary = orchestrator._summarize_event_evidence_cards(
        job_dir=root,
        cross_asset_summary={
            "assets_tested": ["input/Sporting.mp4"],
            "asset_results": [
                {
                    "asset_path": "input/Sporting.mp4",
                    "match_render_summary_path": str(match_summary_path),
                }
            ],
        },
        review_decision_summary={"review_decisions": []},
        non_goal_event_summary=non_goal_payload,
    )
    assert any(card["trust_class"] == "non_goal_candidate" for card in cards_summary["event_evidence_cards"])


if __name__ == "__main__":
    test_non_goal_candidate_generation_and_label_split()
    test_no_score_change_gating()
    test_duplicate_suppression_and_deterministic_ordering()
    test_summary_writing()
    test_orchestrator_summary_integration()
    print("PASS: test_batch38_non_goal_events")
