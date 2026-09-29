"""Modal worker application — AI Director compute plane.

Workers:
  run_scene_analysis — OmegaClips CV + Director Agent LLM; writes DirectorPlan.
  run_render         — FFmpeg render; consumes DirectorPlan → RenderOutput.
  drain_render_queue — Cron bridge: pops from RQ q:render-cpu → run_render.
  drain_cv_queue     — Cron bridge: pops from RQ q:cv → run_scene_analysis.

Deploy:
    modal deploy apps/api/modal_app.py

Required Modal secrets:
    aidirector-db, aidirector-redis, aidirector-r2, aidirector-signing,
    aidirector-anthropic
"""

from __future__ import annotations

from pathlib import Path

import modal

# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------
#
# The image must mount the real intelligence engine (packages/intel →
# football_pipeline) and the real worker implementations (apps/api/workers)
# so the functions below run the same code path as the RQ worker, instead
# of falling back to synthetic stub candidates. `__file__` here is
# apps/api/modal_app.py: parents[0]=apps/api, parents[1]=apps, parents[2]=repo root.

_REPO_ROOT = Path(__file__).resolve().parents[2]
_INTEL_DIR = _REPO_ROOT / "packages" / "intel"
_PYPROJECT = Path(__file__).resolve().parent / "pyproject.toml"

# Use absolute paths (derived from __file__) rather than paths relative to
# CWD — `modal deploy` may be invoked from the repo root or from apps/api/
# (CI's deploy.yml uses working-directory: apps/api), and a CWD-relative
# path here would silently resolve wrong and fail the image build.
#
# add_local_python_source("api") / ("workers") mount those packages by
# introspecting them from *this* process's own import machinery at deploy
# time — which works because `uv sync` (run by deploy.yml before `modal
# deploy`) installs both as editable packages. Every function below that
# does `from api...` or `from workers...` relies on this — without it,
# every such import fails with ModuleNotFoundError inside the remote
# container (this bit us once already: see run_scene_analysis's docstring).
_base_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "fonts-liberation", "tesseract-ocr", "libgl1", "libglib2.0-0")
    .pip_install_from_pyproject(str(_PYPROJECT), optional_dependencies=["asr", "intel"])
    .add_local_dir(_INTEL_DIR, remote_path="/intel")
    .add_local_python_source("api")
    .add_local_python_source("workers")
    .env({"PYTHONPATH": "/intel"})
)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = modal.App("aidirector-workers", image=_base_image)

_modal_secrets = [
    modal.Secret.from_name("aidirector-db"),
    modal.Secret.from_name("aidirector-redis"),
    modal.Secret.from_name("aidirector-r2"),
    modal.Secret.from_name("aidirector-signing"),
    modal.Secret.from_name("aidirector-anthropic"),
]


# ---------------------------------------------------------------------------
# Scene-analysis + Director Agent worker
# ---------------------------------------------------------------------------


@app.function(
    secrets=_modal_secrets,
    timeout=900,
    memory=4096,
    retries=modal.Retries(max_retries=2, backoff_coefficient=2.0),
)
def run_scene_analysis(payload: dict) -> dict:
    """Run the real football-intelligence pipeline + Director Agent for one job.

    Thin Modal wrapper around `workers.scene_analysis_worker.run_analysis`,
    which is the single source of truth for this pipeline stage (also used
    by the local RQ worker). Do not re-implement the pipeline here — any
    duplicate implementation drifts from the real one and risks silently
    fabricating clips instead of failing loudly when the intel engine
    can't run (see docs/proof_of_work_phase9_5.md incident notes).
    """
    from workers.scene_analysis_worker import run_analysis

    return run_analysis(payload)


# ---------------------------------------------------------------------------
# Render worker
# ---------------------------------------------------------------------------


@app.function(
    secrets=_modal_secrets,
    timeout=600,
    memory=4096,
    retries=modal.Retries(max_retries=1, backoff_coefficient=1.0),
)
def run_render(payload: dict) -> dict:
    """Execute one FFmpeg render job from q:render-cpu."""
    from workers.render_worker import execute_render_job

    return execute_render_job(payload)


@app.function(
    secrets=_modal_secrets,
    timeout=900,
    memory=8192,
    retries=modal.Retries(max_retries=1, backoff_coefficient=1.0),
)
def run_render_batch(payloads: list[dict]) -> list[dict]:
    """Execute multiple FFmpeg render jobs in parallel across Modal containers.

    Uses Modal's native .starmap() for true container-level parallelism.
    Each payload in the list becomes its own Modal container invocation,
    sharing no filesystem or memory — ideal for CPU-bound FFmpeg renders.

    Usage (from a cron or enqueue path):
        from api.modal_app import run_render_batch
        results = run_render_batch.remote([payload1, payload2, ...])

    Returns a list of result dicts, one per payload, in the same order.
    """
    # Use Modal's .starmap() for true container-level parallelism.
    # Each payload runs in its own Modal container with isolated
    # CPU/memory — no GIL contention, no shared tmp dirs.
    results = list(
        run_render.starmap(
            [(p,) for p in payloads],
            return_exceptions=True,
        )
    )

    # Convert exceptions to structured error dicts
    output: list[dict] = []
    for payload, result in zip(payloads, results):
        if isinstance(result, Exception):
            output.append(
                {
                    "job_id": payload.get("job_id", "unknown"),
                    "status": "error",
                    "error": str(result),
                }
            )
        else:
            output.append(result)

    return output


# ---------------------------------------------------------------------------
# RQ bridge crons
# ---------------------------------------------------------------------------


def _drain_queue(queue_key: str, worker_fn, log, batch: int = 5) -> None:
    """Generic RQ → Modal drain helper."""
    import json
    from redis import Redis
    from api.config import get_settings

    settings = get_settings()
    r = Redis.from_url(settings.redis_url, decode_responses=True)
    job_ids = r.lrange(queue_key, 0, batch - 1)
    if not job_ids:
        return

    for rq_job_id in job_ids:
        raw = r.hget(f"rq:job:{rq_job_id}", "data")
        if raw is None:
            continue
        try:
            job_data = json.loads(raw)
            payload = job_data.get("args", [{}])[0]
        except (json.JSONDecodeError, IndexError, KeyError):
            log.warning("drain: could not parse rq job %s", rq_job_id)
            continue
        log.info("drain: dispatching rq_job=%s to Modal", rq_job_id)
        worker_fn.spawn(payload)
        r.lrem(queue_key, 1, rq_job_id)


@app.function(
    secrets=_modal_secrets,
    timeout=60,
    schedule=modal.Cron("* * * * *"),
)
def drain_render_queue() -> None:
    import logging

    _drain_queue("rq:queue:q:render-cpu", run_render, logging.getLogger(__name__))


@app.function(
    secrets=_modal_secrets,
    timeout=60,
    schedule=modal.Cron("* * * * *"),
)
def drain_cv_queue() -> None:
    import logging

    _drain_queue("rq:queue:q:cv", run_scene_analysis, logging.getLogger(__name__))


# ---------------------------------------------------------------------------
# DSR pending-deletion cron (S6.4)
# ---------------------------------------------------------------------------


@app.function(
    secrets=_modal_secrets,
    timeout=120,
    schedule=modal.Cron("0 4 * * *"),  # daily at 4:00 AM (after retention)
)
def execute_dsr_pending_deletions() -> None:
    """Execute GDPR DSR pending deletions whose grace period has expired.

    Runs daily at 4 AM UTC. Hard-deletes tenants that requested deletion
    more than 30 days ago, after cleaning up their R2 objects.

    For a dry-run, set env APPLY_DSR_DRY_RUN=true on this function.
    """
    import logging
    import os

    from api.db import SessionLocal
    from api.services.dsr import execute_pending_deletions

    log = logging.getLogger(__name__)
    dry_run = os.environ.get("APPLY_DSR_DRY_RUN", "false").lower() == "true"

    log.info("dsr_cron: starting dry_run=%s", dry_run)
    with SessionLocal() as db:
        results = execute_pending_deletions(db, dry_run=dry_run)
        db.commit()
        log.info(
            "dsr_cron: complete total=%d dry_run=%s",
            len(results),
            dry_run,
        )


# ---------------------------------------------------------------------------
# Retention policy cron (S6.2d)
# ---------------------------------------------------------------------------


@app.function(
    secrets=_modal_secrets,
    timeout=120,
    schedule=modal.Cron("0 3 * * *"),  # daily at 3:00 AM
)
def apply_retention_daily() -> None:
    """Daily retention policy enforcement.

    Runs daily at 3 AM UTC. Expires jobs older than RETENTION_DAYS
    (default 90) and deletes their associated R2 objects.

    For a dry-run, set env APPLY_RETENTION_DRY_RUN=true on this function.
    """
    import logging
    import os

    from api.services.retention import apply_retention_policy

    log = logging.getLogger(__name__)
    dry_run = os.environ.get("APPLY_RETENTION_DRY_RUN", "false").lower() == "true"

    log.info("retention_cron: starting dry_run=%s", dry_run)
    result = apply_retention_policy(dry_run=dry_run)
    log.info(
        "retention_cron: complete jobs_expired=%d r2_keys_deleted=%d errors=%s",
        result.jobs_expired,
        result.r2_keys_deleted,
        result.errors,
    )
