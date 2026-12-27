import json
from pathlib import Path

import football_pipeline.orchestrator as orchestrator_module
from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator
from football_pipeline.reaction_refinement import (
    build_reaction_refinement_report,
    generate_reaction_sub_windows,
    refine_reaction_products,
)
from football_pipeline.io import write_reaction_refinement_report


def test_reaction_sub_window_generation() -> None:
    cfg = PipelineConfig(
        reaction_refinement_window_sizes=[6.0, 8.0],
        reaction_refinement_step_seconds=2.0,
        reaction_refinement_max_clip_length=10.0,
    )
    broad = {"start_time": 130.0, "end_time": 145.0}
    windows = generate_reaction_sub_windows(broad, config=cfg)
    assert windows
    assert all(130.0 <= window["start_time"] < window["end_time"] <= 145.0 for window in windows)
    assert all(window["window_duration_seconds"] <= 10.0 for window in windows)


def test_deterministic_reaction_refinement_and_report() -> None:
    cfg = PipelineConfig(
        reaction_refinement_window_sizes=[6.0, 8.0],
        reaction_refinement_step_seconds=1.0,
        reaction_refinement_max_clip_length=10.0,
        reaction_refinement_aftermath_target_seconds=5.0,
    )
    broad = {
        "change_index": 0,
        "start_time": 130.0,
        "end_time": 145.0,
        "duration_seconds": 15.0,
        "product_type": "reaction_clip",
    }
    change = {"previous_score": "0-0", "new_score": "1-0", "confirmed_at": 134.0}
    shot_change_overrides = {
        (130.0, 136.0): {"score": 0.6, "density": 0.3, "active_transitions": 2, "sampled_transitions": 6},
        (131.0, 137.0): {"score": 0.7, "density": 0.35, "active_transitions": 3, "sampled_transitions": 6},
        (136.0, 142.0): {"score": 0.9, "density": 0.45, "active_transitions": 4, "sampled_transitions": 6},
        (137.0, 143.0): {"score": 1.0, "density": 0.5, "active_transitions": 5, "sampled_transitions": 6},
    }
    audio_signals = []
    result1 = refine_reaction_products(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        config=cfg,
        audio_signals=audio_signals,
        shot_change_overrides=shot_change_overrides,
    )
    result2 = refine_reaction_products(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        config=cfg,
        audio_signals=audio_signals,
        shot_change_overrides=shot_change_overrides,
    )
    celebration1 = result1["celebration_clip_candidate"]
    celebration2 = result2["celebration_clip_candidate"]
    aftermath1 = result1["aftermath_or_replay_clip_candidate"]
    aftermath2 = result2["aftermath_or_replay_clip_candidate"]
    assert celebration1["start_time"] == celebration2["start_time"]
    assert aftermath1["start_time"] == aftermath2["start_time"]
    assert celebration1["window_duration_seconds"] < broad["duration_seconds"]
    assert aftermath1["window_duration_seconds"] < broad["duration_seconds"]

    report = build_reaction_refinement_report(
        video_path="input/Sporting.mp4",
        confirmed_score_change=change,
        broad_reaction_clip=broad,
        refinement_result=result1,
        config=cfg,
    )
    out_dir = Path("temp_batch19_reaction_refinement")
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "reaction_refinement_report.json"
    write_reaction_refinement_report(report_path, report)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["celebration_clip_selected"] is not None
    assert saved["aftermath_or_replay_clip_selected"] is not None


def test_reaction_refinement_export_structure() -> None:
    cfg = PipelineConfig()
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    base_dir = Path("temp_batch19_reaction_products")
    debug_dir = base_dir / "debug"
    clips_dir = base_dir / "clips"
    debug_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)

    exported_calls = []

    def fake_export_clip(video_path: str, out_mp4: str, t_start: float, t_end: float) -> None:
        exported_calls.append((video_path, out_mp4, round(t_start, 3), round(t_end, 3)))
        Path(out_mp4).write_bytes(b"fake-mp4")

    original_export = orchestrator_module.export_clip
    original_refine = orchestrator_module.refine_reaction_products
    orchestrator_module.export_clip = fake_export_clip
    orchestrator_module.refine_reaction_products = lambda **kwargs: {
        "broad_reaction_clip": kwargs["broad_reaction_clip"],
        "reaction_sub_windows_evaluated": [
            {
                "start_time": 132.0,
                "end_time": 140.0,
                "window_duration_seconds": 8.0,
                "signal_breakdown": {"post_confirmation_tail_score": 0.6},
                "celebration_score": 0.72,
                "aftermath_or_replay_score": 0.51,
                "celebration_reason": "celebration favored tail coverage and proximity",
                "aftermath_or_replay_reason": "aftermath favored later lag",
            },
            {
                "start_time": 140.0,
                "end_time": 148.0,
                "window_duration_seconds": 8.0,
                "signal_breakdown": {"post_confirmation_tail_score": 0.8},
                "celebration_score": 0.43,
                "aftermath_or_replay_score": 0.79,
                "celebration_reason": "celebration weaker here",
                "aftermath_or_replay_reason": "aftermath favored later lag and tail",
            },
        ],
        "celebration_clip_candidate": {
            "start_time": 132.0,
            "end_time": 140.0,
            "window_duration_seconds": 8.0,
            "signal_breakdown": {"post_confirmation_tail_score": 0.6},
            "celebration_score": 0.72,
            "celebration_reason": "celebration favored tail coverage and proximity",
        },
        "aftermath_or_replay_clip_candidate": {
            "start_time": 140.0,
            "end_time": 148.0,
            "window_duration_seconds": 8.0,
            "signal_breakdown": {"post_confirmation_tail_score": 0.8},
            "aftermath_or_replay_score": 0.79,
            "aftermath_or_replay_reason": "aftermath favored later lag and tail",
        },
        "blocker": None,
    }
    try:
        clip_product_report = {
            "reaction_clip": {
                "product_type": "reaction_clip",
                "change_index": 0,
                "start_time": 130.0,
                "end_time": 161.0,
                "duration_seconds": 31.0,
            }
        }
        report = orchestrator._run_reaction_refinement(
            file_path=Path("input") / "Sporting.mp4",
            job_dir=base_dir,
            debug_dir=debug_dir,
            confirmed_score_changes=[{"previous_score": "0-0", "new_score": "1-0", "confirmed_at": 151.0}],
            clip_product_report=clip_product_report,
        )
    finally:
        orchestrator_module.export_clip = original_export
        orchestrator_module.refine_reaction_products = original_refine

    assert report["celebration_clip_selected"]["product_type"] == "celebration_clip"
    assert report["aftermath_or_replay_clip_selected"]["product_type"] == "aftermath_or_replay_clip"
    assert report["celebration_clip_selected"]["duration_seconds"] == 8.0
    assert report["aftermath_or_replay_clip_selected"]["duration_seconds"] == 8.0
    assert len(exported_calls) == 2
    assert Path(report["celebration_clip_selected"]["exported_path"]).exists()
    assert Path(report["aftermath_or_replay_clip_selected"]["exported_path"]).exists()


if __name__ == "__main__":
    test_reaction_sub_window_generation()
    test_deterministic_reaction_refinement_and_report()
    test_reaction_refinement_export_structure()
    print("PASS: test_batch19_reaction_refinement")
