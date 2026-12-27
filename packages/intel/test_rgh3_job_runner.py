from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.config import PipelineConfig
from football_pipeline.job_runner import DurableJobRunner
from football_pipeline.job_store import JobStore


TEST_TMP_ROOT = Path(__file__).parent / ".tmp_test" / "rgh3_job_runner"


@pytest.fixture
def runner_env():
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    case_dir = TEST_TMP_ROOT / f"case_{uuid.uuid4().hex[:10]}"
    case_dir.mkdir(parents=True, exist_ok=True)
    store = JobStore(case_dir / "jobs.sqlite3")
    cfg = PipelineConfig(
        workspace_dir=case_dir / "workspace",
        job_store_path=case_dir / "jobs.sqlite3",
        job_poll_interval_sec=0.05,
    )
    cfg.validate()
    yield case_dir, store, cfg
    shutil.rmtree(case_dir, ignore_errors=True)


def test_run_once_picks_queued_job(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    assert runner.run_once() is True


def test_run_once_returns_false_without_work(runner_env):
    _, store, cfg = runner_env
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    assert runner.run_once() is False


def test_runner_persists_completed_status(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").status == "completed"


def test_runner_persists_completed_with_warnings_status(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": ["warn"], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").status == "completed_with_warnings"


def test_runner_persists_failed_status_on_exception(runner_env):
    _, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        raise RuntimeError("boom")

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").status == "failed"


def test_runner_records_last_error_message_on_exception(runner_env):
    _, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        raise RuntimeError("boom")

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").last_error_message == "boom"


def test_runner_persists_stage_checkpoints_from_observer(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        stage_observer("candidate", "running", {"started_at": "t1"})
        stage_observer("candidate", "completed", {"started_at": "t1", "finished_at": "t2", "summary_path": "candidate.json", "truth_source": "real"})
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    checkpoints = store.list_stage_checkpoints("job_1")
    assert any(checkpoint.stage_name == "candidate" for checkpoint in checkpoints)


def test_runner_updates_current_stage_from_observer(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        stage_observer("render", "running", {"started_at": "t1"})
        stage_observer("render", "completed", {"started_at": "t1", "finished_at": "t2"})
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").current_stage == "finished"


def test_runner_updates_truth_state_from_summary(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "product_safe_truth_state": "fully_real", "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").truth_state == "fully_real"


def test_runner_persists_output_files(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": ["clip.mp4"]}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert store.get_job("job_1").output_files == ["clip.mp4"]


def test_runner_writes_trace_file(runner_env):
    case_dir, store, cfg = runner_env

    def executor(source_file_path, *, job_id, stage_observer=None):
        stage_observer("candidate", "completed", {"finished_at": "t2"})
        return {"job_dir": str(case_dir / job_id), "status": "complete", "warnings": [], "output_files": []}

    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=executor)
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    runner.run_once()
    assert (case_dir / "job_1" / "job_execution_trace.json").exists()


def test_retry_job_requeues_failed_job(runner_env):
    _, store, cfg = runner_env
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="failed")
    result = runner.retry_job("job_1", reason="manual")
    assert result["status"] == "queued"


def test_retry_job_requeues_recoverable_interrupted_job(runner_env):
    _, store, cfg = runner_env
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="recoverable_interrupted")
    result = runner.retry_job("job_1", reason="manual")
    assert result["status"] == "queued"


def test_retry_job_rejects_non_retryable_status(runner_env):
    _, store, cfg = runner_env
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="completed")
    with pytest.raises(ValueError):
        runner.retry_job("job_1", reason="manual")


def test_retry_job_respects_retry_limit(runner_env):
    _, store, cfg = runner_env
    cfg.job_retry_limit = 1
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="failed")
    runner.retry_job("job_1", reason="manual")
    store.update_job("job_1", status="running")
    store.update_job("job_1", status="failed")
    with pytest.raises(ValueError):
        runner.retry_job("job_1", reason="manual")


def test_runner_thread_start_and_stop(runner_env):
    _, store, cfg = runner_env
    runner = DurableJobRunner(job_store=store, config=cfg, job_executor=lambda *args, **kwargs: {})
    runner.start()
    runner.stop()
    assert True
