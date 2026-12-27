from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.job_recovery import recover_interrupted_jobs
from football_pipeline.job_store import JobStore


TEST_TMP_ROOT = Path(__file__).parent / ".tmp_test" / "rgh3_job_recovery"


@pytest.fixture
def store() -> JobStore:
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    case_dir = TEST_TMP_ROOT / f"case_{uuid.uuid4().hex[:10]}"
    case_dir.mkdir(parents=True, exist_ok=True)
    try:
        yield JobStore(case_dir / "jobs.sqlite3")
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


def test_running_jobs_marked_interrupted_on_recovery(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    summary = recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert summary["interrupted_count"] == 1
    assert store.get_job("job_1").status == "recoverable_interrupted"


def test_non_running_jobs_not_marked_interrupted(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    summary = recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert summary["interrupted_count"] == 0
    assert store.get_job("job_1").status == "queued"


def test_recovery_can_be_disabled(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    summary = recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=False)
    assert summary["interrupted_count"] == 0
    assert store.get_job("job_1").status == "running"


def test_interrupted_job_visibility_persists(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert store.list_jobs()[0].status == "recoverable_interrupted"


def test_recovery_preserves_source_file_path(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="workspace/uploads/job_1.mp4")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert store.get_job("job_1").source_file_path.endswith("job_1.mp4")


def test_recovery_preserves_artifact_index(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.append_artifact_index("job_1", pipeline_summary_path="workspace/job_1/pipeline_summary.json")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert "pipeline_summary_path" in store.get_job("job_1").artifact_index


def test_recovery_sets_error_code(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert store.get_job("job_1").last_error_code == "job_interrupted_on_restart"


def test_recovery_does_not_fake_completion(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert store.get_job("job_1").status != "completed"


def test_recovery_handles_multiple_running_jobs(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.create_job(job_id="job_2", source_file_path="b.mp4")
    store.update_job("job_1", status="running")
    store.update_job("job_2", status="running")
    summary = recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert summary["interrupted_count"] == 2


def test_interrupted_job_can_be_retried_after_recovery(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    retried = store.retry_job("job_1", reason="manual")
    assert retried.status == "queued"


def test_stage_checkpoints_survive_recovery(store: JobStore):
    from football_pipeline.job_state_machine import StageCheckpoint

    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.upsert_stage_checkpoint("job_1", StageCheckpoint(stage_name="candidate", stage_status="completed"))
    store.update_job("job_1", status="running")
    recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert len(store.list_stage_checkpoints("job_1")) == 1


def test_recovery_summary_lists_ids(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    summary = recover_interrupted_jobs(store, mark_running_jobs_interrupted_on_startup=True)
    assert summary["interrupted_job_ids"] == ["job_1"]
