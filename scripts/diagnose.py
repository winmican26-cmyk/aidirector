#!/usr/bin/env python
"""Operator diagnostic script - one-shot health summary of every external
dependency AI Director relies on: Postgres, Redis (+ queue depths), R2,
Modal, Stripe, Anthropic, Firebase, and FFmpeg.

This does NOT proxy through the running API (the API itself may be the
thing that's down) - it connects to each dependency directly, the same
way `apps/api/src/api/db.py`, `apps/api/src/api/services/queue.py`, and
`apps/api/src/api/services/r2.py` do, reusing that code where practical.

Usage (either works - path handling is robust to cwd):
    cd apps/api && uv run python ../../scripts/diagnose.py
    # or, from repo root, with the project venv:
    .venv/Scripts/python.exe scripts/diagnose.py     (Windows)
    .venv/bin/python scripts/diagnose.py              (macOS/Linux)

Exit code:
    0  - all CRITICAL checks (Postgres, Redis, FFmpeg) passed
    1  - at least one CRITICAL check failed

Everything else (R2, Modal, Stripe, Anthropic, Firebase, queue depths) is
informational: PASS/FAIL/SKIP is printed but does not affect the exit code,
since a solo deployment may legitimately run without all of them configured
(e.g. local dev with no R2 creds, or with Anthropic enrichment disabled).

Known limitations (by design, see task spec):
  - Modal is a presence-check only (MODAL_TOKEN_ID / MODAL_TOKEN_SECRET set)
    - no live call to the Modal API. A real check would require standing up
    a Modal client session, which is heavier than this script should do.
  - Anthropic and Firebase are presence-checks only (no network call), to
    avoid burning API quota / hitting rate limits on every diagnostic run.
  - Stripe *does* make one cheap live call (Customer.list(limit=1)),
    mirroring apps/api/src/api/routers/health.py's `_check_stripe()`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# ── Path setup - robust to being run from repo root or apps/api ────────────
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
_API_SRC = _REPO_ROOT / "apps" / "api" / "src"
if str(_API_SRC) not in sys.path:
    sys.path.insert(0, str(_API_SRC))


def _load_env_local() -> None:
    """Populate os.environ from .env.local for vars not already set.

    pydantic-settings (api.config.Settings) loads .env.local into the
    Settings object, but MODAL_TOKEN_ID / MODAL_TOKEN_SECRET are not
    Settings fields (the Modal SDK reads them straight from the process
    environment), so this script needs its own light-touch loader - same
    parsing approach as scripts/sync_modal_secrets.py.
    """
    env_file = _REPO_ROOT / ".env.local"
    if not env_file.exists():
        return
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)
    except Exception:
        pass  # best-effort only - direct env vars still work without this


_load_env_local()


# ── Check result plumbing ───────────────────────────────────────────────────


@dataclass
class Check:
    name: str
    status: str  # "PASS" | "FAIL" | "SKIP"
    detail: str
    critical: bool = False


def _run(name: str, critical: bool, fn) -> Check:
    """Execute a check, converting ANY exception into a FAIL Check.

    Nothing this script does should ever stack-trace to the console - a
    broken dependency (or, since another change may be landing in
    apps/api/src/api/* concurrently, a transient import error) must show up
    as a FAIL row, not a crash.
    """
    try:
        status, detail = fn()
        return Check(name, status, detail, critical)
    except Exception as exc:  # noqa: BLE001 - intentionally broad
        return Check(name, "FAIL", f"{type(exc).__name__}: {exc}", critical)


def _get_settings():
    """Best-effort import of api.config.get_settings(). Returns None (not
    an exception) if the api package can't be imported, so callers fall
    back to raw os.environ lookups."""
    try:
        from api.config import get_settings

        return get_settings()
    except Exception as exc:
        print(f"  (note: could not import api.config - using raw env vars: {exc})", file=sys.stderr)
        return None


def _cfg(settings, attr: str, env_name: str) -> str:
    if settings is not None:
        value = getattr(settings, attr, "") or ""
        if value:
            return value
    return os.environ.get(env_name, "") or ""


def _redact_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        netloc = parts.netloc
        if parts.password:
            netloc = netloc.replace(parts.password, "***")
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except Exception:
        return "<unparsable>"


# ── Individual checks ────────────────────────────────────────────────────────


def check_postgres(settings) -> tuple[str, str]:
    url = _cfg(settings, "database_url", "DATABASE_URL")
    if not url:
        return "FAIL", "DATABASE_URL not set"

    from sqlalchemy import create_engine, text

    # apps/api/src/api/db.py and docker-compose.yml both pin the psycopg
    # (v3) driver explicitly. A bare "postgresql://" scheme resolves to
    # psycopg2 by default, which isn't a project dependency (only
    # `psycopg[binary]` is, per apps/api/pyproject.toml).
    engine_url = url
    if engine_url.startswith("postgresql://") and "+psycopg" not in engine_url:
        engine_url = "postgresql+psycopg://" + engine_url[len("postgresql://") :]

    engine = create_engine(engine_url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    try:
        t0 = time.perf_counter()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    finally:
        engine.dispose()
    return "PASS", f"SELECT 1 ok ({latency_ms} ms) - {_redact_url(engine_url)}"


def check_redis_ping(settings) -> tuple[str, str]:
    url = _cfg(settings, "redis_url", "REDIS_URL")
    if not url:
        return "FAIL", "REDIS_URL not set"

    from redis import Redis

    r = Redis.from_url(url, socket_connect_timeout=5, socket_timeout=5)
    t0 = time.perf_counter()
    r.ping()
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    return "PASS", f"PING ok ({latency_ms} ms) - {_redact_url(url)}"


def check_queue_depths(settings) -> tuple[str, str]:
    url = _cfg(settings, "redis_url", "REDIS_URL")
    if not url:
        return "SKIP", "REDIS_URL not set - cannot inspect queues"

    from api.services.queue import InMemoryQueue, queue_for

    # NOTE: queue_for() takes the bare pipeline class ("cv", "render-cpu",
    # "llm", "export") and prefixes it internally to "q:<class>" - this is
    # exactly how apps/api/src/api/routers/jobs.py enqueues work
    # (queue_for("render-cpu"), queue_for("cv")) and how docker-compose.yml's
    # `worker` service is told which queues to drain. We deliberately do NOT
    # mirror apps/api/src/api/routers/health.py's `_check_queue()`, which
    # iterates already-prefixed names ("q:render-cpu") into queue_for() and
    # so ends up asking Redis about "q:q:render-cpu" - a pre-existing
    # double-prefix bug in that endpoint. Fixing it is out of scope here
    # (apps/api/src/api/* is off-limits for this change), but this script
    # reports the REAL queue depths rather than reproducing that bug.
    depths: dict[str, int] = {}
    fell_back = False
    for pipeline_class in ("cv", "render-cpu", "llm", "export"):
        q = queue_for(pipeline_class)
        if isinstance(q, InMemoryQueue):
            fell_back = True
        depths[f"q:{pipeline_class}"] = len(q)

    detail = ", ".join(f"{k}={v}" for k, v in depths.items())
    if fell_back:
        return "FAIL", f"Redis unreachable - queue_for() fell back to InMemoryQueue ({detail})"
    return "PASS", detail


def check_r2(settings) -> tuple[str, str]:
    from api.services import r2 as r2_svc

    if not r2_svc.is_r2_configured():
        mirror = r2_svc.local_mirror_path()
        mirror.mkdir(parents=True, exist_ok=True)
        return "SKIP", f"R2 not configured - local storage mirror in use at {mirror}"

    import boto3

    account_id = _cfg(settings, "r2_account_id", "R2_ACCOUNT_ID")
    bucket = _cfg(settings, "r2_bucket", "R2_BUCKET")
    access_key = _cfg(settings, "r2_access_key_id", "R2_ACCESS_KEY_ID")
    secret_key = _cfg(settings, "r2_secret_access_key", "R2_SECRET_ACCESS_KEY")

    client = boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )
    client.head_bucket(Bucket=bucket)
    return "PASS", f"HEAD bucket ok - bucket={bucket}"


def check_modal() -> tuple[str, str]:
    token_id = os.environ.get("MODAL_TOKEN_ID", "")
    token_secret = os.environ.get("MODAL_TOKEN_SECRET", "")
    if token_id and token_secret:
        return "PASS", "MODAL_TOKEN_ID / MODAL_TOKEN_SECRET present (presence-check only - no live Modal API call made; see script docstring)"
    missing = [n for n, v in (("MODAL_TOKEN_ID", token_id), ("MODAL_TOKEN_SECRET", token_secret)) if not v]
    return "FAIL", f"missing: {', '.join(missing)}"


def check_stripe() -> tuple[str, str]:
    # Reuse apps/api/src/api/routers/health.py's `_check_stripe()` verbatim
    # instead of reimplementing the same stripe.Customer.list(limit=1) call.
    from api.routers.health import _check_stripe

    result = _check_stripe()
    if result.get("status") == "ok":
        return "PASS", "stripe.Customer.list(limit=1) ok"
    err = result.get("error", "unknown error")
    if "not configured" in err:
        return "SKIP", err
    return "FAIL", err


def check_anthropic(settings) -> tuple[str, str]:
    key = _cfg(settings, "anthropic_api_key", "ANTHROPIC_API_KEY")
    if key:
        return "PASS", "ANTHROPIC_API_KEY present (presence-check only - no live API call made)"
    return "SKIP", "ANTHROPIC_API_KEY not set - Director Agent enrichment unavailable, deterministic fallback used"


def check_firebase(settings) -> tuple[str, str]:
    project_id = _cfg(settings, "firebase_project_id", "FIREBASE_PROJECT_ID")
    api_key = _cfg(settings, "next_public_firebase_api_key", "NEXT_PUBLIC_FIREBASE_API_KEY")
    if not project_id:
        return "FAIL", "missing: FIREBASE_PROJECT_ID - all authenticated endpoints will 401"
    if api_key:
        return "PASS", f"FIREBASE_PROJECT_ID ({project_id}) and NEXT_PUBLIC_FIREBASE_API_KEY present (presence-check only - no live API call made)"
    return "PASS", f"FIREBASE_PROJECT_ID ({project_id}) present (presence-check only - NEXT_PUBLIC_FIREBASE_API_KEY not set)"


def check_ffmpeg() -> tuple[str, str]:
    path = shutil.which("ffmpeg")
    if not path:
        return "FAIL", "ffmpeg not found on PATH - renders will fail"
    try:
        result = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10)
        text_out = (result.stdout or result.stderr or "").strip()
        first_line = text_out.splitlines()[0] if text_out else "(no version output)"
        return "PASS", f"{path} - {first_line}"
    except Exception as exc:
        return "FAIL", f"found at {path} but `ffmpeg -version` failed: {exc}"


# ── Report rendering ─────────────────────────────────────────────────────────


def _print_report(checks: list[Check]) -> None:
    width = max(len(c.name) for c in checks) + 2
    print("=" * 78)
    print(" AI Director - Dependency Diagnostics")
    print("=" * 78)
    for c in checks:
        tag = "*" if c.critical else " "
        print(f" [{c.status:<4}]{tag} {c.name:<{width}} {c.detail}")
    print("-" * 78)

    critical = [c for c in checks if c.critical]
    critical_pass = [c for c in critical if c.status == "PASS"]
    print(f" Critical checks: {len(critical_pass)}/{len(critical)} passed (marked with *)")
    non_critical_fail = [c for c in checks if not c.critical and c.status == "FAIL"]
    if non_critical_fail:
        names = ", ".join(c.name for c in non_critical_fail)
        print(f" Non-critical FAILs (do not affect exit code): {names}")
    print("=" * 78)


def main() -> int:
    settings = _get_settings()

    checks = [
        _run("Postgres", True, lambda: check_postgres(settings)),
        _run("Redis", True, lambda: check_redis_ping(settings)),
        _run("Redis queue depths", False, lambda: check_queue_depths(settings)),
        _run("R2 / object storage", False, lambda: check_r2(settings)),
        _run("Modal", False, lambda: check_modal()),
        _run("Stripe", False, lambda: check_stripe()),
        _run("Anthropic", False, lambda: check_anthropic(settings)),
        _run("Firebase", False, lambda: check_firebase(settings)),
        _run("FFmpeg", True, lambda: check_ffmpeg()),
    ]

    _print_report(checks)

    critical = [c for c in checks if c.critical]
    all_critical_ok = all(c.status == "PASS" for c in critical)
    return 0 if all_critical_ok else 1


if __name__ == "__main__":
    sys.exit(main())
