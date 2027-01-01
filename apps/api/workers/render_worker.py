"""RQ render worker — pops one render job payload and executes it.

Called by RQ when a job is dequeued from q:render-cpu. The function is
registered by name so Modal workers and local `rq worker` processes both
resolve it the same way.

Payload contract (dict):
    job_id      str  — UUID of the Job row that owns these renders
    source_uri  str  — R2 URL or local path ffmpeg can read directly
    source_path str  — optional absolute local path for ASR enrichment;
                       omit when running on Modal (file not on worker disk)
    source_duration_s  float — Upload.duration_s for viral-title position logic
    srt_dir     str  — optional directory for per-clip SRT files; omit on Modal

Returns a summary dict (stored in rq Job.result for polling).
"""

from __future__ import annotations

import logging
import math
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

import sentry_sdk

from api.db import SessionLocal
from api.models import (
    DirectorPlan as DirectorPlanRow,
    ExportArtifact,
    Job,
    JobStatus,
    RenderJob,
    RenderJobStatus,
    RenderOutput,
    Upload,
    UsageEventType,
)
from api.schemas.director_plan import DirectorPlan as DirectorPlanContract
from api.schemas.provenance_manifest import RenderAssertion
from api.schemas.render_manifest import RenderManifest
from api.services.idempotency import claim_render, render_idempotency_key
from api.services.intel.render_plan_adapter import render_clip, RenderExecutionResult
from api.services.pipeline_stages import set_pipeline_stage
from api.services.provenance import ProvSigner, assertion_from_manifest
from api.services.render_manifest_builder import build_manifests, ManifestBuildResult
from api.services.render_output_persistence import (
    fail_render_job,
    persist_render_export,
    start_render_job,
)
from api.services.state_transitions import transition
from api.services.usage_events import emit_usage_event
from workers.job_callbacks import mark_job_retrying

log = logging.getLogger(__name__)

def execute_render_job(payload: dict) -> dict:
    """Run a render batch and leave retry/failure state visible to API clients."""
    try:
        with tempfile.TemporaryDirectory(prefix="aidirector_source_") as source_dir:
            return _execute_render_job(_prepare_source_payload(payload, Path(source_dir)))
    except Exception as exc:
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == payload["job_id"])).scalar_one_or_none()
            if job is not None:
                set_pipeline_stage(job, "render", "failed", error=str(exc))
                db.commit()
        mark_job_retrying(str(payload["job_id"]), str(exc))
        raise


def _prepare_source_payload(payload: dict, source_dir: Path) -> dict:
    """Make an uploaded R2 object available as a local ffmpeg input."""
    from urllib.parse import unquote, urlparse

    source_uri = str(payload["source_uri"])
    prepared = dict(payload)
    if prepared.get("source_path"):
        source_path = Path(prepared["source_path"])
        if not source_path.is_file():
            raise FileNotFoundError(f"render source file not found: {source_path}")
        prepared["source_uri"] = str(source_path)
        return prepared

    if source_uri.startswith("local://"):
        source_path = Path(unquote(source_uri.removeprefix("local://")))
        if not source_path.is_file():
            raise FileNotFoundError(f"render source file not found: {source_path}")
        prepared["source_path"] = str(source_path)
        prepared["source_uri"] = str(source_path)
        return prepared

    parsed = urlparse(source_uri)
    if parsed.scheme in {"http", "https"}:
        return prepared
    if parsed.scheme == "file":
        source_path = Path(unquote(parsed.path))
        if not source_path.is_file():
            raise FileNotFoundError(f"render source file not found: {source_path}")
        prepared["source_path"] = str(source_path)
        prepared["source_uri"] = str(source_path)
        return prepared
    if not parsed.scheme and Path(source_uri).is_file():
        source_path = Path(source_uri)
        prepared["source_path"] = str(source_path)
        prepared["source_uri"] = str(source_path)
        return prepared

    from api.config import get_settings

    settings = get_settings()
    if not (
        settings.r2_account_id
        and settings.r2_access_key_id
        and settings.r2_secret_access_key
        and settings.r2_bucket
    ):
        raise RuntimeError("R2 is not configured; cannot fetch the render source")

    if source_uri.startswith("r2://"):
        bucket, _, key = source_uri.removeprefix("r2://").partition("/")
        if not bucket or not key:
            raise ValueError(f"Invalid R2 source URI: {source_uri}")
    else:
        bucket, key = settings.r2_bucket, source_uri
    source_path = source_dir / (Path(key).name or "source.mp4")
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
    )
    client.download_file(bucket, key, str(source_path))
    if not source_path.is_file() or source_path.stat().st_size <= 0:
        raise RuntimeError(f"R2 returned an empty render source for key {key}")
    prepared["source_path"] = str(source_path)
    prepared["source_uri"] = str(source_path)
    return prepared


def _execute_render_job(payload: dict) -> dict:
    """Entry point for RQ. `payload` matches the contract in the module docstring."""
    from api.config import get_settings

    settings = get_settings()
    if settings.sentry_dsn:
        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env)

    job_id = uuid.UUID(payload["job_id"])
    source_uri: str = payload["source_uri"]
    source_path_str: str | None = payload.get("source_path")
    source_duration_s: float | None = payload.get("source_duration_s")
    srt_dir_str: str | None = payload.get("srt_dir")

    source_path = Path(source_path_str) if source_path_str else None
    srt_output_dir = Path(srt_dir_str) if srt_dir_str else None
    output_dir = Path(tempfile.mkdtemp(prefix="aidirector_render_"))

    if SessionLocal is None:
        raise RuntimeError("DATABASE_URL not configured — cannot open DB session")

    # ------------------------------------------------------------------
    # 1. Load plan + build all manifests (sequential — fast, I/O-light)
    # ------------------------------------------------------------------
    base_results: list[dict] = []
    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
        if job is None:
            raise ValueError(f"Job {job_id} not found")
        if job.status == JobStatus.SUCCEEDED.value:
            return {"job_id": str(job_id), "status": "succeeded", "already_complete": True}
        if job.status in {JobStatus.FAILED.value, JobStatus.CANCELLED.value}:
            raise RuntimeError(f"cannot render terminal job status {job.status}")
        transition(db, job, JobStatus.RUNNING.value, reason="render_batch_started")
        job.error = None
        job.finished_at = None
        set_pipeline_stage(job, "render", "running")
        db.commit()

        plan_row = db.execute(
            select(DirectorPlanRow)
            .where(DirectorPlanRow.job_id == job_id)
            .order_by(DirectorPlanRow.created_at.desc())
        ).scalars().first()
        if plan_row is None:
            raise ValueError(f"No DirectorPlan found for job {job_id}")

        plan = DirectorPlanContract.model_validate(plan_row.plan_json)
        set_pipeline_stage(job, "plan", "succeeded")

        upload = db.execute(select(Upload).where(Upload.id == job.upload_id)).scalars().first()
        tenant_slug = str(job.tenant_id)[:8]

        if srt_output_dir is None and source_path is not None:
            srt_output_dir = output_dir / "captions"
            srt_output_dir.mkdir(parents=True, exist_ok=True)

        skip_caption_candidate_ids = _fully_persisted_candidate_ids(db, job, plan)
        build_result: ManifestBuildResult = build_manifests(
            plan=plan,
            source_uri=source_uri,
            tenant_id=str(job.tenant_id),
            tenant_slug=tenant_slug,
            source_path=source_path,
            source_duration_s=source_duration_s or (upload.duration_s if upload else None),
            srt_output_dir=srt_output_dir,
            skip_caption_candidate_ids=skip_caption_candidate_ids,
        )

        job_id_str = str(job_id)
        log.info(
            "render_worker: job=%s manifests=%d unrenderable=%d",
            job_id_str,
            len(build_result.manifests),
            len(build_result.unrenderable),
        )
        if not build_result.manifests:
            reasons = "; ".join(reason.message for _, _, reason in build_result.unrenderable)
            raise RuntimeError(
                f"No renderable manifests for job {job_id_str}"
                + (f": {reasons}" if reasons else "")
            )

        # Use stable render identities across RQ retries; a new job's candidate
        # IDs naturally isolate its outputs from earlier runs.
        stable_manifests = tuple(
            manifest.model_copy(
                update={
                    "render_job_id": str(
                        uuid.uuid5(
                            job.id,
                            "|".join(
                                (
                                    manifest.candidate_id,
                                    manifest.platform,
                                    manifest.render_style,
                                    str(getattr(plan, "version", "1")),
                                )
                            ),
                        )
                    )
                }
            )
            for manifest in build_result.manifests
        )
        build_result = ManifestBuildResult(
            manifests=stable_manifests,
            unrenderable=build_result.unrenderable,
        )

        # Check idempotency for each manifest (sequential — fast DB lookups)
        idem_keys: list[str | None] = []
        for manifest in build_result.manifests:
            caption_status = str(
                manifest.execution_metadata.get("caption_status", "not_attempted")
            )
            caption_engine = str(manifest.execution_metadata.get("caption_engine", "none"))
            set_pipeline_stage(
                job,
                f"captions:{manifest.candidate_id}",
                "succeeded"
                if caption_status in {"generated", "persisted"}
                else "degraded",
                error=(
                    None
                    if caption_status in {"generated", "persisted"}
                    else "Captions unavailable; render will continue without caption burn-in."
                ),
                details={"status": caption_status, "engine": caption_engine},
            )

        for manifest in build_result.manifests:
            ik = render_idempotency_key(
                candidate_id=manifest.candidate_id,
                variant_id=manifest.platform,
                render_style=manifest.render_style,
                plan_version=plan.version if hasattr(plan, "version") else "1",
            )
            existing = claim_render(db, idempotency_key=ik)
            if existing is not None:
                if existing.status == RenderJobStatus.SUCCEEDED.value:
                    output = db.execute(
                        select(RenderOutput).where(RenderOutput.render_job_id == existing.id)
                    ).scalars().first()
                    export = (
                        db.execute(
                            select(ExportArtifact).where(
                                ExportArtifact.render_output_id == output.id,
                                ExportArtifact.export_status.in_(("uploaded", "published")),
                            )
                        ).scalars().first()
                        if output is not None
                        else None
                    )
                    if output is None or export is None:
                        transition(
                            db,
                            existing,
                            RenderJobStatus.RETRYING.value,
                            reason="render_export_missing",
                        )
                        transition(
                            db,
                            existing,
                            RenderJobStatus.RENDERING.value,
                            reason="render_export_recovery_started",
                        )
                        existing.finished_at = None
                        existing.error = None
                        idem_keys.append(ik)
                    else:
                        log.info("render_worker: idempotency replay render_job=%s", existing.id)
                        base_results.append(
                            {
                                "render_job_id": str(existing.id),
                                "candidate_id": manifest.candidate_id,
                                "status": "replayed",
                                "elapsed_seconds": 0.0,
                                "error": None,
                            }
                        )
                        idem_keys.append(None)
                else:
                    idem_keys.append(ik)
            else:
                idem_keys.append(ik)
        db.commit()

    # Filter to manifests that need actual rendering
    pending_manifests: list[RenderManifest] = []
    pending_keys: list[str] = []
    for manifest, ik in zip(build_result.manifests, idem_keys):
        if ik is not None:
            pending_manifests.append(manifest)
            pending_keys.append(ik)

    persisted_count = sum(1 for item in base_results if item.get("status") == "replayed")
    _update_render_progress(
        job_id,
        total_count=len(build_result.manifests),
        persisted_count=persisted_count,
    )
    # ------------------------------------------------------------------
    # 2. Render and persist one clip at a time. Each completed clip is
    # committed before the next FFmpeg process starts, so retries can
    # resume from the first missing clip without losing prior exports.
    # ------------------------------------------------------------------
    render_tasks: list[dict] = []
    completed_results: list[dict] = []
    for manifest, ik in zip(pending_manifests, pending_keys):
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
            if job is None:
                raise ValueError(f"Job {job_id} not found (deleted during render?)")
            render_job_row = start_render_job(
                db,
                job=job,
                manifest=manifest,
                idempotency_key=ik,
            )
            chunk_stage = f"render_chunk:{manifest.candidate_id}:{manifest.platform}"
            upload_stage = f"upload_chunk:{manifest.candidate_id}:{manifest.platform}"
            set_pipeline_stage(job, chunk_stage, "running")
            set_pipeline_stage(job, upload_stage, "queued")
            db.commit()

        task = _render_one_manifest(
            manifest=manifest,
            output_dir=output_dir,
            job_id_str=job_id_str,
        )
        render_tasks.append(task)

        result = RenderExecutionResult(
            render_job_id=manifest.render_job_id,
            candidate_id=manifest.candidate_id,
            status=task["status"],
            output_path=task.get("output_path"),
            bytes=task.get("bytes"),
            duration_s=task.get("duration_s"),
            renderer=manifest.renderer,
            command=task.get("command", []),
            elapsed_seconds=task.get("elapsed_seconds", 0.0),
            error=task.get("error"),
        )

        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
            if job is None:
                raise ValueError(f"Job {job_id} not found (deleted during render?)")
            render_job_row = db.execute(
                select(RenderJob).where(RenderJob.id == uuid.UUID(manifest.render_job_id))
            ).scalar_one()

            if result.status == "succeeded" and result.output_path:
                try:
                    persist_render_export(
                        db,
                        job=job,
                        render_job=render_job_row,
                        candidate_id=uuid.UUID(manifest.candidate_id),
                        platform=manifest.platform,
                        aspect_ratio=manifest.aspect_ratio,
                        duration_s=result.duration_s,
                        content_bytes=result.bytes or Path(result.output_path).stat().st_size,
                        local_path=Path(result.output_path),
                        output_metadata={
                            "renderer": manifest.renderer,
                            "format": manifest.output_container,
                            "caption_status": manifest.execution_metadata.get(
                                "caption_status", "not_attempted"
                            ),
                            "caption_engine": manifest.execution_metadata.get(
                                "caption_engine", "none"
                            ),
                        },
                        manifest=manifest,
                        result=result,
                    )
                except Exception as persist_exc:
                    db.rollback()
                    failed_job = db.execute(
                        select(Job).where(Job.id == job_id)
                    ).scalar_one()
                    set_pipeline_stage(
                        failed_job,
                        chunk_stage,
                        "failed",
                        error=f"Export persistence failed: {persist_exc}",
                    )
                    set_pipeline_stage(
                        failed_job,
                        upload_stage,
                        "failed",
                        error=str(persist_exc),
                    )
                    failed_row = db.execute(
                        select(RenderJob).where(RenderJob.id == render_job_row.id)
                    ).scalar_one()
                    failed_result = result.model_copy(
                        update={
                            "status": "failed",
                            "error": f"export persistence failed: {persist_exc}",
                        }
                    )
                    fail_render_job(
                        db,
                        job=job,
                        render_job=failed_row,
                        manifest=manifest,
                        result=failed_result,
                    )
                    db.commit()
                    _update_render_progress(
                        job_id,
                        total_count=len(build_result.manifests),
                        persisted_count=persisted_count,
                    )
                    raise RuntimeError(
                        f"Failed to persist rendered export for candidate {manifest.candidate_id}"
                    ) from persist_exc
                log.info(
                    "render_worker: candidate=%s status=succeeded elapsed=%.1fs",
                    manifest.candidate_id,
                    result.elapsed_seconds,
                )
                persisted_count += 1
            else:
                fail_render_job(
                    db,
                    job=job,
                    render_job=render_job_row,
                    manifest=manifest,
                    result=result,
                )
                set_pipeline_stage(
                    job,
                    chunk_stage,
                    "failed",
                    error=result.error or "Render failed without an error message.",
                )
                set_pipeline_stage(
                    job,
                    upload_stage,
                    "skipped",
                    error="Export upload was skipped because clip rendering failed.",
                )
                log.info(
                    "render_worker: candidate=%s status=failed error=%s",
                    manifest.candidate_id,
                    result.error,
                )

            db.commit()
        if result.status == "succeeded" and result.output_path:
            with SessionLocal() as db:
                stage_job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()
                set_pipeline_stage(stage_job, chunk_stage, "succeeded")
                set_pipeline_stage(stage_job, upload_stage, "succeeded")
                db.commit()
        completed_results.append(task)
        _update_render_progress(
            job_id,
            total_count=len(build_result.manifests),
            persisted_count=persisted_count,
        )

    # ------------------------------------------------------------------
    # 4. Record pipeline timing on the Job row
    # ------------------------------------------------------------------
    _record_pipeline_timing(
        job_id=job_id,
        build_result=build_result,
        render_tasks=render_tasks,
        base_results=base_results,
        completed_results=completed_results,
    )

    failed = [task for task in completed_results if task.get("status") == "failed"]
    if failed:
        raise RuntimeError(
            f"{len(failed)} clip render(s) failed for job {job_id_str}: "
            + "; ".join(
                f"{item.get('candidate_id')}: {item.get('error') or 'render failed'}"
                for item in failed
            )
        )

    summary_result = _render_and_persist_summary(
        job_id=job_id,
        plan=plan,
        source_uri=source_uri,
        output_dir=output_dir,
    )
    if summary_result is not None:
        completed_results.append(summary_result)
    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()
        set_pipeline_stage(
            job,
            "render",
            "succeeded",
            details={
                "short_form_exports": len(build_result.manifests),
                "long_form_summary": summary_result is not None,
            },
        )
        db.commit()

    _complete_job(job_id, total_renders=len(build_result.manifests))
    return {
        "job_id": job_id_str,
        "renders": base_results + completed_results,
        "parallel": False,
        "total_renders": len(build_result.manifests),
        "parallel_count": 0,
    }


def _complete_job(job_id: uuid.UUID, *, total_renders: int) -> None:
    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
        if job is None:
            raise ValueError(f"Job {job_id} not found while finalizing render batch")
        if job.status != JobStatus.SUCCEEDED.value:
            transition(db, job, JobStatus.SUCCEEDED.value, reason="render_batch_complete")
            job.error = None
            job.finished_at = datetime.now(timezone.utc)
            emit_usage_event(
                db,
                tenant_id=job.tenant_id,
                upload_id=job.upload_id,
                job_id=job.id,
                event_type=UsageEventType.ANALYSIS_COMPLETED,
                quantity=float(total_renders),
                unit="rendered_clips",
                metadata={"render_count": total_renders},
            )
        db.commit()
        try:
            from api.services.webhook_delivery import deliver_webhook_event

            deliver_webhook_event(
                db,
                tenant_id=job.tenant_id,
                event_type="job.completed",
                payload={
                    "event": "job.completed",
                    "job_id": str(job.id),
                    "upload_id": str(job.upload_id),
                    "status": JobStatus.SUCCEEDED.value,
                    "render_count": total_renders,
                },
            )
            db.commit()
        except Exception:
            log.exception("render_worker: completed webhook delivery failed job=%s", job_id)


def _update_render_progress(
    job_id: uuid.UUID,
    *,
    total_count: int,
    persisted_count: int,
) -> None:
    """Expose the committed clip coverage while a render batch is running."""
    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
        if job is None:
            raise ValueError(f"Job {job_id} not found while updating render progress")
        timing = dict(job.pipeline_timing or {})
        timing["render_total_count"] = total_count
        timing["render_persisted_count"] = persisted_count
        job.pipeline_timing = timing
        db.commit()


def _fully_persisted_candidate_ids(
    db, job: Job, plan: DirectorPlanContract
) -> set[str]:
    """Avoid re-running ASR for candidates whose every variant is already exported."""
    renders = db.execute(select(RenderJob).where(RenderJob.job_id == job.id)).scalars().all()
    if not renders:
        return set()
    render_by_id = {render.id: render for render in renders}
    outputs = (
        db.execute(
            select(RenderOutput).where(
                RenderOutput.render_job_id.in_(list(render_by_id)),
                RenderOutput.tenant_id == job.tenant_id,
            )
        )
        .scalars()
        .all()
    )
    output_to_render = {output.id: output.render_job_id for output in outputs}
    output_ids = list(output_to_render)
    if not output_ids:
        return set()
    exports = (
        db.execute(
            select(ExportArtifact).where(
                ExportArtifact.render_output_id.in_(output_ids),
                ExportArtifact.export_status.in_(("uploaded", "published")),
            )
        )
        .scalars()
        .all()
    )
    persisted = set()
    for artifact in exports:
        render_id = output_to_render.get(artifact.render_output_id)
        render = render_by_id.get(render_id)
        if render and render.status == RenderJobStatus.SUCCEEDED.value:
            persisted.add((str(render.candidate_id), str(render.platform)))
    return {
        candidate.candidate_id
        for candidate in getattr(plan, "selected_candidates", [])
        if candidate.variants
        and all(
            (candidate.candidate_id, variant.platform) in persisted
            for variant in candidate.variants
        )
    }


def _render_and_persist_summary(
    *,
    job_id: uuid.UUID,
    plan: DirectorPlanContract,
    source_uri: str,
    output_dir: Path,
) -> dict | None:
    summary_plan = getattr(plan, "summary_plan", None)
    if summary_plan is None:
        return None
    segments = sorted(summary_plan.segments, key=lambda segment: segment.order)
    if not segments:
        raise RuntimeError("Persisted long-form summary plan has no segments")
    anchor = next(
        (
            segment
            for segment in segments
            if segment.event_type != "context"
        ),
        None,
    )
    if anchor is None:
        raise RuntimeError("Persisted long-form summary plan has no detected event segment")

    candidate_id = uuid.UUID(anchor.candidate_id)
    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()
        render_job_id = uuid.uuid5(job.id, "long-form-summary-v1")
        render_job = db.get(RenderJob, render_job_id)
        if render_job is not None and render_job.status == RenderJobStatus.SUCCEEDED.value:
            output = db.execute(
                select(RenderOutput).where(RenderOutput.render_job_id == render_job.id)
            ).scalars().first()
            export = (
                db.execute(
                    select(ExportArtifact).where(
                        ExportArtifact.render_output_id == output.id,
                        ExportArtifact.export_status.in_(("uploaded", "published")),
                    )
                ).scalars().first()
                if output is not None
                else None
            )
            if output is not None and export is not None:
                set_pipeline_stage(job, "long_form_render", "succeeded")
                set_pipeline_stage(job, "long_form_upload", "succeeded")
                db.commit()
                return {
                    "render_job_id": str(render_job.id),
                    "candidate_id": str(candidate_id),
                    "status": "replayed",
                    "elapsed_seconds": 0.0,
                    "error": None,
                    "kind": "long_form",
                }
            transition(db, render_job, RenderJobStatus.RETRYING.value, reason="summary_export_missing")
            transition(
                db,
                render_job,
                RenderJobStatus.RENDERING.value,
                reason="summary_export_recovery_started",
            )
            render_job.error = None
            render_job.finished_at = None
            render_job.retry_count += 1
        elif render_job is not None:
            if render_job.status != RenderJobStatus.RENDERING.value:
                if render_job.status == RenderJobStatus.FAILED.value:
                    transition(
                        db,
                        render_job,
                        RenderJobStatus.RETRYING.value,
                        reason="summary_render_retry",
                    )
                transition(
                    db,
                    render_job,
                    RenderJobStatus.RENDERING.value,
                    reason="summary_render_started",
                )
            render_job.error = None
            render_job.finished_at = None
            render_job.retry_count += 1
        else:
            render_job = RenderJob(
                id=render_job_id,
                job_id=job.id,
                tenant_id=job.tenant_id,
                candidate_id=candidate_id,
                pipeline="long_form",
                platform="long_form",
                status=RenderJobStatus.QUEUED.value,
                settings={
                    "kind": "long_form",
                    "target_duration_s": summary_plan.target_duration_s,
                    "planned_duration_s": summary_plan.planned_duration_s,
                    "segments": [segment.model_dump(mode="json") for segment in segments],
                },
                idempotency_key=render_idempotency_key(
                    candidate_id=candidate_id,
                    variant_id="long_form",
                    render_style="long_form",
                    plan_version=plan.version,
                ),
            )
            db.add(render_job)
            db.flush()
            transition(
                db,
                render_job,
                RenderJobStatus.RENDERING.value,
                reason="summary_render_started",
            )
        set_pipeline_stage(job, "long_form_render", "running")
        set_pipeline_stage(job, "long_form_upload", "queued")
        db.commit()
        render_job_id_str = str(render_job.id)

    started = time.monotonic()
    output_path = output_dir / "match_highlights.mp4"
    try:
        actual_duration_s = _render_summary_video(
            source_uri=source_uri,
            segments=segments,
            output_path=output_path,
        )
        expected_duration_s = summary_plan.planned_duration_s or sum(
            segment.end_s - segment.start_s for segment in segments
        )
        duration_tolerance_s = max(2.0, expected_duration_s * 0.02)
        if abs(actual_duration_s - expected_duration_s) > duration_tolerance_s:
            raise RuntimeError(
                f"summary duration {actual_duration_s:.1f}s differs from planned "
                f"{expected_duration_s:.1f}s by more than {duration_tolerance_s:.1f}s"
            )
        elapsed = time.monotonic() - started
        result = RenderExecutionResult(
            render_job_id=render_job_id_str,
            candidate_id=str(candidate_id),
            status="succeeded",
            output_path=str(output_path),
            bytes=output_path.stat().st_size,
            duration_s=actual_duration_s,
            renderer="ffmpeg_basic",
            command=["ffmpeg"],
            elapsed_seconds=elapsed,
        )
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()
            render_job = db.get(RenderJob, uuid.UUID(render_job_id_str))
            if render_job is None:
                raise RuntimeError("Long-form RenderJob disappeared before persistence")
            persist_render_export(
                db,
                job=job,
                render_job=render_job,
                candidate_id=candidate_id,
                platform="long_form",
                aspect_ratio="16:9",
                duration_s=actual_duration_s,
                content_bytes=result.bytes or output_path.stat().st_size,
                local_path=output_path,
                kind="long_form",
                filename="match_highlights.mp4",
                output_metadata={
                    "kind": "long_form",
                    "format": "mp4",
                    "summary_minutes": round(summary_plan.target_duration_s / 60),
                    "target_duration_s": summary_plan.target_duration_s,
                    "planned_duration_s": summary_plan.planned_duration_s,
                    "actual_duration_s": actual_duration_s,
                },
                artifact_metadata={
                    "summary_minutes": round(summary_plan.target_duration_s / 60),
                    "target_duration_s": summary_plan.target_duration_s,
                    "planned_duration_s": summary_plan.planned_duration_s,
                    "actual_duration_s": actual_duration_s,
                },
            )
            set_pipeline_stage(job, "long_form_render", "succeeded")
            set_pipeline_stage(job, "long_form_upload", "succeeded")
            db.commit()
        return {
            "render_job_id": render_job_id_str,
            "candidate_id": str(candidate_id),
            "status": "succeeded",
            "elapsed_seconds": elapsed,
            "duration_s": actual_duration_s,
            "error": None,
            "kind": "long_form",
        }
    except Exception as exc:
        with SessionLocal() as db:
            render_job = db.get(RenderJob, uuid.UUID(render_job_id_str))
            job = db.get(Job, job_id)
            if job is not None:
                set_pipeline_stage(job, "long_form_render", "failed", error=str(exc))
                set_pipeline_stage(job, "long_form_upload", "failed", error=str(exc))
            if render_job is not None and render_job.status != RenderJobStatus.FAILED.value:
                if render_job.status == RenderJobStatus.RENDERING.value:
                    transition(
                        db,
                        render_job,
                        RenderJobStatus.FAILED.value,
                        reason=f"summary render failed: {exc}",
                    )
                render_job.status = RenderJobStatus.FAILED.value
                render_job.error = f"long-form summary failed: {exc}"
                render_job.finished_at = datetime.now(timezone.utc)
            db.commit()
        raise RuntimeError(f"Failed to render or persist long-form summary: {exc}") from exc


def _render_summary_video(*, source_uri: str, segments: list, output_path: Path) -> float:
    """Render the persisted summary segments sequentially into a playable MP4."""
    source = str(source_uri)
    audio_probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            source,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    has_audio = bool(audio_probe.stdout.strip())
    filters = []
    concat_inputs = []
    for index, segment in enumerate(segments):
        start = float(segment.start_s)
        end = float(segment.end_s)
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise ValueError(f"Invalid summary segment window: {start}..{end}")
        filters.append(
            f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS,"
            f"scale=1280:720:force_original_aspect_ratio=decrease,"
            f"pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{index}]"
        )
        concat_inputs.append(f"[v{index}]")
        if has_audio:
            filters.append(
                f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{index}]"
            )
            concat_inputs.append(f"[a{index}]")
    if has_audio:
        filters.append(
            f"{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=1[outv][outa]"
        )
    else:
        filters.append(
            f"{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=0[outv]"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-i",
        source,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[outv]",
    ]
    if has_audio:
        command.extend(["-map", "[outa]", "-c:a", "aac", "-b:a", "128k"])
    command.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    subprocess.run(command, capture_output=True, text=True, check=True, timeout=3600)
    if not output_path.is_file() or output_path.stat().st_size <= 0:
        raise RuntimeError("FFmpeg produced an empty long-form summary")
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    duration_s = float(probe.stdout.strip())
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise RuntimeError("FFprobe could not verify long-form summary duration")
    return duration_s


def _render_one_manifest(
    *,
    manifest: RenderManifest,
    output_dir: Path,
    job_id_str: str,
) -> dict:
    """Execute a single FFmpeg render.

    The caller runs manifests sequentially and persists each successful
    artifact before invoking this function for the next manifest.

    After a successful render, the C2PA v2.3 manifest is computed and
    embedded into the MP4 as metadata (fast remux, no re-encode). The
    embedded file replaces the original render output so the stored
    artifact is self-authenticating.
    """
    log.info(
        "render_worker: render start candidate=%s platform=%s",
        manifest.candidate_id,
        manifest.platform,
    )
    try:
        result = render_clip(manifest, output_dir=output_dir, timeout_s=300.0)

        # If render succeeded, apply forensic watermark then embed C2PA
        if result.status == "succeeded" and result.output_path:
            try:
                _embed_forensic_watermark(manifest, result)
            except Exception as fw_exc:
                # Forensic watermark is non-critical — log and proceed
                log.warning(
                    "render_worker: forensic watermark skipped for candidate=%s: %s",
                    manifest.candidate_id,
                    fw_exc,
                )

            try:
                _embed_c2pa_manifest(manifest, result)
            except Exception as c2pa_exc:
                # C2PA embedding is non-critical — log and proceed without it
                log.warning(
                    "render_worker: C2PA embedding skipped for candidate=%s: %s",
                    manifest.candidate_id,
                    c2pa_exc,
                )

        return {
            "render_job_id": manifest.render_job_id,
            "candidate_id": manifest.candidate_id,
            "status": result.status,
            "output_path": result.output_path,
            "bytes": result.bytes,
            "duration_s": result.duration_s,
            "elapsed_seconds": result.elapsed_seconds,
            "command": result.command,
            "error": result.error,
        }
    except Exception as exc:
        log.exception(
            "render_worker: render crash candidate=%s job=%s",
            manifest.candidate_id,
            job_id_str,
        )
        return {
            "render_job_id": manifest.render_job_id,
            "candidate_id": manifest.candidate_id,
            "status": "failed",
            "output_path": None,
            "bytes": None,
            "duration_s": None,
            "elapsed_seconds": 0.0,
            "command": [],
            "error": str(exc),
        }


def _embed_forensic_watermark(
    manifest: RenderManifest,
    result: RenderExecutionResult,
) -> None:
    """Embed invisible forensic watermark in the rendered clip.

    This is called inside the thread pool worker after a successful
    render, BEFORE C2PA embedding (so the content hash covers the
    watermarked file).

    The watermark encodes the tenant_id, candidate_id, and timestamp
    in a luminance-based pattern that survives re-encoding and moderate
    cropping.

    Failures are non-fatal — the clip is usable without it.
    """
    if not manifest.watermark_forensic:
        return
    output_path = result.output_path
    if not output_path:
        return

    try:
        from api.services.watermarking.forensic import ForensicWatermarker

        import tempfile
        import os

        wm = ForensicWatermarker()
        fd, tmp_path = tempfile.mkstemp(
            suffix=".forensic.mp4",
            prefix="wm_",
            dir=os.path.dirname(output_path),
        )
        os.close(fd)

        embed_result = wm.embed(
            input_path=output_path,
            output_path=tmp_path,
            tenant_id=manifest.tenant_id,
            clip_id=manifest.candidate_id,
        )

        if embed_result.success:
            import shutil

            shutil.move(tmp_path, output_path)
            # Update result with new size
            new_size = os.path.getsize(output_path)
            result.bytes = new_size
            log.info(
                "forensic_wm: embedded in candidate=%s frames=%d",
                manifest.candidate_id,
                embed_result.frames_watermarked,
            )
        else:
            # Cleanup temp file on failure
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            log.warning(
                "forensic_wm: skip candidate=%s reason=%s",
                manifest.candidate_id,
                embed_result.error,
            )
    except ImportError:
        log.debug("forensic_wm: OpenCV not available — skipping")
    except Exception as exc:
        log.warning(
            "forensic_wm: unexpected error for candidate=%s: %s",
            manifest.candidate_id,
            exc,
        )


def _embed_c2pa_manifest(
    manifest: RenderManifest,
    result: RenderExecutionResult,
) -> None:
    """Build + embed C2PA v2.3 manifest into the rendered MP4.

    This is called inside the thread pool worker after a successful
    render. It:
      1. Computes the sha256 content hash of the rendered file
      2. Builds a RenderAssertion with the content hash
      3. Signs the assertion → ProvenanceManifest
      4. Embeds the manifest in the MP4 using FFmpeg remux
      5. Replaces the original file with the C2PA-embedded copy

    Failures are non-fatal (the clip is still usable, just without
    embedded provenance).
    """
    import hashlib
    import os
    import shutil

    from api.services.c2pa import embed_manifest as c2pa_embed

    output_path = result.output_path
    if not output_path:
        return

    # 1. Compute content hash of the rendered file
    sha = hashlib.sha256()
    with open(output_path, "rb") as f:
        while True:
            chunk = f.read(8 * 1024 * 1024)  # 8 MB
            if not chunk:
                break
            sha.update(chunk)
    content_hash = sha.hexdigest()

    # 2. Build assertion + sign
    try:
        signer = ProvSigner.from_env()
    except RuntimeError:
        log.debug("c2pa_embed: ProvSigner not configured — skipping")
        return

    assertion = assertion_from_manifest(manifest)
    assertion.content_hash = content_hash

    pv_manifest = signer.sign_manifest(assertion, content_hash=content_hash)

    # 3. Embed manifest in MP4
    embed_result = c2pa_embed(
        mp4_path=output_path,
        manifest_json=pv_manifest.model_dump(mode="json"),
        manifest_url=None,  # sidecar URL set by exports router
    )

    if embed_result.success and embed_result.output_path:
        # 4. Replace original with C2PA-embedded copy
        embedded_path = embed_result.output_path
        shutil.move(embedded_path, output_path)

        # Update result with new file size
        new_size = os.path.getsize(output_path)
        result.bytes = new_size
        result.output_path = output_path

        log.info(
            "c2pa_embed: embedded C2PA v2.3 manifest in %s content_hash=%s",
            manifest.candidate_id,
            content_hash[:16],
        )
    else:
        log.warning(
            "c2pa_embed: embedding failed for %s: %s",
            manifest.candidate_id,
            embed_result.error,
        )


def _record_pipeline_timing(
    *,
    job_id: uuid.UUID,
    build_result: ManifestBuildResult,
    render_tasks: list[dict],
    base_results: list[dict],
    completed_results: list[dict],
) -> None:
    """Record per-stage pipeline timing on the Job row.

    This runs in its own DB session so it doesn't interfere with the
    render persistence session. Failures are logged but not propagated
    (timing is informational, not critical).
    """
    try:
        all_results = base_results + completed_results
        elapsed_times = [
            t.get("elapsed_seconds", 0.0)
            for t in all_results
            if t.get("elapsed_seconds") is not None
        ]
        now_iso = datetime.now(timezone.utc).isoformat()

        timing = {
            "render_batch_started": now_iso,
            "render_batch_completed": now_iso,
            "render_count": len(build_result.manifests),
            "render_total_count": len(build_result.manifests),
            "render_persisted_count": sum(
                1
                for task in all_results
                if task.get("status") in {"succeeded", "replayed"}
            ),
            "render_parallel_count": len(render_tasks),
            "render_total_elapsed_s": sum(elapsed_times) if elapsed_times else 0.0,
            "render_max_elapsed_s": max(elapsed_times) if elapsed_times else 0.0,
            "render_avg_elapsed_s": (
                sum(elapsed_times) / len(elapsed_times) if elapsed_times else 0.0
            ),
        }

        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalars().first()
            if job is not None:
                existing = job.pipeline_timing or {}
                existing.update(timing)
                job.pipeline_timing = existing
                db.commit()
                log.info(
                    "pipeline_timing: job=%s timing=%s",
                    job_id,
                    timing,
                )
    except Exception:
        log.exception("pipeline_timing: failed to record timing for job=%s", job_id)
