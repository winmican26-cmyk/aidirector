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
  3. Run analysis-only OmegaClips intelligence → Scene + ClipCandidate rows
  4. Build and persist the versioned DirectorPlan before any rendering
  5. Enqueue q:render-cpu to render only the persisted DirectorPlan
  6. The render worker marks the job succeeded after all exports persist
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
    Job,
    JobStatus,
    Upload,
    UsageEventType,
)
from api.schemas.director_plan import DIRECTOR_PLAN_VERSION
from api.services.queue import queue_for
from api.services.pipeline_stages import set_pipeline_stage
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
    job_uuid = _uuid.UUID(job_id)
    current_stage = "analysis"
    log.info("scene_analysis: job=%s starting", job_id)

    with SessionLocal() as db:
        job = db.execute(select(Job).where(Job.id == job_uuid)).scalar_one_or_none()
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
        set_pipeline_stage(job, "analysis", "running")
        set_pipeline_stage(job, "plan", "queued")
        set_pipeline_stage(job, "render", "queued")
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
        candidates, source_duration_s, omega_workspace = _run_omega_clips(
            job_id,
            source_path,
            log,
            content_type=upload.sport,
            intent=job.intent,
        )
        current_stage = "plan"
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_uuid)).scalar_one()
            set_pipeline_stage(
                job,
                "analysis",
                "succeeded",
                details={"detected_candidates": len(candidates)},
            )
            set_pipeline_stage(job, "plan", "running")
            db.commit()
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

        # Persist analysis rows and the full plan before queueing any renders.
        with SessionLocal() as db:
            job = db.execute(select(Job).where(Job.id == job_uuid)).scalar_one()

            # 1. Persist scenes + clip candidates
            _persist_analysis_result(db, job=job, candidates=candidates, log=log)
            db.flush()
            # Persist a DirectorPlan row so the render worker reads only this
            # saved analysis result and never needs to rerun detection.
            candidate_ids = {clip["candidate_id"] for clip in candidates}
            director_selected = [
                clip
                for clip in director_plan.get("selected_clips", [])
                if clip.get("candidate_id") in candidate_ids
            ]
            selected = _select_candidates_with_goal_guarantee(
                candidates,
                director_selected,
                maximum=6,
            )
            if not director_selected:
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
            summary_plan = _build_summary_plan(
                candidates,
                intent=job.intent,
                source_duration_s=source_duration_s,
            )
            plan_entry = DirectorPlanModel(
                id=_uuid.uuid5(job.id, "director-plan"),
                job_id=job.id,
                tenant_id=job.tenant_id,
                model=_llm_model,
                prompt_version="v1",
                plan_json={
                    "version": DIRECTOR_PLAN_VERSION,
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
                    "summary_plan": summary_plan,
                    "event_coverage": _detected_event_coverage(
                        candidates,
                        selected,
                        summary_plan,
                        short_clip_limit=6,
                    ),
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
            set_pipeline_stage(
                job,
                "plan",
                "succeeded",
                details={
                    "selected_short_clips": len(selected),
                    "summary_target_duration_s": summary_plan["target_duration_s"],
                    "summary_planned_duration_s": summary_plan["planned_duration_s"],
                },
            )
            set_pipeline_stage(job, "render", "queued")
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
            current_stage = "render"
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
            job = db.execute(select(Job).where(Job.id == job_uuid)).scalar_one_or_none()
            if job:
                set_pipeline_stage(job, current_stage, "failed", error=str(exc))
                db.commit()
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


def _build_summary_plan(
    candidates: list[dict],
    *,
    intent: str,
    source_duration_s: float,
) -> dict:
    if not math.isfinite(source_duration_s) or source_duration_s <= 0:
        raise ValueError("source duration must be positive and finite")
    target_duration_s = min(float(_summary_minutes(intent) * 60), source_duration_s)
    segments = []
    for candidate in sorted(candidates, key=lambda item: float(item["start_s"])):
        start_s = max(0.0, float(candidate["start_s"]))
        end_s = min(source_duration_s, float(candidate["end_s"]))
        if end_s <= start_s:
            continue
        event_type = _coverage_event_type(candidate)
        segments.append(
            {
                "candidate_id": str(candidate["candidate_id"]),
                "order": len(segments),
                "event_type": event_type,
                "start_s": start_s,
                "end_s": end_s,
                "reason": f"Detected {event_type} event",
                "required": event_type == "goal",
            }
        )
    if not segments:
        raise RuntimeError("Cannot create a summary plan without valid detected segments")
    detected_duration_s = sum(segment["end_s"] - segment["start_s"] for segment in segments)
    planned_duration_s = min(max(target_duration_s, detected_duration_s), source_duration_s)
    remaining_s = planned_duration_s - detected_duration_s
    if remaining_s > 0:
        occupied = sorted((segment["start_s"], segment["end_s"]) for segment in segments)
        gaps = []
        cursor = 0.0
        for start_s, end_s in occupied:
            if start_s > cursor:
                gaps.append((cursor, start_s))
            cursor = max(cursor, end_s)
        if cursor < source_duration_s:
            gaps.append((cursor, source_duration_s))
        gaps.sort(
            key=lambda gap: (
                min(
                    max(0.0, segment["start_s"] - gap[1], gap[0] - segment["end_s"])
                    for segment in segments
                ),
                gap[0],
            )
        )
        context_index = 0
        for gap_start, gap_end in gaps:
            if remaining_s <= 0:
                break
            length = min(remaining_s, gap_end - gap_start)
            if length <= 0:
                continue
            center = (gap_start + gap_end) / 2
            start_s = max(gap_start, center - length / 2)
            end_s = min(gap_end, start_s + length)
            start_s = max(gap_start, end_s - length)
            segments.append(
                {
                    "candidate_id": f"context-{context_index}",
                    "order": 0,
                    "event_type": "context",
                    "start_s": start_s,
                    "end_s": end_s,
                    "reason": "Added match context to meet the requested summary duration",
                    "required": False,
                }
            )
            context_index += 1
            remaining_s -= end_s - start_s
    segments.sort(key=lambda segment: (segment["start_s"], segment["end_s"]))
    for order, segment in enumerate(segments):
        segment["order"] = order
    return {
        "version": "1",
        "target_duration_s": target_duration_s,
        "planned_duration_s": sum(segment["end_s"] - segment["start_s"] for segment in segments),
        "source_duration_s": source_duration_s,
        "output_limit": 2,
        "segments": segments,
    }


def _coverage_event_type(candidate: dict) -> str:
    label = str(candidate.get("label") or candidate.get("kind") or "other").lower()
    for event_type in ("goal", "dribble", "tackle", "save"):
        if event_type in label:
            return event_type
    return label.replace(" ", "_")


def _candidate_quality(candidate: dict) -> float:
    return float(
        candidate.get("fi_score")
        or candidate.get("confidence_score")
        or candidate.get("quality_score")
        or 0
    )


def _select_candidates_with_goal_guarantee(
    candidates: list[dict],
    director_selected: list[dict],
    *,
    maximum: int,
) -> list[dict]:
    by_id = {str(candidate["candidate_id"]): candidate for candidate in candidates}
    selected_ids: list[str] = []

    def include(candidate_id: str) -> None:
        if candidate_id in by_id and candidate_id not in selected_ids:
            selected_ids.append(candidate_id)

    goals = [
        candidate
        for candidate in candidates
        if _coverage_event_type(candidate) == "goal"
    ]
    for goal in goals:
        include(str(goal["candidate_id"]))

    ranked = sorted(candidates, key=_candidate_quality, reverse=True)
    for event_type in ("dribble", "tackle", "save"):
        best = next(
            (candidate for candidate in ranked if _coverage_event_type(candidate) == event_type),
            None,
        )
        if best is not None and len(selected_ids) < max(maximum, len(goals)):
            include(str(best["candidate_id"]))

    for planned in director_selected:
        if len(selected_ids) >= max(maximum, len(goals)):
            break
        include(str(planned.get("candidate_id") or ""))
    for candidate in ranked:
        if len(selected_ids) >= max(maximum, len(goals)):
            break
        include(str(candidate["candidate_id"]))

    return [
        by_id[candidate_id]
        for candidate_id in sorted(
            selected_ids,
            key=lambda cid: (
                float(by_id[cid].get("start_s", by_id[cid].get("t_start", 0))),
                cid,
            ),
        )
    ]


def _detected_event_coverage(
    candidates: list[dict],
    selected: list[dict],
    summary_plan: dict,
    *,
    short_clip_limit: int,
) -> dict:
    detected = [
        {
            "candidate_id": str(candidate["candidate_id"]),
            "event_type": _coverage_event_type(candidate),
            "start_s": float(candidate["start_s"]),
            "end_s": float(candidate["end_s"]),
        }
        for candidate in candidates
    ]
    included_ids = {str(candidate["candidate_id"]) for candidate in selected}
    short_included = [
        {**event, "reason": "included in persisted short-form render plan"}
        for event in detected
        if event["candidate_id"] in included_ids
    ]
    dropped = [
        {
            **event,
            "reason": (
                "not included because the short-form cap was reserved for goals "
                "or higher-ranked detected moments"
            ),
        }
        for event in detected
        if event["candidate_id"] not in included_ids
    ]
    long_form_segments = [
        {
            "candidate_id": segment["candidate_id"],
            "event_type": segment["event_type"],
            "start_s": segment["start_s"],
            "end_s": segment["end_s"],
            "reason": segment["reason"],
        }
        for segment in summary_plan["segments"]
        if segment["event_type"] != "context"
    ]
    return {
        "short_form": {
            "maximum_clips": short_clip_limit,
            "detected_events": detected,
            "included_events": short_included,
            "dropped_events": dropped,
        },
        "long_form": {
            "target_duration_s": summary_plan["target_duration_s"],
            "planned_duration_s": summary_plan.get(
                "planned_duration_s", summary_plan["target_duration_s"]
            ),
            "maximum_outputs": summary_plan["output_limit"],
            "detected_events": detected,
            "included_events": long_form_segments,
            "dropped_events": [],
        },
    }


def _normalized_score(clip: dict, key: str) -> float:
    value = float(clip.get(key, clip.get("fi_score", 7.0)))
    if value > 1:
        value /= 10.0
    return min(1.0, max(0.0, value))


def _summary_target_range(intent: str) -> tuple[float, float]:
    target_s = float(_summary_minutes(intent) * 60)
    return target_s, target_s + 120.0


def _run_omega_clips(
    job_id: str,
    source_path,
    log,
    content_type: str = "football",
    intent: str = "analyze_summary_20",
) -> tuple[list[dict], float, Path]:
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
    config = _analysis_only_pipeline_config(
        PipelineConfig,
        source_path=source_path,
        workspace=workspace,
        intent=intent,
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
        source_duration_s = float(result.get("duration_sec") or 0)
        if not math.isfinite(source_duration_s) or source_duration_s <= 0:
            raise RuntimeError("OmegaClips did not report a valid source video duration")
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
        return candidates, source_duration_s, workspace
    except Exception:
        import shutil

        shutil.rmtree(workspace, ignore_errors=True)
        raise


def _analysis_only_pipeline_config(
    config_factory,
    *,
    source_path: Path,
    workspace: Path,
    intent: str,
):
    target_duration_s, target_duration_max_s = _summary_target_range(intent)
    return config_factory(
        explicit_input_path=str(source_path),
        workspace_dir=workspace,
        pipeline_execution_mode="allow_fallback",
        strict_real_blocks_synthetic_generation=True,
        strict_real_blocks_reconstructed_outputs=True,
        final_render_export_enabled=False,
        long_form_enabled=False,
        long_form_target_duration_min_sec=float(target_duration_s),
        long_form_target_duration_max_sec=target_duration_max_s,
        render_execution_enabled=False,
        publishing_layer_enabled=False,
        direct_publishing_enabled=False,
    )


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
    if source == "fallback" and not reason:
        reason = "detector provenance unavailable; labeled fallback"
    return source, str(reason) if reason else None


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
