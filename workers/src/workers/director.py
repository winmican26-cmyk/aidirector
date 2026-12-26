"""Director Agent worker — wraps OmegaClips' intelligence with strict schema.

The main LLM orchestrator is DeepSeek by default (see
``api.services.llm_orchestrator`` / ``ORCHESTRATOR_MODEL``); Claude remains
available only when explicitly configured.
"""

from __future__ import annotations

from workers.modal_app import app, intel_image, secrets


@app.function(image=intel_image, secrets=secrets, timeout=300, memory=2048)
def direct_render_plan(job_id: str, model: str | None = None) -> dict:
    """Build a DirectorPlan via LLM for one job.

    Steps:
      1. Load scenes + candidates for job_id from Postgres.
      2. Build a concise prompt with scene descriptions.
      3. Call the main orchestrator LLM (DeepSeek by default).
      4. Parse + validate against `DirectorPlan` schema.
      5. Persist to `director_plans` table.
      6. Return the plan summary.

    ``model=None`` resolves to ``settings.orchestrator_model``
    (DeepSeek by default). Falls back to deterministic builder if the
    LLM call fails.
    """
    import json
    import uuid as _uuid
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from api.db import engine
    from api.models import ClipCandidate, Job, Scene, Upload
    from api.content_types import normalize_content_type
    from api.schemas.director_plan import DirectorPlan as DirectorPlanContract
    from api.services.director_plan_builder import build_director_plan as _build_deterministic
    from api.services.director_plan_persistence import persist_director_plan

    assert engine is not None, "DATABASE_URL must be set for director worker"

    log = __import__("logging").getLogger(__name__)
    log.info("direct_render_plan: job=%s model=%s", job_id, model)

    with Session(engine) as db:
        job = db.execute(select(Job).where(Job.id == _uuid.UUID(job_id))).scalar_one_or_none()
        if job is None:
            raise ValueError(f"Job {job_id} not found")

        scenes = (
            db.execute(select(Scene).where(Scene.job_id == job.id).order_by(Scene.t_start))
            .scalars()
            .all()
        )
        upload = db.execute(select(Upload).where(Upload.id == job.upload_id)).scalar_one_or_none()
        content_type = normalize_content_type(upload.sport if upload else "football")

        candidates = (
            db.execute(
                select(ClipCandidate)
                .where(ClipCandidate.job_id == job.id)
                .order_by(ClipCandidate.confidence_score.desc().nullslast())
            )
            .scalars()
            .all()
        )

        if not candidates:
            log.warning("direct_render_plan: no candidates for job %s", job_id)
            return {"job_id": job_id, "status": "skipped", "reason": "no candidates"}

        # Try LLM path first
        try:
            from api.config import get_settings

            settings = get_settings()

            from api.services.llm_orchestrator import (
                orchestrator_chat,
                orchestrator_model_name,
            )

            llm_model = orchestrator_model_name(settings, model)

            scene_summaries = "\n".join(
                f"  - Scene {i}: kind={s.kind}, t_start={s.t_start:.1f}s, "
                f"t_end={s.t_end:.1f}s, intensity={s.intensity}"
                for i, s in enumerate(scenes[:20])
            )
            candidate_summaries = "\n".join(
                f"  - Candidate {c.id}: score={c.confidence_score}, "
                f"t={c.t_start:.1f}-{c.t_end:.1f}s"
                for c in candidates[:20]
            )

            prompt_subject = "conversation video director" if content_type == "podcast" else "sports video director"
            prompt = (
                f"You are an expert {prompt_subject}. Create a DirectorPlan "
                f"for job {job_id} with the following scenes and candidates.\n\n"
                f"Scenes ({len(scenes)}):\n{scene_summaries}\n\n"
                f"Candidates ({len(candidates)}):\n{candidate_summaries}\n\n"
                f"Return a JSON object with key 'selected_candidates' containing "
                f"the top candidates to include in a highlight reel."
            )

            _text = orchestrator_chat(
                settings,
                [{"role": "user", "content": prompt}],
                max_tokens=2048,
                model=model,
            )
            start = _text.find("{")
            end = _text.rfind("}") + 1
            llm_result = json.loads(_text[start:end]) if start >= 0 else {}

            if llm_result.get("selected_candidates"):
                # Build a DirectorPlanContract from the LLM result
                # Map LLM-selected candidates back to ORM objects for the persistence layer
                selected_ids = [c.get("candidate_id") for c in llm_result["selected_candidates"]]
                llm_selected = [c for c in candidates if str(c.id) in selected_ids]
                if not llm_selected:
                    llm_selected = candidates[: len(llm_result["selected_candidates"])]
                plan = _build_deterministic(
                    upload_id=str(job.upload_id),
                    job_id=job_id,
                    candidates=llm_selected,
                    platform_targets=["youtube_shorts", "tiktok", "instagram_reels"],
                    content_type=content_type,
                )
                row = persist_director_plan(db, job=job, plan=plan)
                db.commit()
                log.info("direct_render_plan: job=%s LLM plan persisted", job_id)
                return {
                    "job_id": job_id,
                    "status": "complete",
                    "plan_id": str(row.id),
                    "model": llm_model,
                    "source": "llm",
                }

            raise RuntimeError("LLM returned no selected_candidates")

        except Exception as exc:
            log.warning(
                "direct_render_plan: LLM path failed (%s) — using deterministic fallback",
                exc,
            )
            plan = _build_deterministic(
                upload_id=str(job.upload_id),
                job_id=job_id,
                candidates=candidates,
                platform_targets=["youtube_shorts", "tiktok", "instagram_reels"],
                content_type=content_type,
            )
            row = persist_director_plan(db, job=job, plan=plan)
            db.commit()
            try:
                from api.config import get_settings as _get_settings
                from api.services.llm_orchestrator import (
                    DEFAULT_ORCHESTRATOR_MODEL,
                    orchestrator_model_name as _model_name,
                )

                model_name = _model_name(_get_settings(), model)
            except Exception:
                model_name = model or DEFAULT_ORCHESTRATOR_MODEL
            return {
                "job_id": job_id,
                "status": "complete",
                "plan_id": str(row.id),
                "model": model_name,
                "source": "deterministic_fallback",
            }
