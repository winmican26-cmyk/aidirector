#!/usr/bin/env python3
"""
Production startup script for OmegaClips.

Runs uvicorn without --reload, with proper worker/logging settings.
Dev startup (run_pipeline.py or uvicorn --reload) is intentionally separate.

Key environment variables
─────────────────────────
OMEGACLIPS_API_HOST      Bind address        (default: 0.0.0.0)
OMEGACLIPS_API_PORT      Bind port           (default: 8685)
OMEGACLIPS_WORKERS       uvicorn processes   (default: 1)
DATABASE_URL             PostgreSQL URL      (default: SQLite)
STORAGE_BACKEND          "local" or "s3"     (default: local)
AWS_S3_BUCKET            Required if s3
ANTHROPIC_API_KEY        Required for AI features
OMEGACLIPS_WATCH_FOLDER  Auto-submit folder  (optional)
OMEGACLIPS_WEBHOOK_URL   Completion webhook  (optional)

Scaling guidance
────────────────
• SQLite  → keep OMEGACLIPS_WORKERS=1, raise job_worker_count in config
            (multiple processes can't safely share one SQLite writer)
• PostgreSQL → set DATABASE_URL, then scale OMEGACLIPS_WORKERS freely;
               each process runs its own job workers independently

Usage
─────
  python start_production.py
  OMEGACLIPS_WORKERS=4 DATABASE_URL=postgresql://... python start_production.py
"""
from __future__ import annotations

import os
import sys


def _warn(msg: str) -> None:
    print(f"[start_production] WARNING: {msg}", flush=True)


def _info(msg: str) -> None:
    print(f"[start_production] {msg}", flush=True)


def main() -> None:
    host = os.getenv("OMEGACLIPS_API_HOST", "0.0.0.0")
    port = os.getenv("OMEGACLIPS_API_PORT", "8685")
    db_url = os.getenv("DATABASE_URL", "")
    storage = os.getenv("STORAGE_BACKEND", "local")

    # Validate worker count: multi-process only safe with PostgreSQL
    default_workers = "4" if db_url else "1"
    workers = int(os.getenv("OMEGACLIPS_WORKERS", default_workers))
    if workers > 1 and not db_url:
        _warn(
            f"OMEGACLIPS_WORKERS={workers} with SQLite can cause write conflicts. "
            "Set DATABASE_URL=postgresql://... or reduce to OMEGACLIPS_WORKERS=1."
        )
        workers = 1
        _info("Reduced to 1 worker to keep SQLite safe.")

    # Surface config at startup
    if db_url:
        safe_url = db_url.split("@")[-1]  # hide credentials before @
        _info(f"Database backend : PostgreSQL  ({safe_url})")
    else:
        sqlite_path = os.getenv("JOB_STORE_PATH", "workspace/job_store.sqlite3")
        _info(f"Database backend : SQLite  ({sqlite_path})")

    _info(f"Storage backend  : {storage}")

    if not os.getenv("ANTHROPIC_API_KEY"):
        _warn("ANTHROPIC_API_KEY not set — AI vision features will be disabled.")

    _info(f"Starting on {host}:{port} with {workers} worker(s)  [production mode]")

    cmd = [
        sys.executable, "-m", "uvicorn",
        "server:app",
        "--host", host,
        "--port", port,
        "--workers", str(workers),
        "--log-level", "info",
        # Allow up to 10 min for large video uploads before the keep-alive timer fires
        "--timeout-keep-alive", "600",
        # No --reload in production
    ]

    import subprocess
    try:
        subprocess.run(cmd, check=True)
    except KeyboardInterrupt:
        _info("Shutting down.")


if __name__ == "__main__":
    main()
