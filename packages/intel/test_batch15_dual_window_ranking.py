import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent))

from football_pipeline.config import PipelineConfig
from football_pipeline.io import write_goal_window_ranking_report
from football_pipeline.window_ranking import build_goal_window_ranking_report, rank_goal_candidate_windows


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
        "confidence_score": 0.84,
        "confidence_bucket": "review",
        "transition_type": "strong",
        "anchor_search_window_start": 112.0,
        "anchor_search_window_end": 151.0,
        "notes": ["structural discontinuity detected (jump-cut)"],
    }


def _windows():
    return [
        {
            "change_index": 0,
            "variant_rank": 1,
            "window_type": "pre_change_attack",
            "start_time": 112.0,
            "end_time": 154.0,
            "source_previous_score": "0-0",
            "source_new_score": "1-0",
            "rationale": "attack",
        },
        {
            "change_index": 0,
            "variant_rank": 2,
            "window_type": "tight_goal_window",
            "start_time": 124.0,
            "end_time": 155.0,
            "source_previous_score": "0-0",
            "source_new_score": "1-0",
            "rationale": "tight",
        },
        {
            "change_index": 0,
            "variant_rank": 3,
            "window_type": "post_change_reaction",
            "start_time": 130.0,
            "end_time": 163.0,
            "source_previous_score": "0-0",
            "source_new_score": "1-0",
            "rationale": "reaction",
        },
    ]


def _audio_signal(t: float, zscore: float):
    return type("AudioSignalStub", (), {"t": t, "zscore": zscore})()


def test_separate_ranking_intents_produce_different_winners():
    cfg = PipelineConfig()
    ranking = rank_goal_candidate_windows(
        video_path="input/Sporting.mp4",
        confirmed_score_changes=[_change()],
        candidate_windows=_windows(),
        config=cfg,
        audio_signals=[_audio_signal(149.0, 2.5), _audio_signal(160.0, 2.2)],
        shot_change_overrides={
            (0, 1): {"score": 0.95, "density": 0.48, "active_transitions": 10, "sampled_transitions": 21},
            (0, 2): {"score": 0.90, "density": 0.45, "active_transitions": 9, "sampled_transitions": 20},
            (0, 3): {"score": 0.55, "density": 0.28, "active_transitions": 6, "sampled_transitions": 21},
        },
    )

    assert ranking["top_goal_action_candidate"] is not None
    assert ranking["top_reaction_candidate"] is not None
    assert ranking["goal_action"]["ranking_intent"] == "goal_action"
    assert ranking["reaction"]["ranking_intent"] == "reaction"
    assert ranking["top_goal_action_candidate"]["window_type"] != ranking["top_reaction_candidate"]["window_type"]


def test_deterministic_ordering_per_intent():
    cfg = PipelineConfig()
    kwargs = {
        "video_path": "input/Sporting.mp4",
        "confirmed_score_changes": [_change()],
        "candidate_windows": _windows(),
        "config": cfg,
        "audio_signals": [_audio_signal(149.0, 2.2)],
        "shot_change_overrides": {
            (0, 1): {"score": 0.7, "density": 0.35, "active_transitions": 7, "sampled_transitions": 20},
            (0, 2): {"score": 0.8, "density": 0.4, "active_transitions": 8, "sampled_transitions": 20},
            (0, 3): {"score": 0.4, "density": 0.2, "active_transitions": 4, "sampled_transitions": 20},
        },
    }
    ranking1 = rank_goal_candidate_windows(**kwargs)
    ranking2 = rank_goal_candidate_windows(**kwargs)

    assert ranking1["goal_action"]["ranked_order"] == ranking2["goal_action"]["ranked_order"]
    assert ranking1["reaction"]["ranked_order"] == ranking2["reaction"]["ranked_order"]


def test_report_writing():
    cfg = PipelineConfig()
    goal_candidate_report = {
        "summary": {"confirmed_score_change_count": 1, "candidate_window_count": 3},
        "candidate_windows_generated": _windows(),
    }
    ranking = rank_goal_candidate_windows(
        video_path="input/Sporting.mp4",
        confirmed_score_changes=[_change()],
        candidate_windows=_windows(),
        config=cfg,
        audio_signals=[_audio_signal(149.0, 2.5), _audio_signal(160.0, 2.0)],
        shot_change_overrides={
            (0, 1): {"score": 0.95, "density": 0.48, "active_transitions": 10, "sampled_transitions": 21},
            (0, 2): {"score": 0.90, "density": 0.45, "active_transitions": 9, "sampled_transitions": 20},
            (0, 3): {"score": 0.55, "density": 0.28, "active_transitions": 6, "sampled_transitions": 21},
        },
    )
    report = build_goal_window_ranking_report(
        video_path="input/Sporting.mp4",
        confirmed_score_changes=[_change()],
        goal_candidate_report=goal_candidate_report,
        ranking_result=ranking,
        config=cfg,
    )
    out_dir = Path("temp_batch15_dual_window_ranking")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "goal_window_ranking_report.json"
    write_goal_window_ranking_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["goal_action"]["ranking_intent"] == "goal_action"
    assert saved["reaction"]["ranking_intent"] == "reaction"
    assert saved["top_goal_action_candidate"] is not None
    assert saved["top_reaction_candidate"] is not None
    assert saved["explanation_for_difference"]


if __name__ == "__main__":
    test_separate_ranking_intents_produce_different_winners()
    test_deterministic_ordering_per_intent()
    test_report_writing()
    print("PASS: test_batch15_dual_window_ranking")
