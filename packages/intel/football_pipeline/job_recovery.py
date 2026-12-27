from __future__ import annotations

from typing import Any

from .job_store import JobStore


def recover_interrupted_jobs(
    job_store: JobStore,
    *,
    mark_running_jobs_interrupted_on_startup: bool,
) -> dict[str, Any]:
    interrupted_job_ids: list[str] = []
    if mark_running_jobs_interrupted_on_startup:
        interrupted_job_ids = job_store.mark_running_jobs_interrupted()
    return {
        "interrupted_job_ids": interrupted_job_ids,
        "interrupted_count": len(interrupted_job_ids),
    }
