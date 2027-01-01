"""RQ callbacks that persist terminal job state after automatic retries."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from api.db import SessionLocal
from api.models import Job, JobStatus, UsageEventType
from api.services.state_transitions import transition
from api.services.usage_events import emit_usage_event

log = logging.getLogger(__name__)


def mark_job_retrying(job_id: str, error: str) -> None:
    """Keep the API job visibly retrying between RQ attempts."""
    with SessionLocal() as db:
        job_uuid = uuid.UUID(job_id)
        job = db.execute(select(Job).where(Job.id == job_uuid)).scalar_one_or_none()
        if job is None or job.status in {
            JobStatus.SUCCEEDED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
        }:
            return
        if job.status != JobStatus.RETRYING.value:
            transition(db, job, JobStatus.RETRYING.value, reason="rq_attempt_failed")
        job.error = error
        job.finished_at = None
        db.commit()


def mark_job_failed(
    rq_job: Any,
    connection: Any,
    exc_type: type[BaseException],
    exc_value: BaseException,
    traceback: Any,
) -> None:
    """Mark a job failed only after RQ has exhausted its configured retries."""
    del connection, exc_type, traceback
    try:
        payload = rq_job.args[0]
        job_id = uuid.UUID(str(payload["job_id"]))
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        log.exception("job_failure_callback: could not read job_id from RQ payload")
        return

    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
        if job is None or job.status in {
            JobStatus.SUCCEEDED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
        }:
            return
        error = str(exc_value) or "Worker failed after exhausting retries"
        transition(db, job, JobStatus.FAILED.value, reason="rq_retries_exhausted")
        job.error = error
        job.finished_at = datetime.now(timezone.utc)
        emit_usage_event(
            db,
            tenant_id=job.tenant_id,
            upload_id=job.upload_id,
            job_id=job.id,
            event_type=UsageEventType.JOB_FAILED,
            unit="job",
            metadata={"error": error, "source": "rq_failure_callback"},
        )
        db.commit()

        try:
            from api.services.webhook_delivery import deliver_webhook_event

            deliver_webhook_event(
                db,
                tenant_id=job.tenant_id,
                event_type="job.failed",
                payload={
                    "event": "job.failed",
                    "job_id": str(job.id),
                    "upload_id": str(job.upload_id),
                    "status": JobStatus.FAILED.value,
                    "error": error,
                },
            )
            db.commit()
        except Exception:
            log.exception("job_failure_callback: webhook delivery failed job=%s", job_id)
