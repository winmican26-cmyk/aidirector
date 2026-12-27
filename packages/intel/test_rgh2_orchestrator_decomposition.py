from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.orchestrator import FootballPipelineOrchestrator


TEST_TMP_ROOT = Path(__file__).parent / ".tmp_test" / "rgh2_orchestrator"


class DummyStageResult:
    def __init__(self, stage_name: str, status: str = "completed", truth_source: str = "real", **extras):
        self.stage_name = stage_name
        self.status = status
        self.truth_source = truth_source
        self.warnings = extras.get("warnings", [])
        self.blockers = extras.get("blockers", [])
        self.artifacts = extras.get("artifacts", {})
        self.packaged_events = extras.get("packaged_events", [])
        self.review_entries = extras.get("review_entries", [])
        self.output_files = extras.get("output_files", [])
        self.rendered_clip_count = extras.get("rendered_clip_count", 0)
        self.publish_ready_count = extras.get("publish_ready_count", 0)
        self.distribution_entries = extras.get("distribution_entries", [])

    def to_dict(self):
        return {
            "stage_name": self.stage_name,
            "status": self.status,
            "truth_source": self.truth_source,
            "warnings": self.warnings,
            "blockers": self.blockers,
            "artifacts": self.artifacts,
        }


@pytest.fixture
def workspace_tmp_dir() -> Path:
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TEST_TMP_ROOT / f"case_{uuid.uuid4().hex[:10]}"
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def test_orchestrator_decomposition_runs_stages_in_order(workspace_tmp_dir: Path, monkeypatch):
    cfg = PipelineConfig(workspace_dir=workspace_tmp_dir, orchestrator_decomposition_enabled=True)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    source = workspace_tmp_dir / "input.mp4"
    source.write_bytes(b"video")
    calls: list[str] = []

    monkeypatch.setattr("football_pipeline.orchestrator.probe_video", lambda *_: (12.0, 30.0, 1920, 1080))

    class CandidateModule:
        @staticmethod
        def run_candidate_pipeline(*args, **kwargs):
            calls.append("candidate")
            return DummyStageResult(
                "candidate",
                packaged_events=[{"candidate_key": "cand_1", "event_type_label": "likely_shot_like_action"}],
                artifacts={
                    "event_typing_summary": {"events": []},
                    "highlight_packaging_summary": {"events": []},
                    "event_generation_truth": {"truth_source": "real"},
                },
            )

    class ReviewModule:
        @staticmethod
        def run_review_pipeline(*args, **kwargs):
            calls.append("review")
            return DummyStageResult("review")

    class RenderModule:
        @staticmethod
        def run_render_pipeline(*args, **kwargs):
            calls.append("render")
            return DummyStageResult(
                "render",
                output_files=[str(workspace_tmp_dir / "clip.mp4")],
                rendered_clip_count=1,
                artifacts={"render_exec_result": {"summary": {"total_render_attempts": 1, "render_succeeded_count": 1}}},
            )

    class PublishingModule:
        @staticmethod
        def run_publishing_pipeline(*args, **kwargs):
            calls.append("publishing")
            return DummyStageResult("publishing", publish_ready_count=1)

    class DistributionModule:
        @staticmethod
        def run_distribution_pipeline(*args, **kwargs):
            calls.append("distribution")
            return DummyStageResult("distribution")

    modules = {
        "candidate_pipeline": CandidateModule,
        "review_pipeline": ReviewModule,
        "render_pipeline": RenderModule,
        "publishing_pipeline": PublishingModule,
        "distribution_pipeline": DistributionModule,
    }
    monkeypatch.setattr("football_pipeline.orchestrator._load_stage_module", lambda name: modules[name])

    result = orchestrator.run_full_pipeline(source, job_id="job_demo")
    assert result["status"] == "complete"
    assert calls == ["candidate", "review", "render", "publishing", "distribution"]


def test_orchestrator_stops_when_candidate_stage_blocks(workspace_tmp_dir: Path, monkeypatch):
    cfg = PipelineConfig(workspace_dir=workspace_tmp_dir, orchestrator_decomposition_enabled=True)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    source = workspace_tmp_dir / "input.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr("football_pipeline.orchestrator.probe_video", lambda *_: (12.0, 30.0, 1920, 1080))

    class CandidateModule:
        @staticmethod
        def run_candidate_pipeline(*args, **kwargs):
            return DummyStageResult("candidate", status="blocked", blockers=["no_packaged_events_created"])

    monkeypatch.setattr("football_pipeline.orchestrator._load_stage_module", lambda name: CandidateModule)
    result = orchestrator.run_full_pipeline(source, job_id="job_demo")
    assert result["status"] == "failed"
    assert "no_packaged_events_created" in result["blockers"]


def test_orchestrator_writes_stage_contract_artifacts(workspace_tmp_dir: Path, monkeypatch):
    cfg = PipelineConfig(workspace_dir=workspace_tmp_dir, orchestrator_decomposition_enabled=True)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    source = workspace_tmp_dir / "input.mp4"
    source.write_bytes(b"video")
    monkeypatch.setattr("football_pipeline.orchestrator.probe_video", lambda *_: (12.0, 30.0, 1920, 1080))

    class SimpleModule:
        @staticmethod
        def run_candidate_pipeline(*args, **kwargs):
            return DummyStageResult(
                "candidate",
                packaged_events=[{"candidate_key": "cand_1", "event_type_label": "likely_shot_like_action"}],
                artifacts={"event_typing_summary": {}, "highlight_packaging_summary": {}},
            )

        @staticmethod
        def run_review_pipeline(*args, **kwargs):
            return DummyStageResult("review")

        @staticmethod
        def run_render_pipeline(*args, **kwargs):
            return DummyStageResult(
                "render",
                output_files=[str(workspace_tmp_dir / "clip.mp4")],
                rendered_clip_count=1,
                artifacts={"render_exec_result": {"summary": {"total_render_attempts": 1, "render_succeeded_count": 1}}},
            )

        @staticmethod
        def run_publishing_pipeline(*args, **kwargs):
            return DummyStageResult("publishing", publish_ready_count=1)

        @staticmethod
        def run_distribution_pipeline(*args, **kwargs):
            return DummyStageResult("distribution")

    mapping = {
        "candidate_pipeline": SimpleModule,
        "review_pipeline": SimpleModule,
        "render_pipeline": SimpleModule,
        "publishing_pipeline": SimpleModule,
        "distribution_pipeline": SimpleModule,
    }
    monkeypatch.setattr("football_pipeline.orchestrator._load_stage_module", lambda name: mapping[name])
    result = orchestrator.run_full_pipeline(source, job_id="job_demo")
    job_dir = Path(result["job_dir"])
    assert (job_dir / "stage_contract_summary.json").exists()
    assert (job_dir / "orchestrator_stage_trace.json").exists()


def test_orchestrator_handles_missing_source_video(workspace_tmp_dir: Path):
    cfg = PipelineConfig(workspace_dir=workspace_tmp_dir, orchestrator_decomposition_enabled=True)
    orchestrator = FootballPipelineOrchestrator(cfg=cfg)
    result = orchestrator.run_full_pipeline(workspace_tmp_dir / "missing.mp4", job_id="job_demo")
    assert result["status"] == "failed"
    assert result["blockers"] == ["source_video_not_found"]
