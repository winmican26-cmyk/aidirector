"""Persist ExportArtifact rows + emit lifecycle usage events.

Also records Stripe meter events for exports (Sprint 3 metered billing).

Used by:
- workers.export_worker (after r2 upload + builder)
- the phase-6 probe (drives the same path without Modal)

Lifecycle:
   1. `persist_export_artifact(...)` → INSERT exports row (status=uploaded
      if storage_uri verified, else pending), emit EXPORT_CREATED.
   2. `mark_export_failed(...)` → UPDATE status=failed, emit JOB_FAILED.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import (
    ExportArtifact,
    ExportArtifactStatus,
    Job,
    RenderOutput,
    UsageEventType,
)
from api.services.export_artifact_builder import ExportArtifactInputs
from api.services.state_transitions import transition
from api.services.usage_events import emit_usage_event

log = logging.getLogger(__name__)


def persist_export_artifact(
    db: Session,
    *,
    job: Job,
    render_output: RenderOutput,
    inputs: ExportArtifactInputs,
    status: ExportArtifactStatus = ExportArtifactStatus.UPLOADED,
    published_at: datetime | None = None,
) -> ExportArtifact:
    """Upsert one exports row + emit EXPORT_CREATED for a new identity."""
    row = db.execute(
        select(ExportArtifact).where(ExportArtifact.export_hash == inputs.export_hash)
    ).scalar_one_or_none()
    if row is not None:
        row.tenant_id = inputs.tenant_id
        row.render_output_id = inputs.render_output_id
        row.platform = inputs.platform
        row.export_version = inputs.export_version
        row.content_hash = inputs.content_hash
        row.content_bytes = inputs.content_bytes
        row.filename = inputs.filename
        row.storage_uri = inputs.storage_uri
        row.artifact_metadata = inputs.artifact_metadata
        if row.export_status == ExportArtifactStatus.FAILED.value:
            transition(db, row, ExportArtifactStatus.RETRYING.value, reason="export_retry")
            transition(db, row, ExportArtifactStatus.UPLOADING.value, reason="export_upload_started")
            transition(db, row, ExportArtifactStatus.UPLOADED.value, reason="export_upload_completed")
        elif row.export_status == ExportArtifactStatus.PENDING.value:
            transition(db, row, ExportArtifactStatus.UPLOADING.value, reason="export_upload_started")
            transition(db, row, ExportArtifactStatus.UPLOADED.value, reason="export_upload_completed")
        elif row.export_status == ExportArtifactStatus.UPLOADING.value:
            transition(db, row, ExportArtifactStatus.UPLOADED.value, reason="export_upload_completed")
        db.flush()
        return row

    row = ExportArtifact(
        id=inputs.export_id,
        tenant_id=inputs.tenant_id,
        render_output_id=inputs.render_output_id,
        platform=inputs.platform,
        export_status=status.value,
        export_version=inputs.export_version,
        export_hash=inputs.export_hash,
        content_hash=inputs.content_hash,
        content_bytes=inputs.content_bytes,
        filename=inputs.filename,
        storage_uri=inputs.storage_uri,
        artifact_metadata=inputs.artifact_metadata,
        published_at=published_at,
    )
    db.add(row)
    db.flush()

    emit_usage_event(
        db,
        tenant_id=job.tenant_id,
        upload_id=job.upload_id,
        job_id=job.id,
        event_type=UsageEventType.EXPORT_CREATED,
        unit="export",
        metadata={
            "export_id": str(inputs.export_id),
            "render_output_id": str(inputs.render_output_id),
            "platform": inputs.platform,
            "export_version": inputs.export_version,
            "export_hash": inputs.export_hash,
            "content_hash": inputs.content_hash,
            "content_bytes": inputs.content_bytes,
            "storage_uri": inputs.storage_uri,
            "filename": inputs.filename,
        },
    )

    # Record Stripe meter event for export (fire-and-forget)
    try:
        from api.services.billing import record_meter_for_tenant

        record_meter_for_tenant(db, str(job.tenant_id), "export", quantity=1)
    except Exception:
        log.exception("export_persistence: failed to record Stripe meter for export")

    # Notify tenant-registered webhook endpoints (fire-and-forget — a
    # delivery failure must never fail or roll back the export write).
    try:
        from api.services.webhook_delivery import deliver_webhook_event

        deliver_webhook_event(
            db,
            tenant_id=job.tenant_id,
            event_type="export.created",
            payload={
                "event": "export.created",
                "export_id": str(row.id),
                "job_id": str(job.id),
                "render_output_id": str(inputs.render_output_id),
                "platform": inputs.platform,
                "export_status": row.export_status,
                "storage_uri": inputs.storage_uri,
                "filename": inputs.filename,
            },
        )
    except Exception:
        log.exception("export_persistence: failed to deliver export.created webhook")

    return row


def mark_export_failed(
    db: Session,
    *,
    job: Job,
    export: ExportArtifact,
    error: str,
    error_metadata: dict | None = None,
    worker_id: str | None = None,
) -> None:
    transition(
        db,
        export,
        ExportArtifactStatus.FAILED.value,
        reason=error,
        worker_id=worker_id,
    )
    db.flush()

    emit_usage_event(
        db,
        tenant_id=job.tenant_id,
        upload_id=job.upload_id,
        job_id=job.id,
        event_type=UsageEventType.JOB_FAILED,
        unit="export",
        metadata={
            "export_id": str(export.id),
            "platform": export.platform,
            "error": error,
            **(error_metadata or {}),
        },
    )


def mark_export_published(
    db: Session,
    *,
    export: ExportArtifact,
    when: datetime | None = None,
    worker_id: str | None = None,
) -> None:
    """Flag an export as posted to its target platform. No new usage event
    beyond the TRANSITION_ACCEPTED row that the guard emits."""
    transition(
        db,
        export,
        ExportArtifactStatus.PUBLISHED.value,
        worker_id=worker_id,
    )
    export.published_at = when or datetime.now(timezone.utc)
    db.flush()
