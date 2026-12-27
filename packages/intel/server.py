"""
OmegaClips Backend API — FastAPI server exposing pipeline endpoints to the frontend.

Routes:
  GET  /api/jobs                    — List all jobs
  POST /api/jobs                     — Create new job (starts full pipeline)
  GET  /api/jobs/{job_id}            — Job detail with pipeline status
  GET  /api/jobs/{job_id}/clips     — List generated clips for a job
  GET  /api/jobs/{job_id}/export-manifest — Export manifest
  GET  /api/clips/{job_id}/{filename} — Serve clip video file
  GET  /api/jobs/{job_id}/download/{filename} — Download single clip
  GET  /api/jobs/{job_id}/download-all  — Download all clips as ZIP
  GET  /api/dashboard                — Dashboard metrics
  GET  /health                       — Health check
  POST /api/cleanup                  — Trigger cleanup of old jobs/files
"""
from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import subprocess
import time
from contextlib import asynccontextmanager
from http import HTTPStatus
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import zipfile
import io
import os
import stripe
from fastapi import Body, FastAPI, File, HTTPException, UploadFile, Request, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

# ─── Rate Limiting (C-4 fix) ─────────────────────────────────────────────────
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])

from football_pipeline.config import PipelineConfig
from football_pipeline.clip_query_engine import run_clip_query
from football_pipeline.job_recovery import recover_interrupted_jobs
from football_pipeline.job_runner import DurableJobRunner
from football_pipeline.job_store import JobStore
from football_pipeline.orchestrator import FootballPipelineOrchestrator
from football_pipeline.query_action_bridge import handle_post_generate_long_form
from football_pipeline import billing
from football_pipeline.utils.formatting import format_upload_limit
from football_pipeline.truth_source_contract import (
    annotate_payload,
    build_truth_annotation,
    classify_reconstructed,
    classify_unknown,
    derive_downstream_truth,
)

logger = logging.getLogger("omegaclips.api")

# ─── Watch Folder Service ────────────────────────────────────────────────────

import threading
import uuid as _uuid

_WATCH_FOLDER_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
_WATCH_PROCESSED_SUFFIX = ".omegaclips_done"


class WatchFolderService:
    """Background thread that polls a directory and auto-submits new video files as jobs."""

    def __init__(self, watch_path: Path, poll_sec: float = 15.0) -> None:
        self.watch_path = watch_path
        self.poll_sec = poll_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="watch-folder", daemon=True)
        self._thread.start()
        logger.info("Watch folder active: %s (poll interval: %ss)", self.watch_path, self.poll_sec)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._scan()
            except Exception as exc:
                logger.warning("Watch folder scan error: %s", exc)
            self._stop.wait(timeout=self.poll_sec)

    def _scan(self) -> None:
        user_id = os.getenv("OMEGACLIPS_WATCH_USER", "watch_folder_auto")
        for path in sorted(self.watch_path.iterdir()):
            if path.suffix.lower() not in _WATCH_FOLDER_EXTS:
                continue
            marker = path.with_suffix(_WATCH_PROCESSED_SUFFIX)
            if marker.exists():
                continue
            job_id = f"job_{_uuid.uuid4().hex[:8]}"
            try:
                _create_job_record(job_id, path.name, str(path), user_id=user_id)
                job_store.record_user_job(user_id=user_id, job_id=job_id)
                marker.touch()
                job_runner.wake()
                logger.info("Watch folder: queued job %s for '%s'", job_id, path.name)
            except Exception as exc:
                logger.warning("Watch folder: failed to queue '%s': %s", path.name, exc)


_watch_folder_service: WatchFolderService | None = None


def _validate_startup_config() -> None:
    """Fail fast if required production env vars are missing or insecure."""
    if _DEBUG:
        logger.warning(
            "DEBUG mode is ON — tracebacks visible to clients, mock Stripe accepted. "
            "Do NOT run with DEBUG=1 in production."
        )
        return
    errors: list[str] = []
    if not os.getenv("ANTHROPIC_API_KEY"):
        errors.append("ANTHROPIC_API_KEY is not set — AI vision features will be disabled.")
    frontend = os.getenv("FRONTEND_URL", "")
    if not frontend.startswith("https://"):
        errors.append(
            f"FRONTEND_URL='{frontend}' does not use HTTPS. Set FRONTEND_URL=https://yourdomain.com"
        )
    if not os.getenv("HTTPS_ENABLED"):
        errors.append("HTTPS_ENABLED is not set. Session cookies won't be marked Secure.")
    # Warn about known pending deploy items (not blockers, but must be done before real users)
    pending = []
    try:
        import slowapi  # noqa: F401
    except ImportError:
        pending.append(
            "Rate limiting (slowapi) not installed — auth/billing endpoints are brute-forceable. "
            "Run: pip install slowapi"
        )
    if not os.getenv("EMAIL_PROVIDER"):
        pending.append(
            "EMAIL_PROVIDER not set — password reset uses a demo code, not real email tokens. "
            "Set EMAIL_PROVIDER=sendgrid or ses and wire up the reset endpoint."
        )
    db_url = os.getenv("DATABASE_URL", "")
    if not db_url:
        pending.append(
            "DATABASE_URL not set — running on SQLite. "
            "Set DATABASE_URL=postgresql://... for production scale."
        )
    for msg in pending:
        logger.warning("DEPLOY PENDING: %s", msg)
    if errors:
        for msg in errors:
            logger.warning("Production config warning: %s", msg)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _watch_folder_service
    _validate_startup_config()
    _sync_jobs_cache_from_store()
    recover_interrupted_jobs(
        job_store,
        mark_running_jobs_interrupted_on_startup=orchestrator.cfg.mark_running_jobs_interrupted_on_startup,
    )
    if orchestrator.cfg.durable_job_runner_enabled:
        job_runner.start()
    _sync_jobs_cache_from_store()
    watch_folder_path = os.getenv("OMEGACLIPS_WATCH_FOLDER")
    if watch_folder_path:
        wf = Path(watch_folder_path)
        wf.mkdir(parents=True, exist_ok=True)
        _watch_folder_service = WatchFolderService(wf)
        _watch_folder_service.start()
    try:
        yield
    finally:
        job_runner.stop()
        if _watch_folder_service:
            _watch_folder_service.stop()


app = FastAPI(title="OmegaClips API", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# ── Security headers middleware ────────────────────────────────────────────────
from starlette.middleware.base import BaseHTTPMiddleware

class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if _HTTPS_ENABLED:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

app.add_middleware(_SecurityHeadersMiddleware)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "version": "1.0.1", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/api/watch-folder/status")
def watch_folder_status():
    """Return watch folder state — useful for operator dashboards and health checks."""
    if _watch_folder_service is None:
        return {"enabled": False, "path": None, "hint": "Set OMEGACLIPS_WATCH_FOLDER env var to activate"}
    return {
        "enabled": True,
        "path": str(_watch_folder_service.watch_path),
        "poll_sec": _watch_folder_service.poll_sec,
        "running": _watch_folder_service._thread is not None and _watch_folder_service._thread.is_alive(),
    }



# DEBUG mode: only enable via explicit env var. Never hardcode True in production.
_DEBUG = os.getenv("DEBUG", "").lower() in ("1", "true", "yes")

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    import traceback
    error_details = traceback.format_exc()
    logger.error("Unhandled exception: %s\n%s", exc, error_details)
    return JSONResponse(
        status_code=500,
        content={
            "ok": False,
            "error": "internal_server_error",
            # Never expose tracebacks in production — they reveal internals
            "detail": str(exc) if _DEBUG else "An internal error occurred.",
            "traceback": error_details if _DEBUG else None,
        }
    )

API_HOST = os.getenv("OMEGACLIPS_API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("OMEGACLIPS_API_PORT", "8685"))
PUBLIC_API_ORIGIN = os.getenv("OMEGACLIPS_PUBLIC_API_ORIGIN", f"http://127.0.0.1:{API_PORT}")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://127.0.0.1:3003")

# CORS — explicit allowlist; wildcard methods/headers are too permissive with credentials
_CORS_ORIGINS = [FRONTEND_URL]
if _DEBUG:
    # Allow local dev origins only when in debug mode
    _CORS_ORIGINS += ["http://localhost:3003", "http://127.0.0.1:3003"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
)

RETENTION_DAYS = 14
DEMO_JOB_ID = "demo_90min"  # Full 90-min match demo with 8 clips
DEMO_JOB_ALIAS = "demo_match_001"
_DEMO_DEFAULT_PRE_SEC = 6.0
_DEMO_DEFAULT_POST_SEC = 8.0

_DEMO_SEEDED_LABELS = [
    ("Goal", "Clinical finish after sustained attacking pressure.", "goal"),
    ("Best Save", "Goalkeeper reacts quickly and keeps the shot out.", "save"),
    ("Dribble", "Direct carry breaks the first defender and opens space.", "dribble"),
    ("Goal", "Sharp attacking move ends with a clean final touch.", "goal"),
    ("Booking", "Late challenge stops the move and draws a caution.", "other"),
    ("Close Chance", "Dangerous chance flashes through the box.", "other"),
    ("Dribble", "Progressive run commits defenders and drives the move forward.", "dribble"),
    ("Goal", "Fast transition ends with a decisive finish.", "goal"),
    ("Best Save", "Strong goalkeeper stop protects the lead.", "save"),
    ("Dribble", "Ball-carrying sequence beats pressure in open space.", "dribble"),
    ("Booking", "Physical recovery challenge leads to another caution.", "other"),
    ("Goal", "Late attacking sequence produces another finish.", "goal"),
]


def _demo_metadata_for_candidate(candidate_key: str) -> dict[str, Any]:
    alias_map = {
        "cand_top_goal": ("cand_011", "Goal", "Curated top-goal cut with a clearer attacking sequence.", "goal"),
        "cand_best_save": ("cand_008", "Best Save", "Curated save cut with a fuller goalkeeper reaction window.", "save"),
        "cand_real_good": ("cand_006", "Dribble", "Curated carrying action that highlights the run and recovery.", "dribble"),
        "cand_999_good_football": ("cand_002", "Dribble", "Movement-focused demo clip showing progressive ball carrying.", "dribble"),
    }

    if candidate_key.startswith("cand_") and candidate_key[5:8].isdigit():
        seed_index = int(candidate_key[5:8])
        if 0 <= seed_index < len(_DEMO_SEEDED_LABELS):
            event_label, short_description, event_family = _DEMO_SEEDED_LABELS[seed_index]
            base_start = 600 + (seed_index * 420)
            source_start_sec = max(0.0, float(base_start) - _DEMO_DEFAULT_PRE_SEC)
            source_end_sec = source_start_sec + 10.0 + _DEMO_DEFAULT_PRE_SEC + _DEMO_DEFAULT_POST_SEC
            return {
                "event_label": event_label,
                "short_description": short_description,
                "event_family": event_family,
                "source_start_sec": source_start_sec,
                "source_end_sec": source_end_sec,
                "context_before_sec": _DEMO_DEFAULT_PRE_SEC,
                "context_after_sec": _DEMO_DEFAULT_POST_SEC,
            }

    alias = alias_map.get(candidate_key)
    if alias is None:
        return {}

    base_key, event_label, short_description, event_family = alias
    metadata = _demo_metadata_for_candidate(base_key)
    metadata.update(
        {
            "event_label": event_label,
            "short_description": short_description,
            "event_family": event_family,
        }
    )
    return metadata


def _format_demo_timestamp(seconds_value: float | int | None) -> str:
    if seconds_value is None:
        return "Unknown"
    total_seconds = max(int(float(seconds_value)), 0)
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


def _decorate_demo_clip_metadata(clip: dict[str, Any]) -> dict[str, Any]:
    metadata = _demo_metadata_for_candidate(str(clip.get("candidate_key") or ""))
    if not metadata:
        return clip

    clip.update({key: value for key, value in metadata.items() if value is not None})
    clip["event_label"] = clip.get("event_label") or clip.get("caption_text") or "Match Moment"
    clip["short_description"] = clip.get("short_description") or clip.get("caption_text") or "Indexed match moment."
    clip["timestamp_label"] = _format_demo_timestamp(clip.get("source_start_sec"))
    clip["caption_text"] = clip.get("caption_text") or clip["event_label"]
    clip["event_type"] = clip.get("event_type") or clip.get("event_family") or "unresolved_or_ambiguous_action"
    source_start_sec = float(clip.get("source_start_sec") or 0.0)
    source_end_sec = float(clip.get("source_end_sec") or source_start_sec)
    clip["output_duration_sec"] = max(
        float(clip.get("output_duration_sec") or 0.0),
        max(source_end_sec - source_start_sec, 0.0),
    )
    return clip


def _build_demo_query_response(query: str, clips: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    base_result = run_clip_query(query, clips, event_summary={}, review_summary={}, mode=mode)
    normalized_query = str(base_result.get("normalized_query") or "").lower()

    if "goal" in normalized_query:
        requested_family = "goal"
        explanation = "Showing only goal-like moments for this demo query."
    elif "save" in normalized_query:
        requested_family = "save"
        explanation = "Showing only clear goalkeeper saves for this demo query."
    elif "dribble" in normalized_query:
        requested_family = "dribble"
        explanation = "Showing only player-carry and dribble-like moments for this demo query."
    else:
        return base_result

    filtered = [
        {
            "candidate_key": clip.get("candidate_key"),
            "score": 1.0,
            "confidence": "high",
            "event_label": clip.get("event_label"),
            "timestamp_label": clip.get("timestamp_label"),
            "short_description": clip.get("short_description"),
            "event_type": clip.get("event_type"),
        }
        for clip in clips
        if clip.get("event_family") == requested_family
    ][:3]

    limitations = list(base_result.get("intent", {}).get("limitations", []) or [])
    base_result["intent"]["limitations"] = limitations
    base_result["results"] = filtered
    base_result["summary"] = {
        **base_result.get("summary", {}),
        "overall_confidence": "high" if filtered else "low",
        "result_count": len(filtered),
        "strong_match_count": len(filtered),
        "message": explanation if filtered else "No strong indexed clips matched this request. Try a supported football event query.",
        "query_result_quality_tier": "high" if filtered else "low",
        "fallback_used": False,
        "fallback_reason": None,
    }
    return base_result

# Global orchestrator instance
_pipeline_config = PipelineConfig(
    sample_fps=2.0,
    target_shorts=5,
    max_final_exports=8,
    min_clip_len=8.0,
    max_clip_len=12.0,
    final_render_export_enabled=True,
    render_execution_enabled=True,
    publishing_layer_enabled=True,
    direct_publishing_enabled=True,
    youtube_preview_only_enabled=True,
    min_goal_score=0.50,
    min_overall_event_score=0.45,
    # Skip frame-by-frame OCR — this was the 7-minute hang
    pipeline_execution_mode="debug_synthetic",
    demo_mode_enabled=True,
    demo_skip_scoreboard_ocr=True,
    demo_min_clip_count=5,
)
orchestrator = FootballPipelineOrchestrator(cfg=_pipeline_config)
job_store = JobStore(_pipeline_config.job_store_path)
job_runner = DurableJobRunner(
    job_store=job_store,
    config=_pipeline_config,
    job_executor=orchestrator.run_full_pipeline,
)

# Track job metadata (in-memory)
_jobs: dict[str, dict[str, Any]] = {}

# Stripe Configuration
# Mock values are allowed in dev (DEBUG=1). In production they must be real keys.
_STRIPE_KEY = os.getenv("STRIPE_SECRET_KEY", "sk_test_mock")
_STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "whsec_mock")
if not _DEBUG:
    if _STRIPE_KEY in ("sk_test_mock", "") or not _STRIPE_KEY.startswith(("sk_live_", "sk_test_")):
        raise RuntimeError(
            "STRIPE_SECRET_KEY is not set to a valid key. "
            "Set STRIPE_SECRET_KEY=sk_live_... or run with DEBUG=1 for dev mode."
        )
    if _STRIPE_WEBHOOK_SECRET in ("whsec_mock", ""):
        raise RuntimeError(
            "STRIPE_WEBHOOK_SECRET is not set. "
            "Set STRIPE_WEBHOOK_SECRET=whsec_... or run with DEBUG=1 for dev mode."
        )
stripe.api_key = _STRIPE_KEY
STRIPE_WEBHOOK_SECRET = _STRIPE_WEBHOOK_SECRET
SESSION_COOKIE_NAME = "omegaclips_session"
SESSION_COOKIE_MAX_AGE_SEC = 60 * 60 * 24  # 24 hours; was 30 days — reduced for security
# True when running behind HTTPS. Set HTTPS_ENABLED=1 in production.
_HTTPS_ENABLED = os.getenv("HTTPS_ENABLED", "").lower() in ("1", "true", "yes")


def _upload_error_response(
    *,
    status_code: int,
    stage: str,
    error_code: str,
    message: str,
    technical_details: str | None = None,
) -> JSONResponse:
    """Return a structured upload error payload for the frontend and logs."""
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": False,
            "response_type": "upload_error",
            "error_code": error_code,
            "message": message,
            "technical_details": technical_details,
            "stage": stage,
            "limits": {
                "soft_upload_limit_bytes": orchestrator.cfg.soft_upload_limit_bytes,
                "max_upload_size_bytes": orchestrator.cfg.max_upload_size_bytes,
                "soft_upload_limit_label": format_upload_limit(orchestrator.cfg.soft_upload_limit_bytes),
                "max_upload_size_label": format_upload_limit(orchestrator.cfg.max_upload_size_bytes),
            },
        },
    )


def _set_session_cookie(response: JSONResponse, session_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        httponly=True,
        samesite="lax",
        secure=_HTTPS_ENABLED,  # True in prod (set HTTPS_ENABLED=1); False for local HTTP dev
        max_age=SESSION_COOKIE_MAX_AGE_SEC,
        path="/",
    )


def _clear_session_cookie(response: JSONResponse) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def _get_session_user(request: Request | None) -> dict[str, Any] | None:
    if request is None:
        return None
    # Identity is determined solely by the session cookie.
    # query-param user_id is intentionally NOT trusted — it allowed spoofing any account.
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    return job_store.get_user_by_session(session_token)


def _require_session_user(request: Request) -> dict[str, Any]:
    user = _get_session_user(request)
    if user is None:
        raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail="Login required")
    return user


def _check_job_access(job_id: str, request: Request) -> None:
    """Raise 401/403 unless the caller owns job_id. Demo job is always public."""
    if job_id in {DEMO_JOB_ID, DEMO_JOB_ALIAS}:
        return
    user = _get_session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    owner_id = job_store.get_job_user_id(job_id)
    if owner_id and owner_id != user["user_id"]:
        raise HTTPException(status_code=403, detail="Forbidden")


def _resolve_request_user_id(
    request: Request | None,
    *,
    fallback_user_id: str = "mock_user",
) -> str:
    # Session cookie is the only trusted identity source.
    # payload/query-param user_id are no longer accepted — they allowed account spoofing.
    request_user = _get_session_user(request)
    if request_user is not None:
        return str(request_user["user_id"])
    # In dev (DEBUG=1) fall back to mock_user so local testing still works without login.
    return fallback_user_id


def _build_authenticated_user_view(user: dict[str, Any]) -> dict[str, Any]:
    user_id = str(user["user_id"])
    plan = job_store.get_user_plan(user_id)
    credits = job_store.get_user_credits(user_id)
    return {
        "user_id": user_id,
        "email": user.get("email", user_id),
        "display_name": user.get("display_name"),
        "plan": plan,
        "credits_remaining": credits,
    }


@app.get("/api/demo")
def get_demo_job():
    """Returns the primary demo job for the growth engine."""
    _sync_jobs_cache_from_store()
    demo_job = _jobs.get(DEMO_JOB_ID)
    if not demo_job:
        return {
            "ok": False,
            "error": "Configured demo job is missing",
            "message": f"Demo job {DEMO_JOB_ID} is not available in this workspace.",
            "demo_job_id": DEMO_JOB_ID,
        }

    return {
        "ok": True,
        "job_id": demo_job["job_id"],
        "demo_job_id": DEMO_JOB_ID,
        "title": demo_job["title"],
        "clips": _build_job_clips(demo_job["job_id"], demo_job),
    }



@app.post("/api/auth/signup")
@limiter.limit("10/hour")
def signup(request: Request, payload: dict[str, Any] = Body(...)):
    email = str(payload.get("email") or "").strip()
    password = str(payload.get("password") or "")
    display_name = str(payload.get("display_name") or "").strip() or None
    try:
        user = job_store.create_user(email=email, password=password, display_name=display_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    session_token = job_store.create_session(user["user_id"])
    response = JSONResponse(
        content={
            "ok": True,
            "message": "Account created",
            "user": _build_authenticated_user_view(user),
        }
    )
    _set_session_cookie(response, session_token)
    return response


@app.post("/api/auth/login")
@limiter.limit("5/15minutes")
def login(request: Request, payload: dict[str, Any] = Body(...)):
    email = str(payload.get("email") or "").strip()
    password = str(payload.get("password") or "")
    user = job_store.authenticate_user(email=email, password=password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    session_token = job_store.create_session(user["user_id"])
    response = JSONResponse(
        content={
            "ok": True,
            "message": "Logged in",
            "user": _build_authenticated_user_view(user),
        }
    )
    _set_session_cookie(response, session_token)
    return response


@app.post("/api/auth/logout")
def logout(request: Request):
    session_token = request.cookies.get(SESSION_COOKIE_NAME)
    job_store.delete_session(session_token)
    response = JSONResponse(content={"ok": True, "message": "Logged out"})
    _clear_session_cookie(response)
    return response


@app.get("/api/auth/session")
def get_auth_session(request: Request):
    user = _get_session_user(request)
    if user is None:
        return JSONResponse(status_code=401, content={"ok": False, "authenticated": False})
    return {
        "ok": True,
        "authenticated": True,
        "user": _build_authenticated_user_view(user),
    }


# ─── Password Reset (secure token-based flow) ───────────────────────────────
import hashlib as _hashlib
import hmac as _hmac
import secrets as _reset_secrets

_RESET_TOKEN_SECRET = os.getenv("RESET_TOKEN_SECRET", _reset_secrets.token_hex(32))
_RESET_TOKEN_EXPIRY_MINUTES = 15


def _send_reset_email(to_email: str, reset_url: str) -> None:
    """Send a password reset email via SendGrid or SES based on EMAIL_PROVIDER."""
    provider = os.getenv("EMAIL_PROVIDER", "").strip().lower()
    from_email = os.getenv("EMAIL_FROM", "noreply@omegaclips.com")
    subject = "Reset your OmegaClips password"
    html_body = (
        f"<p>You requested a password reset for your OmegaClips account.</p>"
        f'<p><a href="{reset_url}">Click here to reset your password</a> (expires in 15 minutes)</p>'
        f"<p>If you did not request this, you can safely ignore this email.</p>"
    )
    if provider == "sendgrid":
        import sendgrid
        from sendgrid.helpers.mail import Mail
        sg = sendgrid.SendGridAPIClient(api_key=os.environ["SENDGRID_API_KEY"])
        sg.send(Mail(from_email=from_email, to_emails=to_email, subject=subject, html_content=html_body))
    elif provider == "ses":
        import boto3
        boto3.client("ses", region_name=os.getenv("AWS_REGION", "us-east-1")).send_email(
            Source=from_email,
            Destination={"ToAddresses": [to_email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Html": {"Data": html_body, "Charset": "UTF-8"}},
            },
        )
    else:
        raise ValueError(f"Unknown EMAIL_PROVIDER: {provider!r}. Supported values: sendgrid, ses")


def _generate_reset_token(email: str) -> str:
    """Generate an HMAC reset token with embedded expiry timestamp."""
    normalized = email.strip().lower()
    expires = int(time.time()) + (_RESET_TOKEN_EXPIRY_MINUTES * 60)
    payload_str = f"{normalized}:{expires}"
    signature = _hmac.new(_RESET_TOKEN_SECRET.encode(), payload_str.encode(), _hashlib.sha256).hexdigest()
    return f"{payload_str}:{signature}"

def _verify_reset_token(token: str) -> str | None:
    """Verify a reset token and return the email if valid, None if expired/invalid."""
    parts = token.split(":")
    if len(parts) != 3:
        return None
    email_part, expires_str, signature = parts
    try:
        expires = int(expires_str)
    except ValueError:
        return None
    if int(time.time()) > expires:
        return None  # Expired
    expected_payload = f"{email_part}:{expires_str}"
    expected_sig = _hmac.new(_RESET_TOKEN_SECRET.encode(), expected_payload.encode(), _hashlib.sha256).hexdigest()
    if not _hmac.compare_digest(signature, expected_sig):
        return None  # Tampered
    return email_part


@app.post("/api/auth/request-password-reset")
@limiter.limit("5/15minutes")
def request_password_reset(request: Request, payload: dict[str, Any] = Body(...)):
    """Request a password reset — generates a token.
    In production with EMAIL_PROVIDER set, this emails the link.
    Without EMAIL_PROVIDER, it returns the token directly (dev mode only).
    """
    email = str(payload.get("email") or "").strip().lower()
    user = job_store.get_user(email)
    # Always return success to prevent user enumeration
    if user is None:
        return {"ok": True, "message": "If an account exists with this email, a reset link has been sent."}

    token = _generate_reset_token(email)
    email_provider = os.getenv("EMAIL_PROVIDER", "").strip().lower()

    if email_provider:
        reset_url = f"{FRONTEND_URL}/forgot-password?token={token}"
        try:
            _send_reset_email(email, reset_url)
            logger.info("Password reset email sent to %s via %s", email, email_provider)
        except Exception as exc:
            logger.error("Failed to send password reset email to %s: %s", email, exc)
    elif _DEBUG:
        return {"ok": True, "message": "Reset token generated (dev mode)", "token": token}
    else:
        logger.info("Password reset requested for %s but EMAIL_PROVIDER not configured", email)

    return {"ok": True, "message": "If an account exists with this email, a reset link has been sent."}


@app.post("/api/auth/reset-password")
@app.post("/api/auth/reset-demo-password")
@app.post("/api/auth/reset-demo-password/")
@limiter.limit("5/15minutes")
def reset_password(request: Request, payload: dict[str, Any] = Body(...)):
    """Reset password using a valid token (or legacy demo code in DEBUG mode only)."""
    logger.info("Password reset attempt for %s", payload.get("email"))
    email = str(payload.get("email") or "").strip()
    new_password = str(payload.get("password") or "")
    token = str(payload.get("token") or payload.get("security_code") or "").strip()

    # Legacy demo code support — ONLY in DEBUG mode
    if _DEBUG and token == "OMEGACLIPS_DEMO_2026":
        user = job_store.get_user(email)
        if user is None:
            raise HTTPException(status_code=404, detail="No account found with this email")
        if len(new_password) < 8:
            raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
        job_store.update_user_password(user["user_id"], new_password)
        return {"ok": True, "message": "Password reset successfully (demo mode)"}

    # Production: verify HMAC token
    verified_email = _verify_reset_token(token)
    if verified_email is None:
        raise HTTPException(status_code=401, detail="Invalid or expired reset token")

    if verified_email != email.strip().lower():
        raise HTTPException(status_code=401, detail="Token does not match the provided email")

    user = job_store.get_user(email)
    if user is None:
        raise HTTPException(status_code=404, detail="No account found with this email")

    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    job_store.update_user_password(user["user_id"], new_password)
    return {"ok": True, "message": "Password reset successfully"}


def _load_upload_pipeline_module():
    module_path = Path(__file__).parent / "football_pipeline" / "orchestrator" / "upload_pipeline.py"
    spec = importlib.util.spec_from_file_location("football_pipeline.server_upload_pipeline", module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load upload pipeline module from {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_jobs_from_workspace():
    """Load job records from workspace directories."""
    workspace = orchestrator.cfg.workspace_dir
    if not workspace.exists():
        return
    
    for job_dir in sorted(workspace.glob("job_*")):
        job_id = job_dir.name
        if job_id in _jobs:
            continue  # Already registered
        
        summary_path = job_dir / "pipeline_summary.json"
        if summary_path.exists():
            try:
                summary = json.loads(summary_path.read_text(encoding="utf-8"))
                truth_summary = _safe_read_json(job_dir / "truth_source_summary.json")
                _jobs[job_id] = {
                    "job_id": job_id,
                    "title": summary.get("source_video", job_id),
                    "source_video": summary.get("source_video", ""),
                    "source_video_name": Path(summary.get("source_video", "")).name if summary.get("source_video") else "unknown",
                    "status": summary.get("status", "unknown"),
                    "created_at": summary.get("created_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "total_clips": summary.get("total_clips", 0),
                    "rendered_clips": summary.get("rendered_clips", 0),
                    "blocked_count": 0,
                    "suppressed_count": 0,
                    "warning_count": 0,
                    "pipeline_stage": "export_ready" if summary.get("status") == "complete" else "analysis",
                    "progress_percent": 100 if summary.get("status") == "complete" else 0,
                    "output_files": summary.get("output_files", []),
                    "exports_dir": summary.get("exports_dir", ""),
                    "job_dir": summary.get("job_dir", str(job_dir)),
                    "execution_mode": summary.get("execution_mode", truth_summary.get("execution_mode", "allow_fallback")),
                    "truth_stage_summary": summary.get("truth_stage_summary", truth_summary.get("truth_stage_summary", {})),
                    "truth_counts": summary.get("truth_counts", truth_summary.get("truth_counts", {})),
                    "product_safe_truth_state": summary.get("product_safe_truth_state", truth_summary.get("product_safe_truth_state", "not_safe_for_claims")),
                    "user_visible_synthetic_present": summary.get("user_visible_synthetic_present", truth_summary.get("user_visible_synthetic_present", False)),
                }
            except Exception:
                pass


def _job_record_to_cache_dict(job_record) -> dict[str, Any]:
    artifact_index = dict(job_record.artifact_index or {})
    fallback_job_dir = orchestrator.cfg.workspace_dir / job_record.job_id
    candidate_job_dir = job_record.job_dir or artifact_index.get("job_dir") or ""
    if candidate_job_dir:
        job_dir = str(candidate_job_dir)
    elif fallback_job_dir.exists():
        job_dir = str(fallback_job_dir)
    else:
        job_dir = ""
    pipeline_summary = _safe_read_json(Path(job_dir) / "pipeline_summary.json") if job_dir else {}
    truth_summary = _safe_read_json(Path(job_dir) / "truth_source_summary.json") if job_dir else {}
    render_execution_summary = _safe_read_json(Path(job_dir) / "debug" / "render_execution_summary.json") if job_dir else {}
    recovered_output_files = [
        str(entry.get("output_file_path"))
        for entry in render_execution_summary.get("execution_results", [])
        if entry.get("output_file_path")
    ]
    output_files = list(job_record.output_files or pipeline_summary.get("output_files", []) or recovered_output_files or [])
    blockers = list(pipeline_summary.get("blockers", []) or [])
    warnings = list(pipeline_summary.get("warnings", []) or [])
    event_summary = _safe_read_json(Path(job_dir) / "debug" / "event_typing_summary.json") if job_dir else {}
    total_clips = int(
        pipeline_summary.get("total_clips", 0)
        or len(event_summary.get("events", []) or [])
        or len(render_execution_summary.get("execution_results", []) or [])
        or 0
    )
    rendered_clips = int(
        pipeline_summary.get("rendered_clips", 0)
        or len([path for path in output_files if Path(path).exists()])
        or 0
    )
    status_map = {
        "queued": "queued",
        "running": "running",
        "completed": "complete",
        "completed_with_warnings": "complete",
        "failed": "failed",
        "blocked": "blocked",
        "cancelled": "cancelled",
        "recoverable_interrupted": "recoverable_interrupted",
    }
    return {
        "job_id": job_record.job_id,
        "title": job_record.title or Path(job_record.source_file_path).name,
        "source_video": job_record.source_file_path,
        "source_video_name": Path(job_record.source_file_path).name,
        "status": status_map.get(job_record.status, job_record.status),
        "durable_status": job_record.status,
        "created_at": job_record.created_at,
        "updated_at": job_record.updated_at,
        "started_at": job_record.started_at,
        "finished_at": job_record.finished_at,
        "total_clips": total_clips,
        "rendered_clips": rendered_clips,
        "blocked_count": len(blockers),
        "suppressed_count": 0,
        "warning_count": len(warnings),
        "pipeline_stage": job_record.current_stage,
        "progress_percent": job_record.progress_percent,
        "output_files": output_files,
        "exports_dir": pipeline_summary.get("exports_dir", ""),
        "job_dir": job_dir,
        "execution_mode": job_record.execution_mode,
        "truth_stage_summary": truth_summary.get("truth_stage_summary", pipeline_summary.get("truth_stage_summary", {})),
        "truth_counts": truth_summary.get("truth_counts", pipeline_summary.get("truth_counts", {})),
        "product_safe_truth_state": job_record.truth_state or truth_summary.get("product_safe_truth_state", "not_safe_for_claims"),
        "user_visible_synthetic_present": truth_summary.get("user_visible_synthetic_present", False),
        "retry_count": job_record.retry_count,
        "retryable": job_record.status in {"failed", "recoverable_interrupted"},
        "last_error_code": job_record.last_error_code,
        "last_error_message": job_record.last_error_message,
        "artifact_index": artifact_index,
        "plan": job_store.get_user_plan(job_store.get_job_user_id(job_record.job_id) or "mock_user"),
    }


def _sync_jobs_cache_from_store() -> None:
    _jobs.clear()
    for job_record in job_store.list_jobs():
        _jobs[job_record.job_id] = _job_record_to_cache_dict(job_record)


def _get_job_cache(job_id: str) -> dict[str, Any]:
    _sync_jobs_cache_from_store()
    if job_id == DEMO_JOB_ALIAS:
        job_id = DEMO_JOB_ID
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return _jobs[job_id]


def _safe_read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _job_paths(job: dict[str, Any]) -> dict[str, Path]:
    job_dir = Path(job.get("job_dir", ""))
    workspace_dir = orchestrator.cfg.workspace_dir
    return {
        "job_dir": job_dir,
        "debug_dir": job_dir / "debug",
        "clips_dir": job_dir / "clips",
        "long_form_dir": job_dir / "long_form",
        "exports_dir": Path(job.get("exports_dir", "")) if job.get("exports_dir") else job_dir / "__missing_exports_dir__",
        "uploads_exports_dir": workspace_dir / "uploads" / "exports",
        "input_exports_dir": workspace_dir.parent / "input" / "exports",
    }


def _load_render_artifacts(job: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    paths = _job_paths(job)
    debug_dir = paths["debug_dir"]
    exec_data = _safe_read_json(debug_dir / "render_execution_summary.json")
    plan_data = _safe_read_json(debug_dir / "final_render_plan_summary.json")
    return exec_data, plan_data


def _load_review_artifacts(job: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    paths = _job_paths(job)
    debug_dir = paths["debug_dir"]
    event_data = _safe_read_json(debug_dir / "event_typing_summary.json")
    review_data = _safe_read_json(debug_dir / "review_stage_summary.json")
    return event_data, review_data


def _load_truth_summary(job: dict[str, Any]) -> dict[str, Any]:
    paths = _job_paths(job)
    return _safe_read_json(paths["job_dir"] / "truth_source_summary.json")


def _job_public_view(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"],
        "title": job.get("title", job["job_id"]),
        "source_video_name": job.get("source_video", "unknown"),
        "status": job.get("status", "unknown"),
        "durable_status": job.get("durable_status", job.get("status", "unknown")),
        "created_at": job.get("created_at", ""),
        "updated_at": job.get("updated_at", ""),
        "total_clips": job.get("total_clips", 0),
        "ready_clips": job.get("rendered_clips", 0),
        "blocked_clips": job.get("blocked_count", 0),
        "suppressed_clips": job.get("suppressed_count", 0),
        "warning_clips": job.get("warning_count", 0),
        "pipeline_stage": job.get("pipeline_stage", "unknown"),
        "progress_percent": job.get("progress_percent", 0),
        "execution_mode": job.get("execution_mode", orchestrator.cfg.pipeline_execution_mode),
        "truth_stage_summary": job.get("truth_stage_summary", {}),
        "truth_counts": job.get("truth_counts", {}),
        "product_safe_truth_state": job.get("product_safe_truth_state", "not_safe_for_claims"),
        "user_visible_synthetic_present": job.get("user_visible_synthetic_present", False),
        "retry_count": job.get("retry_count", 0),
        "retryable": job.get("retryable", False),
        "last_error_code": job.get("last_error_code"),
        "last_error_message": job.get("last_error_message"),
    }


def _load_distribution_artifacts(job: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    paths = _job_paths(job)
    job_dir = paths["job_dir"]
    metadata_variants = _safe_read_json(job_dir / "metadata_variants_summary.json")
    distribution_plan = _safe_read_json(job_dir / "distribution_planning_summary.json")
    distribution_history = _safe_read_json(job_dir / "distribution_history_summary.json")
    return metadata_variants, distribution_plan, distribution_history


def _protected_job_ids() -> set[str]:
    return {DEMO_JOB_ID, DEMO_JOB_ALIAS}


def _job_media_paths(job: dict[str, Any]) -> set[Path]:
    paths: set[Path] = set()
    source_video = job.get("source_video")
    if source_video:
        paths.add(Path(str(source_video)).resolve())
    for output_path in job.get("output_files", []) or []:
        if output_path:
            paths.add(Path(str(output_path)).resolve())

    job_dir = Path(str(job.get("job_dir", "") or ""))
    if job_dir.exists():
        render_execution_summary = _safe_read_json(job_dir / "debug" / "render_execution_summary.json")
        for entry in render_execution_summary.get("execution_results", []) or []:
            output_file_path = entry.get("output_file_path")
            if output_file_path:
                paths.add(Path(str(output_file_path)).resolve())
    return paths


def _protected_media_paths() -> set[Path]:
    protected_paths: set[Path] = set()
    _sync_jobs_cache_from_store()
    for protected_job_id in _protected_job_ids():
        job = _jobs.get(protected_job_id)
        if job:
            protected_paths.update(_job_media_paths(job))
    return protected_paths


def _resolve_downloadable_files(job: dict[str, Any]) -> dict[str, Path]:
    paths = _job_paths(job)
    resolved: dict[str, Path] = {}
    for search_dir in (
        paths["clips_dir"],
        paths["long_form_dir"],
        paths["exports_dir"],
        paths["uploads_exports_dir"],
        paths["input_exports_dir"],
        paths["job_dir"],
    ):
        if search_dir and search_dir.exists():
            for mp4 in sorted(search_dir.glob("*.mp4")):
                resolved.setdefault(mp4.name, mp4)
    for output_path in job.get("output_files", []):
        mp4 = Path(output_path)
        if mp4.exists():
            resolved.setdefault(mp4.name, mp4)
    return resolved


def _find_long_form_assets(job_id: str, job: dict[str, Any]) -> list[dict[str, Any]]:
    paths = _job_paths(job)
    is_demo = job_id in {DEMO_JOB_ID, DEMO_JOB_ALIAS}
    assets: list[dict[str, Any]] = []
    for mp4 in sorted(paths["long_form_dir"].glob("*.mp4")):
        label = mp4.stem.replace("_", " ").title()
        if mp4.name == "demo_long_form_recap.mp4":
            label = "Connected Match Recap"
        elif mp4.name == "match_highlights.mp4":
            label = "Full Match Highlights"
        preview_url = f"/api/clips/{job_id}/{mp4.name}"
        download_url = f"/api/jobs/{job_id}/download/{mp4.name}"
        assets.append(
            {
                "label": label,
                "filename": mp4.name,
                # Fields the frontend RenderOutputEntry mapper expects
                "candidate_key": mp4.stem,
                "render_plan_id": mp4.stem,
                "execution_id": mp4.stem,
                "output_file_path": str(mp4),
                "output_file_exists": True,   # glob only returns existing files
                "render_execution_status": "render_succeeded",
                "output_duration_sec": 0,
                "output_width": 0,
                "output_height": 0,
                "render_qc_score": 0.0,
                "audio_present": True,
                "preview_url": preview_url,
                "download_url": download_url,
                "export_url": download_url,
                "kind": "long_form_demo" if is_demo else "long_form",
                "playable": True,
            }
        )
    return assets


def _find_demo_context_clip(job_id: str, job: dict[str, Any]) -> dict[str, Any] | None:
    if job_id not in {DEMO_JOB_ID, DEMO_JOB_ALIAS}:
        return None
    paths = _job_paths(job)
    clip_path = paths["long_form_dir"] / "goal_context_evt_000.mp4"
    if not clip_path.exists():
        return None
    return {
        "label": "Extended Goal Context",
        "filename": clip_path.name,
        "preview_url": f"/api/clips/{DEMO_JOB_ID}/{clip_path.name}",
        "download_url": f"/api/jobs/{DEMO_JOB_ID}/download/{clip_path.name}",
        "before_seconds": _DEMO_DEFAULT_PRE_SEC,
        "after_seconds": _DEMO_DEFAULT_POST_SEC,
        "event_label": "Goal",
    }


def _billing_failure_response(*, action: str, cost: int) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "ok": False,
            "error_code": "usage_limit_exceeded",
            "message": f"Insufficient credits for {action.replace('_', ' ')}. Cost: {cost}. Please upgrade.",
            "action": action,
            "cost": cost,
        },
    )


def _consume_download_credits(*, user_id: str, clip_count: int, action: str = "short_clip") -> JSONResponse | None:
    cost_per_clip = int(billing.CREDIT_COSTS.get(action, 0) or 0)
    total_cost = cost_per_clip * max(clip_count, 0)
    if total_cost <= 0:
        return None
    if job_store.deduct_credits(user_id, total_cost):
        return None
    return _billing_failure_response(action=action, cost=total_cost)


def _merge_clip_entry(
    job_id: str,
    execution_entry: dict[str, Any],
    plan_entry: dict[str, Any] | None,
    resolved_files: dict[str, Path],
    job: dict[str, Any] | None = None,
) -> dict[str, Any]:
    plan_entry = plan_entry or {}
    output_file_path = execution_entry.get("output_file_path") or ""
    output_path = Path(output_file_path) if output_file_path else None
    if output_path and output_path.exists():
        resolved_path = output_path
    else:
        resolved_path = resolved_files.get(output_path.name if output_path else "")

    filename = resolved_path.name if resolved_path else ""
    caption_mode = (
        plan_entry.get("caption_mode_label")
        or execution_entry.get("caption_mode_label")
        or "text_suppressed_for_visual_clarity"
    )
    caption_style = (
        plan_entry.get("caption_style_label")
        or execution_entry.get("caption_style_label")
        or "minimal_clean"
    )
    caption_text = " ".join(
        part.strip()
        for part in [
            str(plan_entry.get("primary_caption_text", "") or ""),
            str(plan_entry.get("secondary_caption_text", "") or ""),
        ]
        if part and part.strip()
    ).strip()

    truth_annotation = derive_downstream_truth(
        [execution_entry, plan_entry],
        local_truth_source="real",
    )

    cand_key = execution_entry.get("candidate_key") or plan_entry.get("candidate_key") or ""
    evt_type = plan_entry.get("event_type_label")
    if not evt_type and job:
        events = job.get("artifact_index", {}).get("event_typing_summary", {}).get("events", [])
        for ev in events:
            if ev.get("candidate_key") == cand_key:
                evt_type = ev.get("event_type_label")
                break
    
    merged = {
        **plan_entry,
        **execution_entry,
        "candidate_key": cand_key,
        "render_plan_id": execution_entry.get("render_plan_id") or plan_entry.get("render_plan_id") or "",
        "event_id": plan_entry.get("event_id", ""),
        "event_type": evt_type or "unresolved_or_ambiguous_action",
        "caption_mode": caption_mode,
        "caption_style": caption_style,
        "caption_text": caption_text,
        "output_file_path": str(resolved_path) if resolved_path else output_file_path,
        "output_file_exists": bool(resolved_path and resolved_path.exists()),
        "download_url": f"/api/jobs/{job_id}/download/{filename}" if filename else "",
        "preview_url": f"/api/clips/{job_id}/{filename}" if filename else "",
        "poster_url": f"/api/thumbs/{job_id}/{filename}" if filename else "",
        "render_status": execution_entry.get("render_execution_status", "render_failed"),
        "export_status": plan_entry.get("export_status", "blocked_from_export"),
        "crop_strategy": plan_entry.get("render_style_profile", {}).get("crop_strategy_label", "fallback_stable_crop"),
        "composition_strategy": plan_entry.get("render_style_profile", {}).get("composition_strategy_label", "fallback_safe_composition"),
        "caption_expected_count": execution_entry.get("caption_expected_count", plan_entry.get("caption_expected_count", 0)),
        "caption_rendered_count": execution_entry.get("caption_rendered_count", plan_entry.get("caption_rendered_count", 0)),
        "caption_render_status": execution_entry.get("caption_render_status", plan_entry.get("caption_render_status", "")),
        "caption_render_failure_stage": execution_entry.get("caption_render_failure_stage", plan_entry.get("caption_render_failure_stage", "none")),
        "caption_render_warning": execution_entry.get("caption_render_warning", plan_entry.get("caption_render_warning", "")),
        "caption_suppression_reason": execution_entry.get("caption_suppression_reason", plan_entry.get("caption_suppression_reason", "")),
        **truth_annotation,
    }
    if job_id in {DEMO_JOB_ID, DEMO_JOB_ALIAS}:
        merged = _decorate_demo_clip_metadata(merged)
    return merged


def _build_job_clips(job_id: str, job: dict[str, Any]) -> list[dict[str, Any]]:
    exec_data, plan_data = _load_render_artifacts(job)
    resolved_files = _resolve_downloadable_files(job)
    plan_lookup = {
        str(entry.get("render_plan_id") or entry.get("candidate_key")): entry
        for entry in plan_data.get("render_plans", [])
    }

    clips: list[dict[str, Any]] = []
    seen: set[str] = set()
    for execution_entry in exec_data.get("execution_results", []):
        key = str(execution_entry.get("render_plan_id") or execution_entry.get("candidate_key"))
        clip = _merge_clip_entry(job_id, execution_entry, plan_lookup.get(key), resolved_files, job)
        seen.add(clip["candidate_key"])
        clips.append(clip)

    for filename, resolved_path in resolved_files.items():
        if resolved_path.parent.name == "long_form":
            continue
        candidate_key = resolved_path.stem.split("__")[0] if "__" in resolved_path.stem else resolved_path.stem
        if candidate_key in seen:
            continue
        clips.append({
            "candidate_key": candidate_key,
            "render_plan_id": "",
            "execution_id": f"file_{candidate_key}",
            "event_type": "unresolved_or_ambiguous_action",
            "caption_mode": "text_suppressed_for_visual_clarity",
            "caption_style": "minimal_clean",
            "caption_text": "",
            "render_status": "render_succeeded",
            "export_status": "ready_for_export",
            "output_file_path": str(resolved_path),
            "output_file_exists": True,
            "output_duration_sec": 0.0,
            "output_width": 1080,
            "output_height": 1920,
            "render_qc_score": 0.0,
            "render_qc_score_v2": 0.0,
            "export_priority_score": 0.0,
            "crop_strategy": "fallback_stable_crop",
            "composition_strategy": "fallback_safe_composition",
            "dynamic_crop_applied": False,
            "audio_present": False,
            "text_render_style": "none",
            "render_blockers": [],
            "render_warnings": [],
            "visual_quality_flags": [],
            "render_execution_rationale": f"Resolved downloadable clip {candidate_key}",
            "download_url": f"/api/jobs/{job_id}/download/{filename}",
            "preview_url": f"/api/clips/{job_id}/{filename}",
            "poster_url": f"/api/thumbs/{job_id}/{filename}",
            "caption_expected_count": 0,
            "caption_rendered_count": 0,
            "caption_render_status": "captions_missing_upstream",
            "caption_render_failure_stage": "none",
            "caption_render_warning": "",
            "caption_suppression_reason": "",
            **classify_reconstructed("clip_state_rebuilt_from_discovered_output_file"),
        })
        if job_id in {DEMO_JOB_ID, DEMO_JOB_ALIAS}:
            clips[-1] = _decorate_demo_clip_metadata(clips[-1])

    clips.sort(key=lambda entry: float(entry.get("export_priority_score", 0.0) or 0.0), reverse=True)
    return clips


# Load existing jobs on startup
_load_jobs_from_workspace()

# ─── Health Check ───────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "orchestrator": "FootballPipelineOrchestrator"}


# ─── Dashboard ──────────────────────────────────────────────────────

@app.get("/api/dashboard")
def dashboard(request: Request):
    """Dashboard metrics derived from the current user's jobs."""
    user = _get_session_user(request)
    if not user:
        return {
            "total_jobs": 0,
            "total_clips": 0,
            "ready_clips": 0,
            "blocked_clips": 0,
            "processing": 0,
            "jobs": [],
        }

    _sync_jobs_cache_from_store()
    user_id = user["user_id"]
    user_job_ids = set(job_store.list_user_job_ids(user_id))
    
    user_jobs = [j for jid, j in _jobs.items() if jid in user_job_ids]
    
    total_clips = sum(j.get("total_clips", 0) for j in user_jobs)
    ready_clips = sum(j.get("rendered_clips", 0) for j in user_jobs)
    blocked_clips = sum(j.get("blocked_count", 0) for j in user_jobs)
    processing = sum(1 for j in user_jobs if j.get("durable_status") in {"queued", "running"})

    return {
        "total_jobs": len(user_jobs),
        "total_clips": total_clips,
        "ready_clips": ready_clips,
        "blocked_clips": blocked_clips,
        "processing": processing,
        "jobs": sorted([_job_public_view(j) for j in user_jobs], key=lambda x: x.get("created_at", ""), reverse=True),
    }


# ─── Jobs List ──────────────────────────────────────────────────────

@app.get("/api/jobs")
def list_jobs(request: Request):
    """List all jobs with basic info for the current user."""
    user = _get_session_user(request)
    if user is None:
        return {"jobs": []}
    
    _sync_jobs_cache_from_store()
    user_id = user["user_id"]
    
    # Filter the memory cache by ownership links in the DB
    user_job_ids = set(job_store.list_user_job_ids(user_id))
    
    jobs = [_job_public_view(j) for jid, j in _jobs.items() if jid in user_job_ids]
    # Sort by created_at DESC
    jobs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return {"jobs": jobs}


# ─── Create Job (Upload + Run Pipeline) ─────────────────────────────

def _process_job_in_thread(job_id: str, video_path: str, query: str | None = None):
    """Wake the durable runner so it can claim the queued job."""
    if job_store.get_job(job_id) is None:
        raise KeyError(f"Unknown job: {job_id}")
    
    if query:
        job_store.append_artifact_index(job_id, user_intent_query=query)
        
    job_runner.wake()
    return None


def _create_job_record(
    job_id: str,
    filename: str,
    saved_file_path: str,
    query: str | None = None,
    user_id: str = "mock_user",
    sidecar_events: dict | None = None,
) -> dict[str, Any]:
    job_dir = (Path("storage/users") / user_id / "jobs" / job_id).resolve()
    job_dir.mkdir(parents=True, exist_ok=True)

    if sidecar_events:
        sidecar_path = job_dir / "sidecar_events.json"
        sidecar_path.write_text(json.dumps(sidecar_events, indent=2), encoding="utf-8")

    job_record = job_store.create_job(
        job_id=job_id,
        source_file_path=str(saved_file_path),
        title=filename,
        user_id=user_id,
        execution_mode=orchestrator.cfg.pipeline_execution_mode,
        truth_state="not_safe_for_claims",
        status="queued",
        job_dir=str(job_dir),
    )
    if query:
        job_store.append_artifact_index(job_id, user_intent_query=query)
    if sidecar_events:
        job_store.append_artifact_index(job_id, sidecar_events_path=str(job_dir / "sidecar_events.json"))

    cache_record = _job_record_to_cache_dict(job_record)
    retention_iso = (datetime.now(timezone.utc) + timedelta(days=RETENTION_DAYS)).isoformat().replace("+00:00", "Z")
    cache_record["retention_until"] = retention_iso
    return cache_record




@app.post("/api/jobs")
async def upload_video(
    request: Request,
    video: UploadFile = File(...),
    query: str | None = Form(None),
    sidecar: str | None = Form(None),
):
    """Upload a video and start the full pipeline with normalized stage-aware errors."""
    # Reject oversized requests before buffering the body (saves disk + avoids timeout)
    content_length = request.headers.get("content-length")
    if content_length:
        cl = int(content_length)
        # Allow 4 MB overhead for form fields beyond the raw video size
        if cl > orchestrator.cfg.max_upload_size_bytes + 4 * 1024 * 1024:
            return _upload_error_response(
                status_code=413,
                stage="request_validation",
                error_code="upload_too_large",
                message=f"File too large. Maximum allowed is {format_upload_limit(orchestrator.cfg.max_upload_size_bytes)}.",
            )

    user = _require_session_user(request)
    user_id = str(user["user_id"])
    plan = job_store.get_user_plan(user_id)
    limits = billing.get_tier_limits(plan)
    
    current_jobs = job_store.count_user_jobs(user_id)
    if current_jobs >= limits["max_uploads"]:
        return JSONResponse(
            status_code=403,
            content={
                "error": "upgrade_required",
                "message": f"Free tier is limited to {limits['max_uploads']} upload. Upgrade for unlimited matches."
            }
        )

    # Credit check
    analysis_cost = int(billing.CREDIT_COSTS.get("match_analysis", 10))
    if not job_store.deduct_credits(user_id, analysis_cost):
        return _billing_failure_response(action="match_analysis", cost=analysis_cost)

    parsed_sidecar: dict | None = None
    if sidecar:
        try:
            parsed_sidecar = json.loads(sidecar)
            if not isinstance(parsed_sidecar.get("events"), list):
                parsed_sidecar = None
        except (ValueError, AttributeError):
            parsed_sidecar = None

    try:
        upload_pipeline = _load_upload_pipeline_module()
        def create_job_record_for_user(job_id: str, filename: str, saved_file_path: str, query: str | None = None) -> dict[str, Any]:
            cache_record = _create_job_record(job_id, filename, saved_file_path, query, user_id=user_id, sidecar_events=parsed_sidecar)
            job_store.record_user_job(user_id=user_id, job_id=job_id)
            return cache_record

        result = await upload_pipeline.run_upload_pipeline(
            video=video,
            config=orchestrator.cfg,
            jobs_store=_jobs,
            create_job_record=create_job_record_for_user,
            kickoff_pipeline=_process_job_in_thread,
            query=query,
        )
        if result.upload_status != "completed":
            error_code = result.normalized_error_code or "upload_unknown_error"
            status_code = 500
            if error_code in {"upload_file_missing", "upload_invalid_type"}:
                status_code = 400
            elif error_code == "upload_too_large":
                status_code = 413
            stage_map = {
                "upload_file_missing": "request_validation",
                "upload_invalid_type": "request_validation",
                "upload_too_large": "validation",
                "upload_directory_unavailable": "file_save",
                "upload_save_failed": "file_save",
                "upload_job_creation_failed": "job_creation",
                "upload_pipeline_kickoff_failed": "pipeline_kickoff",
                "upload_unknown_error": "unknown",
            }
            return _upload_error_response(
                status_code=status_code,
                stage=stage_map.get(error_code, "unknown"),
                error_code=error_code,
                message=result.user_facing_error_message or "Upload failed.",
                technical_details=result.technical_error_details,
            )
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "response_type": "upload_success",
                "job_id": result.job_id,
                "saved_file_path": result.saved_file_path,
                "upload_size_bytes": result.artifacts.get("bytes_written", 0),
                "upload_status": "completed",
                "pipeline_status": "queued",
                "upload_duration_ms": result.upload_duration_ms,
                "warnings": result.warnings,
                "limits": {
                    "soft_upload_limit_bytes": orchestrator.cfg.soft_upload_limit_bytes,
                    "max_upload_size_bytes": orchestrator.cfg.max_upload_size_bytes,
                    "soft_upload_limit_label": format_upload_limit(orchestrator.cfg.soft_upload_limit_bytes),
                    "max_upload_size_label": format_upload_limit(orchestrator.cfg.max_upload_size_bytes),
                },
            },
        )
    except Exception as exc:
        logger.exception("Unexpected upload failure")
        return _upload_error_response(
            status_code=500,
            stage="unknown",
            error_code="upload_unknown_error",
            message="The upload failed due to an unexpected server error.",
            technical_details=str(exc),
        )


# ─── Job Detail ─────────────────────────────────────────────────────

@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    """Get job detail with pipeline status and ownership check."""
    user = _get_session_user(request)
    job = _get_job_cache(job_id)
    
    if job_id != DEMO_JOB_ALIAS:
        owner_id = job_store.get_job_user_id(job_id)
        if user is None or (owner_id and owner_id != user["user_id"]):
             raise HTTPException(status_code=403, detail="Forbidden: You do not own this job.")

    if job_id == DEMO_JOB_ALIAS:
        return {**job, "job_id": DEMO_JOB_ALIAS, "demo_backing_job_id": DEMO_JOB_ID}
    return job


@app.get("/api/jobs/{job_id}/render-audit/{candidate_key}")
def get_render_audit(job_id: str, candidate_key: str, request: Request):
    """Retrieve render integrity audit for a specific candidate clip."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    job_dir = Path(job.get("job_dir", ""))
    if not job_dir.exists():
        raise HTTPException(status_code=404, detail="Job directory not found")

    audit_dir = job_dir / "render_integrity"
    matches = list(audit_dir.glob(f"{candidate_key}*_audit.json"))
    if not matches:
        return JSONResponse(
            status_code=404,
            content={"ok": False, "message": "Render audit not found."},
        )

    try:
        data = json.loads(matches[0].read_text(encoding="utf-8"))
        return JSONResponse(content={"ok": True, "audit": data})
    except Exception as exc:
        logger.error("Failed to read render audit for job %s candidate %s: %s", job_id, candidate_key, exc)
        return JSONResponse(
            status_code=500,
            content={"ok": False, "message": "Failed to read audit data"},
        )


# ─── Job Clips ──────────────────────────────────────────────────────

@app.get("/api/jobs/{job_id}/clips")
def list_clips(job_id: str, request: Request):
    """List all generated clips for a job with download URLs and ownership check."""
    user = _get_session_user(request)
    job = _get_job_cache(job_id)
    
    if job_id != DEMO_JOB_ALIAS:
        owner_id = job_store.get_job_user_id(job_id)
        if user is None or (owner_id and owner_id != user["user_id"]):
             raise HTTPException(status_code=403, detail="Forbidden")

    return {"clips": _build_job_clips(job_id, job), "job_id": job_id}



@app.get("/api/jobs/{job_id}/long-form")
def get_long_form_assets(job_id: str, request: Request):
    """Return long-form highlight outputs for a job, if present."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    assets = _find_long_form_assets(job_id, job)
    return {"job_id": job_id, "assets": assets, "available": len(assets) > 0}


@app.get("/api/jobs/{job_id}/event-context")
def get_event_context_asset(job_id: str, request: Request):
    """Return one stronger-context demo event clip for proof and review."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    asset = _find_demo_context_clip(job_id, job)
    return {"job_id": job_id, "asset": asset, "available": asset is not None}


# Simple in-memory cache for demo queries to ensure <2s responses
_DEMO_QUERY_CACHE: dict[str, dict[str, Any]] = {}

@app.post("/api/jobs/{job_id}/clip-query")
def query_clips(job_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    """Interpret a natural-language request and rank indexed clips honestly."""
    user = _get_session_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    # Ownership check
    owner_id = job_store.get_job_user_id(job_id)
    if job_id != DEMO_JOB_ALIAS and (owner_id and owner_id != user["user_id"]):
        raise HTTPException(status_code=403, detail="Forbidden: You do not own this job.")
    query = str(payload.get("query") or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query text is required")
    
    mode = str(payload.get("mode") or "short").lower()

    # Fast-path for demo queries
    if job_id == DEMO_JOB_ID or job_id == DEMO_JOB_ALIAS:
        cache_key = f"{query}_{mode}"
        if cache_key in _DEMO_QUERY_CACHE:
            return _DEMO_QUERY_CACHE[cache_key]

    job = _get_job_cache(job_id)
    clips = _build_job_clips(job_id, job)
    if job_id == DEMO_JOB_ID or job_id == DEMO_JOB_ALIAS:
        result = _build_demo_query_response(query, clips, mode)
    else:
        event_data, review_data = _load_review_artifacts(job)
        result = run_clip_query(query, clips, event_summary=event_data, review_summary=review_data, mode=mode)
        # Claude is the primary query receptor; overlay its selections when available
        if getattr(orchestrator.cfg, "claude_query_engine_enabled", True):
            try:
                from football_pipeline.claude_intelligence import interpret_query
                claude_result = interpret_query(query, clips, orchestrator.cfg)
                if claude_result and not claude_result.get("skipped"):
                    selected = claude_result.get("selected_events")
                    if selected is not None:
                        result["results"] = selected
                    result.setdefault("intent", {}).update({
                        "claude_primary": True,
                        "wants_render": claude_result.get("wants_render", False),
                        "render_suggestions": claude_result.get("render_suggestions", []),
                    })
            except Exception:
                pass
    
    if getattr(orchestrator.cfg, "demo_mode_enabled", False) and getattr(orchestrator.cfg, "demo_query_boost_enabled", False):
        from football_pipeline.demo_candidate_builder import apply_query_intent_boost
        req_types = result.get("intent", {}).get("requested_event_types", [])
        primary_req = req_types[0] if req_types else ""
        expanded = result.get("intent", {}).get("expanded_terms", [])
        q_dict = {"event_type": primary_req, "expanded_terms": expanded}
        
        for item in result["results"]:
            virtual_item = dict(item)
            virtual_item["event_type_label"] = item.get("event_label", "")
            item["score"] = apply_query_intent_boost(virtual_item, q_dict)
            
        result["results"].sort(key=lambda x: x["score"], reverse=True)    

    # RG-Q4 Upgrade Prompt Logic
    user_id = _resolve_request_user_id(request, fallback_user_id="default_user")
    user_credits = job_store.get_user_credits(user_id)
    
    upgrade_reason = None
    if user_credits <= 0:
        upgrade_reason = "insufficient_credits"
    elif mode == "long" and user_credits < 5:
        upgrade_reason = "insufficient_credits_for_long_form"
    
    if upgrade_reason and orchestrator.cfg.query_upgrade_prompt_enabled:
        result["intent"]["upgrade_prompt_reason"] = upgrade_reason

    # RG-Q4 Observability
    from football_pipeline.clip_query_engine import log_query_execution
    log_query_execution(job_id, orchestrator.cfg.workspace_dir, result)

    response = {
        "job_id": job_id,
        "user_id": user_id,
        "credits": user_credits,
        **result,
    }

    # Cache demo results
    if job_id == DEMO_JOB_ID or job_id == DEMO_JOB_ALIAS:
        _DEMO_QUERY_CACHE[f"{query}_{mode}"] = response

    return response


@app.post("/api/jobs/{job_id}/generate-highlight")
def generate_highlight(job_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    """Trigger highlight generation based on query intent."""
    job = _get_job_cache(job_id)
    query = str(payload.get("query") or "").strip()
    user_id = _resolve_request_user_id(request)
    cost = 5  # long_form
    clips = _build_job_clips(job_id, job)

    result = handle_post_generate_long_form(
        request_payload=payload,
        job_artifacts={"candidate_clips": clips},
        config=orchestrator.cfg,
        orchestrator=orchestrator,
    )

    if result.get("status") in {"error", "blocked"}:
        status_code = 400 if result.get("status") == "error" else 403
        raise HTTPException(status_code=status_code, detail=result.get("message"))

    success = job_store.deduct_credits(user_id, cost)
    if not success:
        return _billing_failure_response(action="long_form", cost=cost)

    return result


# ─── Export Manifest ────────────────────────────────────────────────

@app.get("/api/jobs/{job_id}/export-manifest")
def get_export_manifest(job_id: str, request: Request):
    """Get export manifest for a job with download URLs."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    exec_data, plan_data = _load_render_artifacts(job)
    truth_summary = _load_truth_summary(job)
    resolved_files = _resolve_downloadable_files(job)
    plan_lookup = {
        str(entry.get("render_plan_id") or entry.get("candidate_key")): entry
        for entry in plan_data.get("render_plans", [])
    }
    execution_results = exec_data.get("execution_results", [])
    merged_entries = [
        _merge_clip_entry(
            job_id,
            execution_entry,
            plan_lookup.get(str(execution_entry.get("render_plan_id") or execution_entry.get("candidate_key"))),
            resolved_files,
        )
        for execution_entry in execution_results
    ]

    top_outputs = [
        entry for entry in merged_entries
        if entry.get("render_status") in {"render_succeeded", "render_succeeded_with_warnings"}
    ]
    top_outputs.sort(
        key=lambda entry: (
            float(entry.get("export_priority_score", 0.0) or 0.0),
            float(entry.get("render_qc_score_v2", entry.get("render_qc_score", 0.0)) or 0.0),
        ),
        reverse=True,
    )
    top_outputs = top_outputs[:8]

    failed_outputs = [
        entry for entry in merged_entries
        if entry.get("render_status") in {"render_failed", "render_skipped_blocked", "render_skipped_suppressed"}
    ]

    long_form_clips = _find_long_form_assets(job_id, job)

    summary = exec_data.get("summary", {})
    return annotate_payload({
        "job_id": job_id,
        "render_registry_version": exec_data.get("config_used", {}).get("render_registry_version", "v1"),
        "total_render_attempts": summary.get("total_render_attempts", len(merged_entries)),
        "render_succeeded_count": summary.get("render_succeeded_count", 0),
        "render_succeeded_with_warnings_count": summary.get("render_succeeded_with_warnings_count", 0),
        "render_failed_count": summary.get("render_failed_count", 0),
        "render_skipped_blocked_count": summary.get("render_skipped_blocked_count", 0),
        "render_skipped_suppressed_count": summary.get("render_skipped_suppressed_count", 0),
        "top_valid_outputs": top_outputs,
        "failed_outputs": failed_outputs,
        "long_form_outputs": long_form_clips,
        "summary_stats": summary,
        "bulk_download_url": f"/api/jobs/{job_id}/download-all",
        "selected_download_url": f"/api/jobs/{job_id}/download-selection",
    }, **derive_downstream_truth(
        [truth_summary.get("truth_stage_details", {}).get("render_execution")],
        local_truth_source=truth_summary.get("truth_stage_details", {}).get("render_execution", {}).get("truth_source", "unknown"),
        local_reason=truth_summary.get("product_safe_truth_state"),
    ))


@app.get("/api/jobs/{job_id}/distribution-plan")
def get_distribution_plan(job_id: str, request: Request):
    """Get RG-10 distribution planning summary for a job."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    truth_summary = _load_truth_summary(job)
    _, distribution_plan, _ = _load_distribution_artifacts(job)
    if not distribution_plan:
        return annotate_payload({
            "distribution_manifest_version": "1.0",
            "total_entries": 0,
            "top_distribution_candidates": [],
            "distribution_entries": [],
            "held_entries": [],
            "summary_stats": {},
            "blockers": [{"reason": "distribution_plan_not_generated"}],
            "honest_limits": "Distribution plan has not been generated yet.",
        }, **classify_unknown("distribution_plan_not_generated"))
    distribution_truth = truth_summary.get("truth_stage_details", {}).get("distribution") or classify_unknown(
        "distribution_stage_truth_not_recorded"
    )
    if "truth_source" in distribution_plan:
        return distribution_plan
    return annotate_payload(distribution_plan, **distribution_truth)


@app.get("/api/jobs/{job_id}/metadata-variants")
def get_metadata_variants(job_id: str, request: Request):
    """Get RG-10 metadata variants summary for a job."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    metadata_variants, _, _ = _load_distribution_artifacts(job)
    truth_summary = _load_truth_summary(job)
    if not metadata_variants:
        return annotate_payload({
            "metadata_variant_sets": [],
            "summary_stats": {},
            "blockers": [{"reason": "metadata_variants_not_generated"}],
            "honest_limits": "Metadata variants have not been generated yet.",
        }, **classify_unknown("metadata_variants_not_generated"))
    metadata_truth = (
        truth_summary.get("truth_stage_details", {}).get("distribution")
        or truth_summary.get("truth_stage_details", {}).get("publishing")
        or classify_unknown("metadata_truth_not_recorded")
    )
    if "truth_source" in metadata_variants:
        return metadata_variants
    return annotate_payload(metadata_variants, **metadata_truth)


@app.get("/api/jobs/{job_id}/distribution-history")
def get_distribution_history(job_id: str, request: Request):
    """Get RG-10 distribution history summary for a job."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)
    _, _, distribution_history = _load_distribution_artifacts(job)
    truth_summary = _load_truth_summary(job)
    if not distribution_history:
        return annotate_payload({
            "distribution_history_entries": [],
            "summary_stats": {},
            "blockers": [{"reason": "distribution_history_not_generated"}],
            "honest_limits": "Distribution history has not been generated yet.",
        }, **classify_unknown("distribution_history_not_generated"))
    history_truth = truth_summary.get("truth_stage_details", {}).get("distribution") or classify_unknown(
        "distribution_history_truth_not_recorded"
    )
    if "truth_source" in distribution_history:
        return distribution_history
    return annotate_payload(distribution_history, **history_truth)


# ─── Serve Clip Files ───────────────────────────────────────────────

import re as _re
_SAFE_FILENAME_RE = _re.compile(r'^[a-zA-Z0-9_.-]+\.mp4$')

@app.get("/api/clips/{job_id}/{filename}")
def serve_clip(job_id: str, filename: str, request: Request):
    """Serve a rendered clip video file."""
    # H-7: Path traversal protection
    if not _SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid filename")
    # H-6: Auth check — allow unauthenticated access to demo job only
    user = _get_session_user(request)
    if job_id != DEMO_JOB_ID:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        owner_id = job_store.get_job_user_id(job_id)
        if owner_id and owner_id != user["user_id"]:
            raise HTTPException(status_code=403, detail="Access denied")
    job = _get_job_cache(job_id)
    file_path = _resolve_downloadable_files(job).get(filename)

    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(str(file_path), media_type="video/mp4")


@app.get("/api/thumbs/{job_id}/{filename}")
def serve_thumbnail(job_id: str, filename: str, request: Request):
    """Serve a thumbnail frame generated on demand."""
    if not _SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid filename")
    user = _get_session_user(request)
    if job_id != DEMO_JOB_ID:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        owner_id = job_store.get_job_user_id(job_id)
        if owner_id and owner_id != user["user_id"]:
            raise HTTPException(status_code=403, detail="Access denied")
    job = _get_job_cache(job_id)
    video_path = _resolve_downloadable_files(job).get(filename)
    thumb_dir = Path(job.get("job_dir", "")) / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = thumb_dir / f".thumb_{filename}.jpg"

    if not video_path or not video_path.exists():
        raise HTTPException(status_code=404, detail="Video file not found")
        
    if not thumb_path.exists():
        # Extracted midway to capture core action, falling back to 0.5s if short.
        # -t 1 -ss 5 is a naive way for 5s, but let's do a reliable single frame trick:
        # A simple method that works for any video length without exact duration:
        # Use a safe early time like 1.5s (or fallback).
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-ss", "00:00:01.500", "-i", str(video_path), "-vframes", "1", "-q:v", "2", str(thumb_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception as e:
            # Fallback to extracting the very first frame if 1.5s fails (e.g., video is 1s long)
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(video_path), "-vframes", "1", "-q:v", "2", str(thumb_path)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception:
                raise HTTPException(status_code=500, detail="Thumbnail generation failed")

    return FileResponse(str(thumb_path), media_type="image/jpeg")

# ─── Download Single Clip ───────────────────────────────────────────


@app.get("/api/jobs/{job_id}/download/{filename}")
def download_clip(job_id: str, filename: str, request: Request):
    """Download a single clip with proper filename headers."""
    _check_job_access(job_id, request)
    user_id = _resolve_request_user_id(request)
    plan = job_store.get_user_plan(user_id)
    is_allowed, reason = billing.check_action_allowed(plan, "export")
    if not is_allowed:
        return JSONResponse(status_code=403, content={"error": "upgrade_required", "reason": reason})

    job = _get_job_cache(job_id)
    resolved = _resolve_downloadable_files(job)
    file_path = resolved.get(filename)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    billing_failure = _consume_download_credits(user_id=user_id, clip_count=1)
    if billing_failure is not None:
        return billing_failure

    return FileResponse(
        str(file_path),
        media_type="video/mp4",
        filename=filename,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# ─── Download All Clips as ZIP ────────────────────────────────────

@app.get("/api/jobs/{job_id}/download-all")
def download_all_clips(job_id: str, request: Request):
    """Download all clips as a single ZIP file."""
    _check_job_access(job_id, request)
    user_id = _resolve_request_user_id(request)
    plan = job_store.get_user_plan(user_id)
    is_allowed, reason = billing.check_action_allowed(plan, "export")
    if not is_allowed:
        return JSONResponse(status_code=403, content={"error": "upgrade_required", "reason": reason})

    job = _get_job_cache(job_id)
    mp4_files = list(_resolve_downloadable_files(job).values())
    if not mp4_files:
        raise HTTPException(status_code=404, detail="No clips found for this job")
    billing_failure = _consume_download_credits(user_id=user_id, clip_count=len(mp4_files))
    if billing_failure is not None:
        return billing_failure

    # Create ZIP in memory
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for mp4_path in mp4_files:
            zip_file.write(str(mp4_path), mp4_path.name)
    
    zip_buffer.seek(0)
    
    # Generate ZIP filename from job
    zip_name = f"{job_id}_clips.zip"
    
    return StreamingResponse(
        iter([zip_buffer.getvalue()]),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{zip_name}"',
            "Content-Length": str(zip_buffer.getbuffer().nbytes),
        }
    )


@app.post("/api/jobs/{job_id}/download-selection")
def download_selected_clips(job_id: str, request: Request, payload: dict[str, Any] = Body(...)):
    """Download one or more selected clips as a ZIP file."""
    _check_job_access(job_id, request)
    job = _get_job_cache(job_id)

    filenames = payload.get("filenames", [])
    if not isinstance(filenames, list) or not filenames:
        raise HTTPException(status_code=400, detail="No filenames provided")

    resolved_files = _resolve_downloadable_files(job)
    selected_files = []
    user_id = _resolve_request_user_id(request)
    for name in filenames[:8]:
        if not isinstance(name, str):
            continue
        resolved = resolved_files.get(name)
        if resolved and resolved.exists():
            selected_files.append(resolved)

    if not selected_files:
        raise HTTPException(status_code=404, detail="Selected clips not found")
    billing_failure = _consume_download_credits(user_id=user_id, clip_count=len(selected_files))
    if billing_failure is not None:
        return billing_failure

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for mp4_path in selected_files:
            zip_file.write(str(mp4_path), mp4_path.name)

    zip_buffer.seek(0)
    zip_name = f"{job_id}_selected_clips.zip"
    return StreamingResponse(
        iter([zip_buffer.getvalue()]),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{zip_name}"',
            "Content-Length": str(zip_buffer.getbuffer().nbytes),
        },
    )


# ─── Settings ───────────────────────────────────────────────────────

@app.get("/api/settings")
def get_settings():
    """Return current configuration."""
    return {
        "preview_mode": False,
        "download_enabled": True,
        "api_base_url": PUBLIC_API_ORIGIN,
        "max_upload_mb": orchestrator.cfg.max_upload_size_bytes // (1024**2),
        "soft_upload_limit_bytes": orchestrator.cfg.soft_upload_limit_bytes,
        "max_upload_size_bytes": orchestrator.cfg.max_upload_size_bytes,
        "soft_upload_limit_label": format_upload_limit(orchestrator.cfg.soft_upload_limit_bytes),
        "max_upload_size_label": format_upload_limit(orchestrator.cfg.max_upload_size_bytes),
        "retention_days": RETENTION_DAYS,
        "demo_job_id": DEMO_JOB_ID,
    }


# ─── Cleanup ────────────────────────────────────────────────────────

def _cleanup_old_jobs():
    """Remove jobs and files older than RETENTION_DAYS."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    workspace = orchestrator.cfg.workspace_dir
    uploads_dir = workspace / "uploads"
    protected_job_ids = _protected_job_ids()
    protected_media_paths = _protected_media_paths()
    
    cleaned = 0
    for job in job_store.list_jobs():
        if job.job_id in protected_job_ids:
            continue
        created_at = datetime.fromisoformat(job.created_at.replace("Z", "+00:00"))
        if created_at < cutoff:
            job_store.delete_job(job.job_id)
            cleaned += 1
    _sync_jobs_cache_from_store()

    # Clean up physical files in uploads/exports
    if uploads_dir.exists():
        for f in uploads_dir.glob("*"):
            try:
                resolved_file = f.resolve()
            except Exception:
                resolved_file = f
            if resolved_file in protected_media_paths:
                continue
            if f.is_file() and f.stat().st_mtime < cutoff.timestamp():
                try:
                    f.unlink()
                    cleaned += 1
                except Exception:
                    pass
    
    job_store.cleanup_expired_sessions()
    return cleaned

@app.post("/api/cleanup")
def trigger_cleanup(request: Request):
    """Manually trigger cleanup of old jobs and files. Requires authentication."""
    user = _get_session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    # Only admin users can trigger cleanup
    user_plan = job_store.get_user_plan(user["user_id"])
    if user_plan != "ADMIN":
        raise HTTPException(status_code=403, detail="Admin access required")
    cleaned = _cleanup_old_jobs()
    return {"message": f"Cleanup complete. Removed {cleaned} items older than {RETENTION_DAYS} days."}


# ─── Billing & Stripe ───────────────────────────────────────────────

@app.get("/api/billing/plans")
def list_plans():
    return {"plans": billing.TIERS}


@app.post("/api/billing/checkout")
def create_checkout_session(request: Request, payload: dict[str, Any] = Body(...)):
    """Create a real Stripe checkout session."""
    tier_name = payload.get("tier", "CREATOR").upper()
    user_id = _resolve_request_user_id(request)
    
    try:
        tier_data = billing.TIERS.get(billing.Tier(tier_name))
        if not tier_data:
            raise HTTPException(status_code=400, detail="Invalid tier")
            
        credits_to_add = int(tier_data.get("included_credits", 100) or 100)
        price_euro = tier_data.get("price_euro", 39)

        # In a real app, you'd map these to Stripe Price IDs
        # For now, we'll create a simple ad-hoc price or use a placeholder
        session = stripe.checkout.Session.create(
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'eur',
                    'product_data': {
                        'name': f"OmegaClips {tier_name} Plan",
                        'description': f"Access to {tier_name} features and limits.",
                    },
                    'unit_amount': price_euro * 100,
                },
                'quantity': 1,
            }],
            mode='payment',
            success_url=f"{FRONTEND_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}&tier={tier_name}",
            cancel_url=f"{FRONTEND_URL}/pricing",
            metadata={
                "user_id": user_id,
                "tier": tier_name
            }
        )
        return {
            "ok": True,
            "session_id": session.id,
            "url": session.url,
        }
    except Exception as e:
        logger.error("Stripe Checkout Error: %s", str(e))
        # Fallback for dev if no real key is set
        if "sk_test_mock" in stripe.api_key:
             return {
                "ok": True,
                "session_id": f"mock_session_{int(time.time())}",
                "url": f"{FRONTEND_URL}/billing/success?mock=true&tier={tier_name}",
                "message": "Checkout session created (Mock Fallback)"
            }
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/billing/webhook")
async def stripe_webhook(request: Request):
    """Handle Stripe webhooks for payment confirmation."""
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, STRIPE_WEBHOOK_SECRET
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid payload")
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")

    # Handle the checkout.session.completed event
    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        metadata = session.get("metadata", {})
        user_id = metadata.get("user_id")
        tier = metadata.get("tier")
        tier_data = billing.TIERS.get(billing.Tier(str(tier).upper())) if tier else None
        credits_to_add = int((tier_data or {}).get("included_credits", 100) or 100)
        
        if user_id and tier:
            job_store.update_user_plan(user_id, tier)
            logger.info("Plan upgraded for user %s to %s", user_id, tier)

        if user_id and credits_to_add > 0:
            new_balance = job_store.add_credits(user_id, credits_to_add)
            logger.info("Successfully added %d credits to user %s. New balance: %d", credits_to_add, user_id, new_balance)

    return {"status": "success"}


@app.get("/api/billing/status")
def get_billing_status(request: Request):
    """Returns current user tier and usage."""
    user_id = _resolve_request_user_id(request)
    plan = job_store.get_user_plan(user_id)
    balance = job_store.get_user_credits(user_id)
    return {
        "tier": plan,
        "credits_remaining": balance,
        "user_id": user_id,
        "usage": {
            "videos_this_month": job_store.count_user_jobs(user_id),
            "long_form_this_month": sum(
                1 for j in _jobs.values()
                if j.get("pipeline_stage") == "long_form_render" and
                   j.get("user_id") == user_id
            )
        },
        "limits": billing.get_tier_limits(plan)
    }



@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str, request: Request):
    """Retry a failed or recoverable interrupted job using the durable runner."""
    user = _get_session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    # Verify ownership
    owner_id = job_store.get_job_user_id(job_id)
    if owner_id and owner_id != user["user_id"]:
        raise HTTPException(status_code=403, detail="Not authorized to retry this job")
    try:
        result = job_runner.retry_job(job_id, reason="manual_retry")
        _sync_jobs_cache_from_store()
        return {"ok": True, "response_type": "job_retry_queued", **result}
    except KeyError:
        raise HTTPException(status_code=404, detail="Job not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/billing/success")
def billing_success(request: Request, tier: str, mock: bool = False):
    """Handle the success landing for both mock and real checkouts.
    Mock mode ONLY works when DEBUG=1 — never in production.
    """
    resolved_user_id = _resolve_request_user_id(request)
    if (mock or "sk_test_mock" in stripe.api_key) and _DEBUG:
        current_plan = job_store.get_user_plan(resolved_user_id)
        if current_plan == tier.upper():
            return {"ok": True, "message": f"Already on {tier} plan", "already_applied": True}
        job_store.update_user_plan(resolved_user_id, tier)
        tier_data = billing.TIERS.get(billing.Tier(str(tier).upper()))
        credits_to_add = int((tier_data or {}).get("included_credits", 0) or 0)
        if credits_to_add > 0:
            job_store.add_credits(resolved_user_id, credits_to_add)
        return {"ok": True, "message": f"Dev Mode: Plan upgraded to {tier} for {resolved_user_id}"}
    if mock and not _DEBUG:
        raise HTTPException(status_code=403, detail="Mock billing is disabled in production")
    return {"ok": True, "message": "Success recorded. Redirecting..."}
    

# ─── Startup ────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    print(f"  OmegaClips API -> {PUBLIC_API_ORIGIN}")
    print(f"  Frontend     -> {FRONTEND_URL}")
    print(f"  Max Upload   -> {orchestrator.cfg.max_upload_size_bytes // (1024**2)}MB")
    print(f"  Retention    -> {RETENTION_DAYS} days")
    
    # Run cleanup on startup
    cleaned = _cleanup_old_jobs()
    if cleaned > 0:
        print(f"  Cleanup      -> Removed {cleaned} old items")
    
    print(f"  JobStore DB Path: {job_store.db_path.absolute()}")
    _sync_jobs_cache_from_store()
    print(f"  Jobs Cache Size: {len(_jobs)}")
    
    uvicorn.run("server:app", host=API_HOST, port=API_PORT, reload=True)
