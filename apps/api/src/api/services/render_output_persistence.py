"""Persist RenderJob + RenderOutput rows + emit render lifecycle usage events.

Also records Stripe meter events for GPU seconds (Sprint 3 metered billing).

Used by:
- workers.render_worker (after the adapter returns)
- the phase-5 local probe (drives the same path without Modal)

Lifecycle:
  1. start_render_job inserts a queued row and transitions it to rendering.
  2. The adapter executes the render.
  3. complete_render_job or fail_render_job records the terminal result.

This split lets the worker emit RENDER_STARTED before kicking off a long
ffmpeg subprocess, so dashboard queries reflect in-flight work.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import (
    ExportArtifact,
    ExportArtifactStatus,
    Job,
    RenderJob,
    RenderJobStatus,
    RenderOutput,
    UsageEventType,
)
from api.schemas.render_manifest import RenderManifest
from api.services.intel.render_plan_adapter import RenderExecutionResult
from api.services.state_transitions import transition
from api.services.usage_events import emit_usage_event

log = logging.getLogger(__name__)


def start_render_job(
    db: Session,
    *,
    job: Job,
    manifest: RenderManifest,
    idempotency_key: str | None = None,
    worker_id: str | None = None,
) -> RenderJob:
    """INSERT a RenderJob row (status=queued) then drive it through the
    state guard into RENDERING + emit RENDER_STARTED.

    `idempotency_key` is normally built by
    `services.idempotency.render_idempotency_key(...)`. Failed rows are
    reopened through retrying so a retried RQ job reuses the same identity.
    """
    existing = None
    if idempotency_key:
        existing = db.execute(
            select(RenderJob).where(RenderJob.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
    if existing is not None:
        if existing.status == RenderJobStatus.FAILED.value:
            transition(
                db,
                existing,
                RenderJobStatus.RETRYING.value,
                worker_id=worker_id,
                reason="render_retry",
            )
        transition(
            db,
            existing,
            RenderJobStatus.RENDERING.value,
            worker_id=worker_id,
            reason="start_render_job",
        )
        existing.settings = {"manifest": manifest.model_dump(mode="json")}
        existing.worker_id = worker_id
        existing.error = None
        existing.finished_at = None
        existing.retry_count += 1
        db.flush()
        return existing

    row = RenderJob(
        id=uuid.UUID(manifest.render_job_id),
        job_id=job.id,
        tenant_id=job.tenant_id,
        candidate_id=uuid.UUID(manifest.candidate_id),
        pipeline=manifest.renderer,
        platform=manifest.platform,
        status=RenderJobStatus.QUEUED.value,
        settings={
            "manifest": manifest.model_dump(mode="json"),
        },
        idempotency_key=idempotency_key,
        worker_id=worker_id,
    )
    db.add(row)
    db.flush()

    # Drive queued → rendering through the guard so a stray prior call
    # that already moved this row into a terminal state fails loudly.
    transition(
        db,
        row,
        RenderJobStatus.RENDERING.value,
        worker_id=worker_id,
        reason="start_render_job",
    )
    db.flush()

    emit_usage_event(
        db,
        tenant_id=job.tenant_id,
        upload_id=job.upload_id,
        job_id=job.id,
        event_type=UsageEventType.RENDER_STARTED,
        unit="render",
        metadata={
            "render_job_id": manifest.render_job_id,
            "candidate_id": manifest.candidate_id,
            "platform": manifest.platform,
            "renderer": manifest.renderer,
            "render_style": manifest.render_style,
        },
    )
    return row


def complete_render_job(
    db: Session,
    *,
    job: Job,
    render_job: RenderJob,
    manifest: RenderManifest,
    result: RenderExecutionResult,
    r2_key: str | None = None,
    output_id: uuid.UUID | None = None,
) -> RenderOutput:
    """UPDATE the RenderJob + INSERT a RenderOutput + emit RENDER_COMPLETED.

    `r2_key` is the verified storage URI for the uploaded rendered file.
    """
    if r2_key is None:
        r2_key = f"local://{result.output_path}" if result.output_path else "local://unknown"

    transition(
        db,
        render_job,
        RenderJobStatus.SUCCEEDED.value,
        worker_id=render_job.worker_id,
        reason="render_completed",
    )
    render_job.finished_at = datetime.now(timezone.utc)
    render_job.cost_cents = _estimate_cost_cents(result)
    db.flush()

    output_row = RenderOutput(
        id=output_id or uuid.uuid4(),
        render_job_id=render_job.id,
        tenant_id=job.tenant_id,
        r2_key=r2_key,
        aspect_ratio=manifest.aspect_ratio,
        duration_s=result.duration_s,
        bytes=result.bytes,
        output_metadata={
            "platform": manifest.platform,
            "renderer": manifest.renderer,
            "elapsed_seconds": result.elapsed_seconds,
            "command_argv0": (result.command[0] if result.command else None),
            "command_arglen": len(result.command),
        },
    )
    existing_output = db.get(RenderOutput, output_row.id)
    if existing_output is not None:
        existing_output.r2_key = output_row.r2_key
        existing_output.aspect_ratio = output_row.aspect_ratio
        existing_output.duration_s = output_row.duration_s
        existing_output.bytes = output_row.bytes
        existing_output.output_metadata = output_row.output_metadata
        output_row = existing_output
    else:
        db.add(output_row)
    db.flush()

    emit_usage_event(
        db,
        tenant_id=job.tenant_id,
        upload_id=job.upload_id,
        job_id=job.id,
        event_type=UsageEventType.RENDER_COMPLETED,
        quantity=result.duration_s or 0.0,
        unit="clip_seconds",
        estimated_cost_cents=render_job.cost_cents,
        metadata={
            "render_job_id": manifest.render_job_id,
            "candidate_id": manifest.candidate_id,
            "platform": manifest.platform,
            "renderer": manifest.renderer,
            "bytes": result.bytes,
        },
    )

    # Record Stripe meter event for GPU seconds (fire-and-forget)
    try:
        from api.services.billing import record_meter_for_tenant

        gpu_seconds = max(1, int(result.elapsed_seconds or 0))
        record_meter_for_tenant(db, str(job.tenant_id), "gpu_second", quantity=gpu_seconds)
    except Exception:
        log.exception("render_output: failed to record Stripe meter for render")

    return output_row


def persist_render_export(
    db: Session,
    *,
    job: Job,
    render_job: RenderJob,
    candidate_id: uuid.UUID,
    platform: str,
    aspect_ratio: str,
    duration_s: float | None,
    content_bytes: int,
    local_path: Path,
    kind: str = "clip",
    filename: str | None = None,
    output_metadata: dict | None = None,
    artifact_metadata: dict | None = None,
    manifest: RenderManifest | None = None,
    result: RenderExecutionResult | None = None,
) -> tuple[RenderOutput, ExportArtifact]:
    """Upload once, then atomically persist the RenderOutput and ExportArtifact."""
    if not local_path.is_file() or local_path.stat().st_size <= 0:
        raise ValueError(f"rendered export is missing or empty: {local_path}")

    from api.services.export_artifact_builder import build_export_artifact
    from api.services.export_persistence import persist_export_artifact
    from api.services.r2 import export_key, put_local_file

    output_id = uuid.uuid5(render_job.id, "render-output")
    export_id = uuid.uuid5(render_job.id, f"export:{platform}:v1")
    existing_output = db.get(RenderOutput, output_id)
    if existing_output is None:
        output = RenderOutput(
            id=output_id,
            render_job_id=render_job.id,
            tenant_id=job.tenant_id,
            r2_key="",
            aspect_ratio=aspect_ratio,
            duration_s=duration_s,
            bytes=content_bytes,
            output_metadata=output_metadata or {},
        )
    else:
        output = existing_output
        output.aspect_ratio = aspect_ratio
        output.duration_s = duration_s
        output.bytes = content_bytes
        output.output_metadata = output_metadata or {}
    existing_export = db.execute(
        select(ExportArtifact).where(ExportArtifact.id == export_id)
    ).scalar_one_or_none()
    if (
        existing_output is not None
        and existing_export is not None
        and existing_export.export_status
        in (ExportArtifactStatus.UPLOADED.value, ExportArtifactStatus.PUBLISHED.value)
    ):
        return existing_output, existing_export
    inputs = build_export_artifact(
        render_output=output,
        tenant_slug=str(job.tenant_id)[:8],
        candidate_id=candidate_id,
        platform=platform,
        local_source_path=local_path,
        export_id=export_id,
        filename_override=filename,
        extra_metadata={"kind": kind, **(artifact_metadata or {})},
    )
    key = export_key(str(job.tenant_id), str(export_id), inputs.filename)
    uploaded = put_local_file(local_path, key, content_type="video/mp4")
    if not uploaded.verified:
        raise RuntimeError(f"storage did not verify rendered export at {key}")
    inputs = replace(
        inputs,
        storage_uri=uploaded.storage_uri,
        content_bytes=uploaded.bytes,
    )

    if manifest is not None and result is not None:
        output = complete_render_job(
            db,
            job=job,
            render_job=render_job,
            manifest=manifest,
            result=result,
            r2_key=uploaded.storage_uri,
            output_id=output_id,
        )
        output.output_metadata = {
            **(output.output_metadata or {}),
            "kind": kind,
            **(output_metadata or {}),
        }
        output.bytes = uploaded.bytes
    else:
        transition(
            db,
            render_job,
            RenderJobStatus.SUCCEEDED.value,
            worker_id=render_job.worker_id,
            reason="render_completed",
        )
        render_job.finished_at = datetime.now(timezone.utc)
        output.r2_key = uploaded.storage_uri
        output.bytes = uploaded.bytes
        if existing_output is None:
            db.add(output)
        emit_usage_event(
            db,
            tenant_id=job.tenant_id,
            upload_id=job.upload_id,
            job_id=job.id,
            event_type=UsageEventType.RENDER_COMPLETED,
            quantity=duration_s or 0.0,
            unit="clip_seconds",
            metadata={
                "render_job_id": str(render_job.id),
                "candidate_id": str(candidate_id),
                "platform": platform,
                "bytes": uploaded.bytes,
                "kind": kind,
            },
        )
    db.flush()

    export = persist_export_artifact(
        db,
        job=job,
        render_output=output,
        inputs=inputs,
        status=ExportArtifactStatus.UPLOADED,
        published_at=None,
    )
    return output, export


def fail_render_job(
    db: Session,
    *,
    job: Job,
    render_job: RenderJob,
    manifest: RenderManifest,
    result: RenderExecutionResult,
) -> None:
    transition(
        db,
        render_job,
        RenderJobStatus.FAILED.value,
        worker_id=render_job.worker_id,
        reason=result.error or "unknown render failure",
    )
    render_job.finished_at = datetime.now(timezone.utc)
    render_job.error = result.error or "unknown render failure"
    db.flush()

    emit_usage_event(
        db,
        tenant_id=job.tenant_id,
        upload_id=job.upload_id,
        job_id=job.id,
        event_type=UsageEventType.JOB_FAILED,
        unit="render",
        metadata={
            "render_job_id": manifest.render_job_id,
            "candidate_id": manifest.candidate_id,
            "platform": manifest.platform,
            "renderer": manifest.renderer,
            "error": result.error,
            "stderr_tail": result.stderr_tail,
        },
    )


def _estimate_cost_cents(result: RenderExecutionResult) -> int:
    """Per-render cost guess. Tuned later from Modal billing telemetry."""
    elapsed = max(0.0, float(result.elapsed_seconds))
    base = 1
    return base + int(elapsed)  # 1¢ floor + 1¢ per second of compute
