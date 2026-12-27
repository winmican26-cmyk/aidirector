from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from football_pipeline.job_state_machine import StageCheckpoint
from football_pipeline.job_store import JobStore


TEST_TMP_ROOT = Path(__file__).parent / ".tmp_test" / "rgh3_job_store"


@pytest.fixture
def store() -> JobStore:
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    case_dir = TEST_TMP_ROOT / f"case_{uuid.uuid4().hex[:10]}"
    case_dir.mkdir(parents=True, exist_ok=True)
    try:
        yield JobStore(case_dir / "jobs.sqlite3")
    finally:
        shutil.rmtree(case_dir, ignore_errors=True)


def test_create_job_persists_record(store: JobStore):
    job = store.create_job(job_id="job_1", source_file_path="workspace/uploads/job_1.mp4")
    assert job.job_id == "job_1"
    assert store.get_job("job_1") is not None


def test_get_unknown_job_returns_none(store: JobStore):
    assert store.get_job("missing") is None


def test_list_jobs_returns_created_jobs(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.create_job(job_id="job_2", source_file_path="b.mp4")
    assert {job.job_id for job in store.list_jobs()} == {"job_1", "job_2"}


def test_update_job_status_persists(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    updated = store.update_job("job_1", status="running", current_stage="candidate", progress_percent=10)
    assert updated.status == "running"
    assert updated.current_stage == "candidate"
    assert updated.progress_percent == 10


def test_update_job_error_fields_persist(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    updated = store.update_job("job_1", last_error_code="boom", last_error_message="failed badly")
    assert updated.last_error_code == "boom"
    assert updated.last_error_message == "failed badly"


def test_artifact_index_round_trip(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    updated = store.append_artifact_index("job_1", pipeline_summary_path="workspace/job_1/pipeline_summary.json")
    assert updated.artifact_index["pipeline_summary_path"].endswith("pipeline_summary.json")


def test_output_files_round_trip(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    updated = store.update_job("job_1", output_files=["clip_1.mp4", "clip_2.mp4"])
    assert updated.output_files == ["clip_1.mp4", "clip_2.mp4"]


def test_store_survives_reopen(store: JobStore):
    db_path = store.db_path
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    reopened = JobStore(db_path)
    assert reopened.get_job("job_1") is not None


def test_claim_next_queued_job_marks_running(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    claimed = store.claim_next_queued_job()
    assert claimed is not None
    assert claimed.status == "running"


def test_claim_next_queued_job_returns_none_when_empty(store: JobStore):
    assert store.claim_next_queued_job() is None


def test_upsert_stage_checkpoint_persists(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.upsert_stage_checkpoint(
        "job_1",
        StageCheckpoint(stage_name="candidate", stage_status="completed", summary_path="candidate.json"),
    )
    checkpoints = store.list_stage_checkpoints("job_1")
    assert len(checkpoints) == 1
    assert checkpoints[0].summary_path == "candidate.json"


def test_upsert_stage_checkpoint_updates_same_stage(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.upsert_stage_checkpoint("job_1", StageCheckpoint(stage_name="candidate", stage_status="running"))
    store.upsert_stage_checkpoint("job_1", StageCheckpoint(stage_name="candidate", stage_status="completed"))
    checkpoints = store.list_stage_checkpoints("job_1")
    assert len(checkpoints) == 1
    assert checkpoints[0].stage_status == "completed"


def test_increment_retry_count_persists(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="failed")
    updated = store.increment_retry_count("job_1", reason="manual")
    assert updated.retry_count == 1


def test_retry_job_requeues_failed_job(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4", status="failed")
    retried = store.retry_job("job_1", reason="manual")
    assert retried.status == "queued"
    assert retried.retry_count == 1


def test_mark_running_jobs_interrupted_updates_status(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.update_job("job_1", status="running")
    affected = store.mark_running_jobs_interrupted()
    assert affected == ["job_1"]
    assert store.get_job("job_1").status == "recoverable_interrupted"


def test_delete_job_removes_record(store: JobStore):
    store.create_job(job_id="job_1", source_file_path="a.mp4")
    store.delete_job("job_1")
    assert store.get_job("job_1") is None
