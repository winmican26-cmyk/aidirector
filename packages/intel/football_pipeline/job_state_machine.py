from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


JOB_STATUSES = {
    "queued",
    "running",
    "completed",
    "completed_with_warnings",
    "failed",
    "blocked",
    "cancelled",
    "recoverable_interrupted",
}

STAGE_STATUSES = {
    "not_started",
    "running",
    "completed",
    "completed_with_warnings",
    "failed",
    "blocked",
    "skipped",
}

VALID_JOB_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "cancelled"},
    "running": {
        "completed",
        "completed_with_warnings",
        "failed",
        "blocked",
        "cancelled",
        "recoverable_interrupted",
    },
    "completed": set(),
    "completed_with_warnings": set(),
    "failed": {"queued", "cancelled"},
    "blocked": set(),
    "cancelled": set(),
    "recoverable_interrupted": {"queued", "cancelled"},
}


@dataclass
class JobRecord:
    job_id: str
    source_file_path: str
    status: str = "queued"
    current_stage: str = "not_started"
    progress_percent: int = 0
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    truth_state: str = "not_safe_for_claims"
    execution_mode: str = "allow_fallback"
    artifact_index: dict[str, Any] = field(default_factory=dict)
    retry_count: int = 0
    title: str | None = None
    job_dir: str | None = None
    output_files: list[str] = field(default_factory=list)


@dataclass
class StageCheckpoint:
    stage_name: str
    stage_status: str
    started_at: str | None = None
    finished_at: str | None = None
    summary_path: str | None = None
    truth_source: str = "unknown"
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    attempt_number: int = 1


@dataclass
class JobExecutionTrace:
    job_id: str
    attempt_number: int
    stage_checkpoints: list[StageCheckpoint]
    final_status: str
    final_truth_state: str


def validate_job_status(status: str) -> str:
    if status not in JOB_STATUSES:
        raise ValueError(f"Unsupported job status: {status}")
    return status


def validate_stage_status(status: str) -> str:
    if status not in STAGE_STATUSES:
        raise ValueError(f"Unsupported stage status: {status}")
    return status


def assert_valid_job_transition(current_status: str, next_status: str) -> None:
    validate_job_status(current_status)
    validate_job_status(next_status)
    if current_status == next_status:
        return
    allowed = VALID_JOB_TRANSITIONS.get(current_status, set())
    if next_status not in allowed:
        raise ValueError(f"Invalid job status transition: {current_status} -> {next_status}")

