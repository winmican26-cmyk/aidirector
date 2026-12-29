"""RQ scene-analysis worker — local-dev equivalent of modal_app.py:run_scene_analysis.

Called by RQ when a job is dequeued from q:cv. The function is registered
by name so the `rq worker` process resolves it the same way as the Modal
cron bridge.

Payload contract (dict):
    job_id  str  — UUID of the Job row to analyse

Returns a summary dict (stored in rq Job.result for polling).

Pipeline:
  1. Load Job + Upload from DB
  2. Download source file from R2 → /tmp/
  3. Run OmegaClips intelligence → Scene + ClipCandidate rows
  4. Call Director Agent LLM (or deterministic fallback) → DirectorPlan
  5. Persist Scene, ClipCandidate, and DirectorPlan rows
  6. Persist the downloadable long-form summary
  7. Enqueue selected clip renders to q:render-cpu
  8. The render worker marks the job succeeded after all exports persist
"""

from __future__ import annotations

import logging
import math
import subprocess
import uuid as _uuid
from pathlib import Path

import sentry_sdk
from sqlalchemy import select
from rq import Callback, Retry

from api.config import get_settings
from api.db import SessionLocal
from api.models import (
    ClipCandidate,
    DirectorPlan as DirectorPlanModel,
    ExportArtifact,
    Job,
    JobStatus,
    RenderJob,
    RenderJobStatus,
    RenderOutput,
    Upload,
    UsageEventType,
)
from api.services.queue import queue_for
from api.services.state_transitions import transition
from api.services.usage_events import emit_usage_event
from workers.job_callbacks import mark_job_failed, mark_job_retrying

log = logging.getLogger(__name__)


def run_analysis(payload: dict) -> dict:
    """Entry point for RQ. `payload` matches the contract in the module docstring."""
    settings = get_settings()
    if settings.sentry_dsn:
        sentry_sdk.init(dsn=settings.sentry_dsn, environment=settings.env)

    job_id: str = payload["job_id"]
    log.info("scene_analysis: job=%s starting", job_id)

    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
        if job is None:
            log.error("scene_analysis: job %s not found", job_id)
            raise ValueError(f"job {job_id} not found")

        if job.status == JobStatus.SUCCEEDED.value:
            return {"job_id": job_id, "status": "complete", "already_complete": True}
        if job.status in {JobStatus.FAILED.value, JobStatus.CANCELLED.value}:
            raise RuntimeError(f"cannot run analysis for terminal job status {job.status}")

        upload = db.execute(select(Upload).where(Upload.id == job.upload_id)).scalar_one_or_none()
        if upload is None:
            raise ValueError(f"upload not found for job {job_id}")

        transition(db, job, JobStatus.RUNNING.value, reason="scene_analysis_attempt_started")
        job.error = None
        job.finished_at = None
        db.commit()
        source_key = upload.r2_key
        tenant_id = str(job.tenant_id)

    # Download source file from R2
    import tempfile

    tmp_dir = Path(tempfile.mkdtemp())
    source_path = tmp_dir / (Path(source_key).name or "source.mp4")
    omega_workspace: Path | None = None

    try:
        from api.services import r2 as r2_svc

        if r2_svc.is_r2_configured():
            log.info("scene_analysis: downloading source from R2 key=%s", source_key)
            import boto3

            client = boto3.client(
                "s3",
                endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
                aws_access_key_id=settings.r2_access_key_id,
                aws_secret_access_key=settings.r2_secret_access_key,
            )
            client.download_file(settings.r2_bucket, source_key, str(source_path))
        else:
            raise RuntimeError("R2 is not configured; refusing to create synthetic candidates")

        # Run OmegaClips FI-1→FI-13 intelligence
        candidates, long_form_path, long_form_duration_s, omega_workspace = _run_omega_clips(
            job_id,
            source_path,
            log,
            content_type=upload.sport,
            intent=job.intent,
        )
        with SessionLocal() as db:
            _reuse_existing_candidate_ids(db, job_id, candidates)
        for candidate in candidates:
            candidate.setdefault("candidate_id", _candidate_id(job_id, candidate))

        # Run Director Agent LLM (or deterministic fallback)
        director_plan = _run_director_agent(
            job_id, candidates, log, content_type=upload.sport, tenant_id=tenant_id
        )
        candidate_ids = {clip["candidate_id"] for clip in candidates}
        planned_ids = {
            clip.get("candidate_id")
            for clip in director_plan.get("selected_clips", [])
            if clip.get("candidate_id") in candidate_ids
        }
        selection_source = director_plan.get("selection_source", "director_llm")
        if not planned_ids:
            selection_source = "deterministic_fallback"
        for clip in candidates:
            clip["selection_source"] = selection_source
            if selection_source == "deterministic_fallback":
                clip["selection_fallback_reason"] = director_plan.get(
                    "fallback_reason", "director did not return valid candidate selections"
                )

        # Persist analysis rows and the long-form export before queueing clips.
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()

            # 1. Persist scenes + clip candidates
            _persist_analysis_result(db, job=job, candidates=candidates, log=log)
            db.flush()
            candidate = db.execute(
                select(ClipCandidate)
                .where(ClipCandidate.job_id == job.id, ClipCandidate.tenant_id == job.tenant_id)
                .order_by(ClipCandidate.created_at)
                .limit(1)
            ).scalar_one_or_none()
            if candidate is None:
                raise RuntimeError("OmegaClips produced no persisted clip candidate for its summary")

            long_form_id = _uuid.uuid5(job.id, "long-form-summary")
            long_form_render = db.get(RenderJob, long_form_id)
            if long_form_render is None:
                long_form_render = RenderJob(
                    id=long_form_id,
                    job_id=job.id,
                    tenant_id=job.tenant_id,
                    candidate_id=candidate.id,
                    pipeline="long_form",
                    platform="long_form",
                    status=RenderJobStatus.QUEUED.value,
                    settings={
                        "kind": "long_form",
                        "summary_minutes": _summary_minutes(job.intent),
                        "target_duration_s": _summary_minutes(job.intent) * 60,
                    },
                    idempotency_key=None,
                )
                db.add(long_form_render)
                db.flush()
            else:
                long_form_render.candidate_id = candidate.id
                long_form_render.settings = {
                    "kind": "long_form",
                    "summary_minutes": _summary_minutes(job.intent),
                    "target_duration_s": _summary_minutes(job.intent) * 60,
                }

            existing_summary_output = db.execute(
                select(RenderOutput).where(RenderOutput.render_job_id == long_form_render.id)
            ).scalar_one_or_none()
            existing_summary_export = (
                db.execute(
                    select(ExportArtifact).where(
                        ExportArtifact.render_output_id == existing_summary_output.id,
                        ExportArtifact.export_status.in_(("uploaded", "published")),
                    )
                ).scalar_one_or_none()
                if existing_summary_output is not None
                else None
            )
            summary_already_persisted = (
                long_form_render.status == RenderJobStatus.SUCCEEDED.value
                and existing_summary_output is not None
                and existing_summary_export is not None
            )
            if not summary_already_persisted:
                if long_form_render.status == RenderJobStatus.FAILED.value:
                    transition(
                        db,
                        long_form_render,
                        RenderJobStatus.RETRYING.value,
                        reason="long_form_retry",
                    )
                elif long_form_render.status == RenderJobStatus.SUCCEEDED.value:
                    transition(
                        db,
                        long_form_render,
                        RenderJobStatus.RETRYING.value,
                        reason="long_form_export_missing",
                    )
                transition(
                    db,
                    long_form_render,
                    RenderJobStatus.RENDERING.value,
                    reason="long_form_started",
                )
            from api.services.render_output_persistence import persist_render_export

            target_duration_s = _summary_minutes(job.intent) * 60
            if not summary_already_persisted:
                persist_render_export(
                    db,
                    job=job,
                    render_job=long_form_render,
                    candidate_id=candidate.id,
                    platform="long_form",
                    aspect_ratio="16:9",
                    duration_s=long_form_duration_s or target_duration_s,
                    content_bytes=long_form_path.stat().st_size,
                    local_path=long_form_path,
                    kind="long_form",
                    filename="match_highlights.mp4",
                    output_metadata={
                        "format": "mp4",
                        "summary_minutes": _summary_minutes(job.intent),
                        "target_duration_s": target_duration_s,
                    },
                    artifact_metadata={
                        "summary_minutes": _summary_minutes(job.intent),
                        "target_duration_s": target_duration_s,
                    },
                )

            # 2. Persist a DirectorPlan row so the render worker can read it
            candidate_ids = {clip["candidate_id"] for clip in candidates}
            selected = [
                clip
                for clip in director_plan.get("selected_clips", [])
                if clip.get("candidate_id") in candidate_ids
            ]
            if not selected:
                selected = candidates[:6]
                selection_source = "deterministic_fallback"
            try:
                from api.services.llm_orchestrator import orchestrator_model_name

                _llm_model = (
                    "deterministic_top_score_fallback"
                    if selection_source == "deterministic_fallback"
                    else orchestrator_model_name(settings)
                )
            except Exception:
                _llm_model = "deepseek-chat"
            plan_entry = DirectorPlanModel(
                id=_uuid.uuid5(job.id, "director-plan"),
                job_id=job.id,
                tenant_id=job.tenant_id,
                model=_llm_model,
                prompt_version="v1",
                plan_json={
                    "version": "1",
                    "upload_id": str(job.upload_id),
                    "job_id": str(job.id),
                    "model": _llm_model,
                    "prompt_version": "v1",
                    "platform_targets": [
                        "youtube_shorts",
                        "tiktok",
                        "instagram_reels",
                    ],
                    "selected_candidates": [
                        {
                            "candidate_id": clip.get("candidate_id", f"stub-{i}"),
                            "reason_selected": clip.get("rationale", "selected by match analysis"),
                            "duration": max(
                                0.1,
                                float(clip.get("end_s", 15.0))
                                - float(clip.get("start_s", 0.0)),
                            ),
                            "clip_start": float(clip.get("start_s", 0.0)),
                            "clip_end": float(clip.get("end_s", 15.0)),
                            "confidence_score": _normalized_score(clip, "confidence_score"),
                            "quality_score": _normalized_score(clip, "quality_score"),
                            "platform_score": _normalized_score(clip, "platform_score"),
                            "pacing": "medium",
                            "caption_style": "sports_hype",
                            "crop_strategy": "smart",
                            "render_style": "ffmpeg_basic",
                            "hook_options": [],
                            "variants": [
                                {
                                    "platform": "youtube_shorts",
                                    "aspect_ratio": "9:16",
                                    "duration_cap": 60.0,
                                    "caption_safe_zone": True,
                                    "watermark": False,
                                    "variant_id": "yt-shorts-v1",
                                },
                                {
                                    "platform": "tiktok",
                                    "aspect_ratio": "9:16",
                                    "duration_cap": 60.0,
                                    "caption_safe_zone": True,
                                    "watermark": False,
                                    "variant_id": "tt-v1",
                                },
                                {
                                    "platform": "instagram_reels",
                                    "aspect_ratio": "9:16",
                                    "duration_cap": 90.0,
                                    "caption_safe_zone": True,
                                    "watermark": False,
                                    "variant_id": "ig-v1",
                                },
                            ],
                        }
                        for i, clip in enumerate(selected)
                    ],
                    "cost_estimate_cents": len(selected) * 9,
                },
            )
            from api.schemas.director_plan import DirectorPlan as DirectorPlanContract

            DirectorPlanContract.model_validate(plan_entry.plan_json)
            existing_plan = db.get(DirectorPlanModel, plan_entry.id)
            if existing_plan is None:
                db.add(plan_entry)
            else:
                existing_plan.model = plan_entry.model
                existing_plan.prompt_version = plan_entry.prompt_version
                existing_plan.plan_json = plan_entry.plan_json
            db.flush()
            emit_usage_event(
                db,
                tenant_id=job.tenant_id,
                upload_id=job.upload_id,
                job_id=job.id,
                event_type=UsageEventType.ANALYSIS_COMPLETED,
                quantity=float(len(candidates)),
                unit="candidate",
                metadata={
                    "candidate_count": len(candidates),
                    "detection_source": candidates[0].get("truth_source", "unknown"),
                    "selection_source": selection_source,
                },
            )

            db.commit()

            # One stable RQ task renders every selected candidate/platform variant.
            render_queue = queue_for("render-cpu")
            render_rq_id = f"render-batch-{job_id}-{job.retry_count}"
            existing_batch = render_queue.fetch_job(render_rq_id)
            existing_status = (
                getattr(existing_batch.get_status(refresh=True), "value", None)
                if existing_batch is not None
                else None
            )
            if existing_status not in {"queued", "started", "deferred", "scheduled", "finished"}:
                render_queue.enqueue(
                    "workers.render_worker.execute_render_job",
                    {
                        "job_id": job_id,
                        "source_uri": source_key,
                    },
                    job_id=render_rq_id,
                    job_timeout=3600,
                    result_ttl=86400,
                    retry=Retry(max=3, interval=[30, 120, 300]),
                    on_failure=Callback(mark_job_failed, timeout=30),
                )
            log.info(
                "scene_analysis: job=%s complete; %d clips queued for render",
                job_id,
                len(selected),
            )

        return {"job_id": job_id, "status": "rendering", "clips_queued": len(selected)}

    except Exception as exc:
        log.exception("scene_analysis: job=%s failed", job_id)
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
            if job:
                db.rollback()
                mark_job_retrying(job_id, str(exc))
        raise
    finally:
        import shutil

        shutil.rmtree(tmp_dir, ignore_errors=True)
        if omega_workspace is not None:
            shutil.rmtree(omega_workspace, ignore_errors=True)


def _persist_analysis_result(
    db,
    *,
    job,
    candidates: list[dict],
    log,
) -> None:
    """Persist every Scene + ClipCandidate produced by OmegaClips.

    A partial analysis is not a valid successful job: silently dropping a
    candidate makes ranking and audit results impossible to trust.
    """
    import uuid as _uuid

    from api.models import ClipCandidate, Scene

    scenes_written = 0
    candidates_written = 0
    for i, c in enumerate(candidates):
        candidate_id = _uuid.UUID(c.get("candidate_id") or _candidate_id(str(job.id), c))
        t_start = float(c.get("start_s", c.get("t_start", i * 30.0)))
        t_end = float(c.get("end_s", c.get("t_end", i * 30.0 + 15.0)))
        scene_id = _uuid.uuid5(job.id, f"scene:{candidate_id}")
        scene = db.get(Scene, scene_id)
        if scene is None:
            scene = Scene(
                id=scene_id,
                job_id=job.id,
                tenant_id=job.tenant_id,
                t_start=t_start,
                t_end=t_end,
                kind=c.get("kind", c.get("label", "highlight")),
                arc_position=c.get("arc_position", "climax"),
                intensity=float(c.get("intensity", c.get("fi_score", 7.0)) / 10.0),
                importance=float(c.get("importance", c.get("fi_score", 7.0)) / 10.0),
                signals=c.get("signals", {"source": "omega_clips"}),
            )
            db.add(scene)
            scenes_written += 1
        else:
            scene.t_start = t_start
            scene.t_end = t_end
            scene.kind = c.get("kind", c.get("label", "highlight"))
            scene.signals = c.get("signals", {"source": "omega_clips"})
        db.flush()

        scores = dict(c.get("scores") or {})
        scores.update(
            {
                "detection_source": c.get("truth_source", "unknown"),
                "detection_fallback_reason": c.get("truth_fallback_reason"),
                "event_source": c.get("event_source"),
                "selection_source": c.get("selection_source", "director_llm"),
                "selection_fallback_reason": c.get("selection_fallback_reason"),
            }
        )
        candidate = db.get(ClipCandidate, candidate_id)
        if candidate is None:
            candidate = ClipCandidate(
                id=candidate_id,
                job_id=job.id,
                tenant_id=job.tenant_id,
                scene_id=scene.id,
                t_start=t_start,
                t_end=t_end,
                confidence_score=_normalized_score(c, "confidence_score"),
                quality_score=_normalized_score(c, "quality_score"),
                platform_score=_normalized_score(c, "platform_score"),
                scores=scores,
            )
            db.add(candidate)
            candidates_written += 1
        else:
            candidate.scene_id = scene.id
            candidate.t_start = t_start
            candidate.t_end = t_end
            candidate.confidence_score = _normalized_score(c, "confidence_score")
            candidate.quality_score = _normalized_score(c, "quality_score")
            candidate.platform_score = _normalized_score(c, "platform_score")
            candidate.scores = scores
        if c.get("rationale"):
            candidate.rationale = str(c["rationale"])

    log.info(
        "scene_analysis: persisted %d scenes, %d candidates for job=%s",
        scenes_written,
        candidates_written,
        job.id,
    )


def _candidate_id(job_id: str, candidate: dict) -> str:
    import uuid

    start = float(candidate.get("start_s", candidate.get("t_start", 0.0)))
    end = float(candidate.get("end_s", candidate.get("t_end", 0.0)))
    event_id = str(candidate.get("event_id") or "")
    label = str(candidate.get("label") or candidate.get("kind") or "highlight")
    return str(
        uuid.uuid5(
            uuid.UUID(job_id),
            f"clip:{start:.3f}:{end:.3f}:{label}:{event_id}",
        )
    )


def _reuse_existing_candidate_ids(db, job_id: str, candidates: list[dict]) -> None:
    """Keep legacy candidate IDs when a retry rediscovers the same moments."""
    from api.models import ClipCandidate, Scene

    existing = (
        db.execute(select(ClipCandidate).where(ClipCandidate.job_id == _uuid.UUID(job_id)))
        .scalars()
        .all()
    )
    if not existing:
        return
    scene_ids = {row.scene_id for row in existing if row.scene_id is not None}
    scenes = (
        db.execute(select(Scene).where(Scene.id.in_(scene_ids))).scalars().all()
        if scene_ids
        else []
    )
    kinds = {scene.id: scene.kind for scene in scenes}
    by_signature: dict[tuple[float, float, str], list[ClipCandidate]] = {}
    for row in existing:
        signature = (
            round(float(row.t_start), 3),
            round(float(row.t_end), 3),
            str(kinds.get(row.scene_id) or "highlight").lower(),
        )
        by_signature.setdefault(signature, []).append(row)

    for candidate in candidates:
        candidate_id = candidate.get("candidate_id")
        if candidate_id:
            try:
                existing_candidate_id = _uuid.UUID(str(candidate_id))
            except (TypeError, ValueError):
                existing_candidate_id = None
            if existing_candidate_id and db.get(ClipCandidate, existing_candidate_id):
                continue
        label = str(candidate.get("label") or candidate.get("kind") or "highlight").lower()
        signature = (
            round(float(candidate.get("start_s", candidate.get("t_start", 0.0))), 3),
            round(float(candidate.get("end_s", candidate.get("t_end", 0.0))), 3),
            label,
        )
        matches = by_signature.get(signature)
        if matches:
            candidate["candidate_id"] = str(matches.pop(0).id)


def _resolve_intel_path() -> Path:
    import os
    candidates: list[Path] = []
    for var in ("OMEGA_CLIPS_PATH", "INTEL_PATH"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]).expanduser())
    candidates += [Path("/app/intel"), Path("/app/packages/intel"), Path("/intel")]
    here = Path(__file__).resolve()
    for ancestor in here.parents:
        candidates += [ancestor / "packages" / "intel", ancestor / "intel"]
    candidates += [Path.cwd() / "packages" / "intel", Path.cwd() / "intel"]
    seen: set[Path] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        if (cand / "football_pipeline" / "__init__.py").is_file():
            return cand
    raise RuntimeError("OmegaClips intel not found: no football_pipeline/__init__.py under " + ", ".join(str(c) for c in seen))


def _summary_minutes(intent: str) -> int:
    suffix = intent.removeprefix("analyze_summary_")
    return int(suffix) if suffix in {"4", "10", "20", "30"} else 20


def _normalized_score(clip: dict, key: str) -> float:
    value = float(clip.get(key, clip.get("fi_score", 7.0)))
    if value > 1:
        value /= 10.0
    return min(1.0, max(0.0, value))


def _summary_target_range(intent: str, source_duration_s: float | None = None) -> tuple[float, float]:
    target_s = float(_summary_minutes(intent) * 60); target_s = min(target_s, max(60.0, target_s * source_duration_s / 5400.0)) if source_duration_s and source_duration_s < 2400 else target_s
    return target_s, target_s + 120.0


def _run_omega_clips(
    job_id: str,
    source_path,
    log,
    content_type: str = "football",
    intent: str = "analyze_summary_20",
) -> tuple[list[dict], Path, float | None, Path]:
    """Run OmegaClips FI-1→FI-13 and normalize its event artifact."""
    if content_type == "podcast":
        raise RuntimeError("Podcast analysis requires a diarization/transcription adapter")
    if source_path is None:
        raise RuntimeError("OmegaClips requires a downloaded source video")

    import json
    import tempfile

    intel_path = _resolve_intel_path()
    if str(intel_path) not in __import__("sys").path:
        __import__("sys").path.insert(0, str(intel_path))
    from football_pipeline.config import PipelineConfig
    from football_pipeline.orchestrator import FootballPipelineOrchestrator

    workspace = Path(tempfile.mkdtemp(prefix=f"aidirector_omega_{job_id}_"))
    target_duration_s, target_duration_max_s = _summary_target_range(intent)
    config = PipelineConfig(
        explicit_input_path=str(source_path),
        workspace_dir=workspace,
        pipeline_execution_mode="allow_fallback",
        strict_real_blocks_synthetic_generation=True,
        strict_real_blocks_reconstructed_outputs=True,
        final_render_export_enabled=True,
        long_form_enabled=True,
        long_form_target_duration_min_sec=float(target_duration_s),
        long_form_target_duration_max_sec=target_duration_max_s,
        render_execution_enabled=True,
        publishing_layer_enabled=False,
        direct_publishing_enabled=False,
    )
    result = FootballPipelineOrchestrator(cfg=config).run_full_pipeline(
        str(source_path), job_id=job_id, job_dir=workspace / job_id
    )
    if result.get("status") != "complete":
        log.error("omega_result job=%s result=%r", job_id, result); raise RuntimeError(f"OmegaClips failed: {result.get('error', result.get('blockers'))}")

    try:
        artifact = workspace / job_id / "debug" / "highlight_packaging_summary.json"
        if not artifact.exists():
            raise RuntimeError("OmegaClips did not produce highlight packaging output")
        packaging = json.loads(artifact.read_text(encoding="utf-8"))
        events = packaging.get("events", [])
        if not events:
            raise RuntimeError("OmegaClips produced no highlight candidates")
        truth_report_path = workspace / job_id / "truth_source_summary.json"
        truth_report = (
            json.loads(truth_report_path.read_text(encoding="utf-8"))
            if truth_report_path.is_file()
            else {}
        )
        truth_source, truth_fallback_reason = _event_detection_provenance(
            result,
            truth_report,
        )
        _require_publishable_detection(truth_source, truth_fallback_reason)
        log.info("scene_analysis: OmegaClips returned %d candidates for job=%s", len(events), job_id)
        result_path = Path(str(result.get("long_form_output") or ""))
        if result_path.is_file():
            long_form_path = result_path
        else:
            long_form_candidates = list(
                (workspace / job_id).rglob("match_highlights.mp4")
            ) + list((Path(source_path).parent / "long_form").glob("match_highlights.mp4"))
            if not long_form_candidates:
                raise RuntimeError("OmegaClips did not produce long_form/match_highlights.mp4")
            long_form_path = long_form_candidates[0]
        duration_value = result.get("long_form_duration_sec")
        long_form_duration_s = (
            float(duration_value) if isinstance(duration_value, (int, float)) else None
        )
        if long_form_duration_s is None or long_form_duration_s <= 0:
            long_form_duration_s = _probe_video_duration(long_form_path)
        target_min_s, target_max_s = _summary_target_range(intent); _src_dur = float(result.get("duration_sec") or 0); target_min_s = min(target_min_s, _src_dur) if _src_dur > 0 else target_min_s; target_max_s = max(target_min_s, min(target_max_s, _src_dur + 120.0)) if _src_dur > 0 else target_max_s
        if (
            not math.isfinite(long_form_duration_s)
            or long_form_duration_s < min(target_min_s - 5, 10.0)
            or long_form_duration_s > target_max_s + 5
        ):
            raise RuntimeError(
                f"Long-form output duration {long_form_duration_s:.1f}s is outside the "
                f"requested {_summary_minutes(intent)} minute target range "
                f"({target_min_s:.0f}-{target_max_s:.0f}s)"
            )
        log.info(
            "scene_analysis: long-form summary ready path=%s target_minutes=%d",
            long_form_path,
            _summary_minutes(intent),
        )
        candidates = []
        video_duration = float(result.get("duration_sec") or 0)
        for event in events:
            start_s = float(event.get("clip_start_sec", -1.0))
            end_s = float(event.get("clip_end_sec", -1.0))
            if start_s < 0 or end_s <= start_s or (video_duration and end_s > video_duration):
                log.warning(
                    "scene_analysis: dropping invalid detector window job=%s start=%s end=%s",
                    job_id,
                    start_s,
                    end_s,
                )
                continue
            candidates.append(
                {
                    "event_id": event.get("event_id"),
                    "start_s": start_s,
                    "end_s": end_s,
                    "fi_score": event.get("packaging_quality_score", 0.0) * 10.0,
                    "label": event.get("event_type_label", "highlight"),
                    "truth_source": truth_source,
                    "truth_fallback_reason": truth_fallback_reason,
                    "event_source": event.get(
                        "event_source",
                        "heuristic_fallback" if truth_source == "fallback" else "scoreboard_detector",
                    ),
                    "signals": {"omega_event": event},
                }
            )
        if not candidates:
            raise RuntimeError("OmegaClips produced no valid detector windows")
        return candidates, long_form_path, long_form_duration_s, workspace
    except Exception:
        import shutil

        shutil.rmtree(workspace, ignore_errors=True)
        raise


def _event_detection_provenance(
    result: dict,
    truth_report: dict,
) -> tuple[str, str | None]:
    stage_details = truth_report.get("truth_stage_details", {})
    event_generation = stage_details.get("event_generation", {})
    stage_summary = result.get("truth_stage_summary", {})
    source = str(
        event_generation.get("truth_source")
        or stage_summary.get("event_generation")
        or "fallback"
    )
    reason = event_generation.get("truth_fallback_reason")
    return source, str(reason) if reason else ("detector provenance unavailable; labeled fallback" if source == "fallback" else None)


def _require_publishable_detection(source: str, reason: str | None) -> None:
    if source not in {"real", "fallback"}:
        raise RuntimeError(
            "Detector produced unverified or synthetic moments; refusing to create "
            f"clips that are not backed by detected events "
            f"(source={source}; {reason or 'no evidence'})"
        )


def _probe_video_duration(path: Path) -> float:
    import shutil

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe is required to verify the long-form summary duration")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"ffprobe returned an invalid duration for {path}") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise RuntimeError(f"ffprobe returned an invalid duration for {path}")
    return duration


def _run_director_agent(
    job_id: str,
    candidates: list[dict],
    log,
    content_type: str = "football",
    tenant_id: str | None = None,
) -> dict:
    """Call the main LLM orchestrator (DeepSeek by default) to build a DirectorPlan.

    Falls back to deterministic top-6 by score when the LLM is unavailable.

    When `tenant_id` is given, appends few-shot examples from that tenant's
    past DirectorPlan corrections (see `api.services.correction_aggregator`)
    — this is the Adaptive Director Agent learning loop: previously this
    function built a plain prompt with no memory of past corrections, so
    the aggregator existed but nothing in the real pipeline ever called it.
    """
    try:
        import json

        from api.services.llm_orchestrator import is_orchestrator_configured, orchestrator_chat

        settings = get_settings()
        if not is_orchestrator_configured(settings):
            raise RuntimeError("LLM orchestrator not configured (set DEEPSEEK_API_KEY)")

        prompt_subject = "conversation video director" if content_type == "podcast" else "sports video director"
        prompt = (
            f"You are an expert {prompt_subject}. "
            f"Select the best 6 clips from these {len(candidates)} candidates "
            f"for a cinematic highlight reel. Return a JSON object with key "
            f"'selected_clips' containing the top candidates by fi_score. "
            f"Candidates: {candidates[:24]}"
        )

        messages: list[dict] = []
        if tenant_id:
            try:
                from api.services.correction_aggregator import get_few_shot_prompt_snippet

                with SessionLocal() as fs_db:
                    snippet = get_few_shot_prompt_snippet(fs_db, tenant_id=tenant_id)
                if snippet:
                    messages.append({"role": "user", "content": snippet})
                    messages.append(
                        {"role": "assistant", "content": "Understood — I'll apply those patterns."}
                    )
            except Exception as fs_exc:
                # Few-shot learning is an enhancement, not a requirement —
                # a lookup failure must not block plan generation.
                log.warning("director_agent: few-shot lookup failed for tenant=%s: %s", tenant_id, fs_exc)
        messages.append({"role": "user", "content": prompt})

        _text = orchestrator_chat(settings, messages, max_tokens=1024)
        start = _text.find("{")
        end = _text.rfind("}") + 1
        plan = json.loads(_text[start:end]) if start >= 0 else {}
        log.info(
            "director_agent: job=%s plan built with %d clips",
            job_id,
            len(plan.get("selected_clips", [])),
        )
        plan["selection_source"] = "director_llm"
        return plan
    except Exception as exc:
        log.warning("director_agent: LLM call failed (%s) — using top-6 by score", exc)
        top6 = sorted(candidates, key=lambda c: c.get("fi_score", 0), reverse=True)[:6]
        return {
            "selected_clips": top6,
            "selection_source": "deterministic_fallback",
            "fallback_reason": str(exc),
        }
