import json
import shutil
from pathlib import Path

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


def test_cross_asset_summary_writing_and_ordering() -> None:
    root = Path("temp_batch28_cross_asset")
    if root.exists():
        shutil.rmtree(root)
    job_dir = root / "job"
    job_dir.mkdir(parents=True, exist_ok=True)

    asset_a = root / "Sporting.mp4"
    asset_b = root / "SecondMatch.mp4"
    asset_a.write_bytes(b"fake")
    asset_b.write_bytes(b"fake")
    fake_report = root / "fake_report.json"
    fake_report.write_text(json.dumps({"confirmed_score_changes": [{"new_score": "1-0"}]}), encoding="utf-8")

    cfg = PipelineConfig(
        validation_asset_list=[str(asset_a), str(asset_b)],
        asset_comparison_mode="ordered_list",
        continue_on_asset_failure=True,
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    class FakeIntake:
        def __init__(self, path: Path) -> None:
            self.file_path = path
            self.file_exists = True
            self.usable_for_broadcast = True
            self.classification = "real_match_candidate"
            self.rejection_reason = None

        def to_dict(self) -> dict:
            return {
                "file_path": str(self.file_path),
                "file_exists": True,
                "usable_for_broadcast": True,
                "classification": "real_match_candidate",
                "rejection_reason": None,
            }

    orchestrator._find_artifact_score_change_report = lambda asset_path: fake_report  # type: ignore[method-assign]
    orchestrator._run_multi_event_match_render = lambda **kwargs: {  # type: ignore[method-assign]
        "confirmed_score_changes_found": [{"new_score": "1-0"}],
        "processed_events": [
            {
                "outputs_generated": [{"product_type": "localized_action_clip"}],
            }
        ],
        "summary_blocker": None,
    }

    from football_pipeline import orchestrator as orchestrator_module
    original_inspect = orchestrator_module.inspect_video
    try:
        orchestrator_module.inspect_video = lambda asset_path: FakeIntake(Path(asset_path))  # type: ignore[assignment]
        summary = orchestrator._run_cross_asset_validation(job_dir=job_dir)
    finally:
        orchestrator_module.inspect_video = original_inspect  # type: ignore[assignment]

    assert [item["asset_index"] for item in summary["asset_results"]] == [0, 1]
    assert summary["assets_tested"] == [str(asset_a), str(asset_b)]
    assert (job_dir / "cross_asset_validation_summary.json").exists()


def test_missing_second_asset_is_explicit() -> None:
    root = Path("temp_batch28_cross_asset_missing")
    if root.exists():
        shutil.rmtree(root)
    job_dir = root / "job"
    job_dir.mkdir(parents=True, exist_ok=True)

    sporting = root / "Sporting.mp4"
    sporting.write_bytes(b"fake")
    missing = root / "MissingSecond.mp4"
    fake_report = root / "fake_report.json"
    fake_report.write_text(json.dumps({"confirmed_score_changes": [{"new_score": "1-0"}]}), encoding="utf-8")

    cfg = PipelineConfig(
        validation_asset_list=[str(sporting), str(missing)],
        continue_on_asset_failure=True,
    )
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)

    class FakeIntake:
        def __init__(self, path: Path, exists: bool) -> None:
            self.file_path = path
            self.file_exists = exists
            self.usable_for_broadcast = exists
            self.classification = "real_match_candidate" if exists else "missing"
            self.rejection_reason = None if exists else f"File not found: {path}"

        def to_dict(self) -> dict:
            return {
                "file_path": str(self.file_path),
                "file_exists": self.file_exists,
                "usable_for_broadcast": self.usable_for_broadcast,
                "classification": self.classification,
                "rejection_reason": self.rejection_reason,
            }

    from football_pipeline import orchestrator as orchestrator_module
    original_inspect = orchestrator_module.inspect_video
    original_find = orchestrator._find_artifact_score_change_report
    original_run = orchestrator._run_multi_event_match_render
    try:
        orchestrator_module.inspect_video = lambda asset_path: FakeIntake(Path(asset_path), Path(asset_path).exists())  # type: ignore[assignment]
        orchestrator._find_artifact_score_change_report = lambda asset_path: fake_report if Path(asset_path).exists() else None  # type: ignore[method-assign]
        orchestrator._run_multi_event_match_render = lambda **kwargs: {  # type: ignore[method-assign]
            "confirmed_score_changes_found": [{"new_score": "1-0"}],
            "processed_events": [],
            "summary_blocker": "Only one confirmed score-change event was available on this Sporting asset.",
        }
        summary = orchestrator._run_cross_asset_validation(job_dir=job_dir)
    finally:
        orchestrator_module.inspect_video = original_inspect  # type: ignore[assignment]
        orchestrator._find_artifact_score_change_report = original_find  # type: ignore[method-assign]
        orchestrator._run_multi_event_match_render = original_run  # type: ignore[method-assign]

    assert summary["asset_results"][1]["blocker"].startswith("asset_missing:")
    saved = json.loads((job_dir / "cross_asset_validation_summary.json").read_text(encoding="utf-8"))
    assert saved["asset_results"][1]["asset_path"] == str(missing)


if __name__ == "__main__":
    test_cross_asset_summary_writing_and_ordering()
    test_missing_second_asset_is_explicit()
    print("PASS: test_batch28_cross_asset_validation")
