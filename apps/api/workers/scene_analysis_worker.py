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
  6. Transition Job RUNNING → SUCCEEDED
  7. Enqueue render jobs to q:render-cpu for each selected clip
"""

from __future__ import annotations

import logging
import uuid as _uuid
from pathlib import Path

import sentry_sdk
from sqlalchemy import select

from api.config import get_settings
from api.db import SessionLocal
from api.models import DirectorPlan as DirectorPlanModel
from api.models import Job, JobStatus, Upload
from api.services.queue import queue_for
from api.services.state_transitions import transition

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
            return {"job_id": job_id, "status": "error", "error": "job not found"}

        upload = db.execute(select(Upload).where(Upload.id == job.upload_id)).scalar_one_or_none()
        if upload is None:
            log.error("scene_analysis: upload not found for job %s", job_id)
            return {"job_id": job_id, "status": "error", "error": "upload not found"}

        transition(db, job, JobStatus.RUNNING.value, reason="scene_analysis_started")
        db.commit()
        source_key = upload.r2_key
        tenant_id = str(job.tenant_id)

    # Download source file from R2
    import tempfile

    tmp_dir = Path(tempfile.mkdtemp())
    source_path = tmp_dir / (Path(source_key).name or "source.mp4")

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
        candidates = _run_omega_clips(job_id, source_path, log, content_type=upload.sport)

        # Run Director Agent LLM (or deterministic fallback)
        director_plan = _run_director_agent(
            job_id, candidates, log, content_type=upload.sport, tenant_id=tenant_id
        )

        # Persist Scene, ClipCandidate, and DirectorPlan rows + transition
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalar_one()

            # 1. Persist scenes + clip candidates
            _persist_analysis_result(db, job=job, candidates=candidates, log=log)

            # 2. Persist a DirectorPlan row so the render worker can read it
            selected = director_plan.get("selected_clips", candidates[:6])
            try:
                from api.services.llm_orchestrator import orchestrator_model_name

                _llm_model = orchestrator_model_name(settings)
            except Exception:
                _llm_model = "deepseek-chat"
            plan_entry = DirectorPlanModel(
                id=_uuid.uuid4(),
                job_id=job.id,
                tenant_id=job.tenant_id,
                model=_llm_model,
                prompt_version="v1",
                plan_json={
                    "version": "1",
                    "upload_id": str(job.upload_id),
                    "job_id": str(job.id),
                    "selected_candidates": [
                        {
                            "candidate_id": clip.get("candidate_id", f"stub-{i}"),
                            "duration": 15.0,
                            "clip_start": clip.get("start_s", 0.0),
                            "clip_end": clip.get("end_s", 15.0),
                            "confidence_score": clip.get("fi_score", 7.0),
                            "quality_score": clip.get("fi_score", 7.0),
                            "platform_score": clip.get("fi_score", 7.0),
                            "scores": clip.get("scores", {}),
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
                                    "watermark": True,
                                    "variant_id": "yt-shorts-v1",
                                },
                                {
                                    "platform": "tiktok",
                                    "aspect_ratio": "9:16",
                                    "duration_cap": 60.0,
                                    "caption_safe_zone": True,
                                    "watermark": True,
                                    "variant_id": "tt-v1",
                                },
                                {
                                    "platform": "instagram_reels",
                                    "aspect_ratio": "9:16",
                                    "duration_cap": 90.0,
                                    "caption_safe_zone": True,
                                    "watermark": True,
                                    "variant_id": "ig-v1",
                                },
                            ],
                        }
                        for i, clip in enumerate(selected)
                    ],
                    "cost_estimate_cents": len(selected) * 9,
                },
            )
            db.add(plan_entry)
            db.flush()

            # 3. Transition job RUNNING → SUCCEEDED
            transition(db, job, JobStatus.SUCCEEDED.value, reason="scene_analysis_complete")
            db.commit()

            # Notify tenant-registered webhook endpoints (fire-and-forget —
            # a delivery failure must never fail or roll back the pipeline).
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
                        "clips_selected": len(selected),
                    },
                )
                db.commit()
            except Exception:
                log.exception("scene_analysis: failed to deliver job.completed webhook job=%s", job_id)

            # 4. Auto-enqueue render for each selected clip
            for clip in selected:
                queue_for("render-cpu").enqueue(
                    "workers.render_worker.execute_render_job",
                    {
                        "job_id": job_id,
                        "source_uri": source_key,
                    },
                    job_timeout=600,
                    result_ttl=86400,
                )
            log.info(
                "scene_analysis: job=%s complete; %d clips queued for render",
                job_id,
                len(selected),
            )

        return {"job_id": job_id, "status": "complete", "clips_queued": len(selected)}

    except Exception as exc:
        log.exception("scene_analysis: job=%s failed", job_id)
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
            if job:
                transition(
                    db,
                    job,
                    JobStatus.FAILED.value,
                    reason=f"scene_analysis_error: {exc}",
                )
                db.commit()

                # Notify tenant-registered webhook endpoints (fire-and-forget).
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
                            "error": str(exc),
                        },
                    )
                    db.commit()
                except Exception:
                    log.exception(
                        "scene_analysis: failed to deliver job.failed webhook job=%s", job_id
                    )
        return {"job_id": job_id, "status": "error", "error": str(exc)}
    finally:
        import shutil

        shutil.rmtree(tmp_dir, ignore_errors=True)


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
        scene = Scene(
            id=_uuid.uuid4(),
            job_id=job.id,
            tenant_id=job.tenant_id,
            t_start=float(c.get("start_s", c.get("t_start", i * 30.0))),
            t_end=float(c.get("end_s", c.get("t_end", i * 30.0 + 15.0))),
            kind=c.get("kind", c.get("label", "highlight")),
            arc_position=c.get("arc_position", "climax"),
            intensity=float(c.get("intensity", c.get("fi_score", 7.0)) / 10.0),
            importance=float(c.get("importance", c.get("fi_score", 7.0)) / 10.0),
            signals=c.get("signals", {"source": "omega_clips"}),
        )
        db.add(scene)
        db.flush()
        scenes_written += 1

        candidate = ClipCandidate(
            id=_uuid.uuid4(),
            job_id=job.id,
            tenant_id=job.tenant_id,
            scene_id=scene.id,
            t_start=scene.t_start,
            t_end=scene.t_end,
            confidence_score=float(c.get("fi_score", c.get("confidence_score", 7.0))),
            quality_score=float(c.get("fi_score", c.get("quality_score", 7.0))),
            platform_score=float(c.get("fi_score", c.get("platform_score", 7.0))),
            scores=c.get(
                "scores",
                {
                    "rank_score": float(c.get("fi_score", 7.0)),
                    "confidence_score": float(c.get("fi_score", 7.0)),
                },
            ),
        )
        if c.get("rationale"):
            candidate.rationale = str(c["rationale"])
        db.add(candidate)
        candidates_written += 1

    log.info(
        "scene_analysis: persisted %d scenes, %d candidates for job=%s",
        scenes_written,
        candidates_written,
        job.id,
    )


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


def _run_omega_clips(job_id: str, source_path, log, content_type: str = "football") -> list[dict]:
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
    config = PipelineConfig(
        explicit_input_path=str(source_path),
        workspace_dir=workspace,
        pipeline_execution_mode="allow_fallback",
        strict_real_blocks_synthetic_generation=True,
        strict_real_blocks_reconstructed_outputs=True,
        final_render_export_enabled=True, long_form_match_assembly_enabled=True, long_form_target_duration_sec=(600 if str(getattr(job, 'intent', '')).endswith('_10') else 1800 if str(getattr(job, 'intent', '')).endswith('_30') else 1200),
        render_execution_enabled=True,
        publishing_layer_enabled=False,
        direct_publishing_enabled=False,
    )
    result = FootballPipelineOrchestrator(cfg=config).run_full_pipeline(
        str(source_path), job_id=job_id, job_dir=workspace / job_id
    )
    if result.get("status") != "complete":
        log.error("omega_result job=%s result=%r", job_id, result); raise RuntimeError(f"OmegaClips failed: {result.get('error', result.get('blockers'))}")

    artifact = workspace / job_id / "debug" / "highlight_packaging_summary.json"
    if not artifact.exists():
        raise RuntimeError("OmegaClips did not produce highlight packaging output")
    try:
        events = json.loads(artifact.read_text(encoding="utf-8")).get("events", [])
        if not events:
            raise RuntimeError("OmegaClips produced no highlight candidates")
        log.info("scene_analysis: OmegaClips returned %d candidates for job=%s", len(events), job_id)
        return [
            {
                "start_s": event.get("clip_start_sec", 0.0),
                "end_s": event.get("clip_end_sec", 0.0),
                "fi_score": event.get("packaging_quality_score", 0.0) * 10.0,
                "label": event.get("event_type_label", "highlight"),
                "signals": {"omega_event": event},
            }
            for event in events
        ]
    finally:
        import shutil

        shutil.rmtree(workspace, ignore_errors=True)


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
        return plan
    except Exception as exc:
        log.warning("director_agent: LLM call failed (%s) — using top-6 by score", exc)
        top6 = sorted(candidates, key=lambda c: c.get("fi_score", 0), reverse=True)[:6]
        return {"selected_clips": top6}
