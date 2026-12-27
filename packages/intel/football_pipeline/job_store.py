from __future__ import annotations

import json
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db_adapter import db_connect, is_postgres
from .job_state_machine import JobRecord, StageCheckpoint, assert_valid_job_transition, validate_job_status, validate_stage_status

_UNSET = object()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class JobStore:
    def __init__(self, db_path: str | Path) -> None:
        self._is_pg = is_postgres()
        if self._is_pg:
            # PostgreSQL — db_path is ignored; connection comes from DATABASE_URL
            self.db_path = Path(db_path)
        else:
            self.db_path = Path(db_path)
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # _lock guards claim_next_queued_job and credit mutations within a single process.
        # For multi-process deployments on PostgreSQL use SELECT FOR UPDATE SKIP LOCKED.
        self._lock = threading.Lock()
        self._init_db()

    @contextmanager
    def _connect(self):
        with db_connect(self.db_path) as conn:
            yield conn

    def _add_column_if_missing(self, conn: Any, table: str, column: str, col_def: str) -> None:
        """Add a column to a table only if it doesn't already exist (SQLite and PostgreSQL)."""
        if self._is_pg:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {col_def}")
        else:
            try:
                conn.execute(f"SELECT {column} FROM {table} LIMIT 0")
            except sqlite3.OperationalError:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    source_file_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    current_stage TEXT NOT NULL,
                    progress_percent INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    last_error_code TEXT,
                    last_error_message TEXT,
                    truth_state TEXT NOT NULL,
                    execution_mode TEXT NOT NULL,
                    artifact_index TEXT NOT NULL,
                    retry_count INTEGER NOT NULL,
                    title TEXT,
                    job_dir TEXT,
                    output_files TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS stage_checkpoints (
                    job_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    stage_name TEXT NOT NULL,
                    stage_status TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    summary_path TEXT,
                    truth_source TEXT NOT NULL,
                    warnings TEXT NOT NULL,
                    blockers TEXT NOT NULL,
                    PRIMARY KEY (job_id, attempt_number, stage_name)
                );

                CREATE TABLE IF NOT EXISTS retry_history (
                    job_id TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    queued_at TEXT NOT NULL,
                    reason TEXT
                );

                CREATE TABLE IF NOT EXISTS user_job_links (
                    user_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, job_id)
                );

                CREATE TABLE IF NOT EXISTS user_credits (
                    user_id TEXT PRIMARY KEY,
                    balance INTEGER NOT NULL DEFAULT 0,
                    plan TEXT NOT NULL DEFAULT 'FREE'
                );

                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    display_name TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_sessions (
                    session_token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                );

                INSERT OR IGNORE INTO user_credits (user_id, balance, plan) VALUES ('mock_user', 20, 'FREE');
                """
            )

            # Robust Migration Logic — safe for both SQLite and PostgreSQL

            # 1. user_credits: Ensure 'plan' column exists
            self._add_column_if_missing(conn, "user_credits", "plan", "TEXT NOT NULL DEFAULT 'FREE'")

            # 2. users: Ensure 'display_name' column exists
            self._add_column_if_missing(conn, "users", "display_name", "TEXT")

            # 3. jobs: Ensure all modern columns exist
            job_columns = {
                "source_file_path": "TEXT NOT NULL DEFAULT ''",
                "status": "TEXT NOT NULL DEFAULT 'queued'",
                "current_stage": "TEXT NOT NULL DEFAULT 'not_started'",
                "progress_percent": "INTEGER NOT NULL DEFAULT 0",
                "created_at": "TEXT NOT NULL DEFAULT '2026-04-15T00:00:00Z'",
                "updated_at": "TEXT NOT NULL DEFAULT '2026-04-15T00:00:00Z'",
                "started_at": "TEXT",
                "finished_at": "TEXT",
                "last_error_code": "TEXT",
                "last_error_message": "TEXT",
                "truth_state": "TEXT NOT NULL DEFAULT 'not_safe_for_claims'",
                "execution_mode": "TEXT NOT NULL DEFAULT 'allow_fallback'",
                "artifact_index": "TEXT NOT NULL DEFAULT '{}'",
                "retry_count": "INTEGER NOT NULL DEFAULT 0",
                "title": "TEXT",
                "job_dir": "TEXT",
                "output_files": "TEXT NOT NULL DEFAULT '[]'",
            }

            for col_name, col_def in job_columns.items():
                self._add_column_if_missing(conn, "jobs", col_name, col_def)

            # 4. user_sessions: Ensure 'expires_at' column exists (C-5 fix)
            self._add_column_if_missing(conn, "user_sessions", "expires_at", "TEXT")

        # 5. Env-var-driven admin bootstrap (replaces hardcoded credentials)
        self._bootstrap_admin_user()

    def _bootstrap_admin_user(self) -> None:
        """Create an admin user from env vars on first startup only.

        Set OMEGACLIPS_ADMIN_EMAIL and OMEGACLIPS_ADMIN_PASSWORD to bootstrap.
        The admin is only created if the user doesn't already exist.
        """
        admin_email = os.getenv("OMEGACLIPS_ADMIN_EMAIL", "").strip()
        admin_password = os.getenv("OMEGACLIPS_ADMIN_PASSWORD", "").strip()
        if not admin_email or not admin_password:
            return
        if len(admin_password) < 8:
            import logging
            logging.getLogger("omegaclips.job_store").warning(
                "OMEGACLIPS_ADMIN_PASSWORD is too short (min 8 chars). Admin bootstrap skipped."
            )
            return
        existing = self.get_user(admin_email)
        if existing is not None:
            # Ensure admin plan is set even if user already exists
            self.update_user_plan(admin_email, "ADMIN")
            return
        try:
            self.create_user(email=admin_email, password=admin_password, display_name="Admin")
            self.update_user_plan(admin_email, "ADMIN")
            self.update_user_credits(admin_email, 1_000_000)
            import logging
            logging.getLogger("omegaclips.job_store").info(
                "Admin user bootstrapped from env vars: %s", admin_email
            )
        except Exception as exc:
            import logging
            logging.getLogger("omegaclips.job_store").warning(
                "Admin bootstrap failed: %s", exc
            )


    def create_job(
        self,
        *,
        job_id: str,
        source_file_path: str,
        title: str | None = None,
        execution_mode: str = "allow_fallback",
        truth_state: str = "not_safe_for_claims",
        status: str = "queued",
        job_dir: str | None = None,
        user_id: str | None = None,  # noqa: ARG002 — passed by callers; association done via record_user_job
    ) -> JobRecord:
        validate_job_status(status)
        now = utc_now_iso()
        record = JobRecord(
            job_id=job_id,
            source_file_path=source_file_path,
            status=status,
            current_stage="not_started",
            progress_percent=0,
            created_at=now,
            updated_at=now,
            execution_mode=execution_mode,
            truth_state=truth_state,
            artifact_index={},
            retry_count=0,
            title=title,
            output_files=[],
            job_dir=job_dir,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, source_file_path, status, current_stage, progress_percent,
                    created_at, updated_at, started_at, finished_at, last_error_code,
                    last_error_message, truth_state, execution_mode, artifact_index,
                    retry_count, title, job_dir, output_files
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.job_id,
                    record.source_file_path,
                    record.status,
                    record.current_stage,
                    record.progress_percent,
                    record.created_at,
                    record.updated_at,
                    record.started_at,
                    record.finished_at,
                    record.last_error_code,
                    record.last_error_message,
                    record.truth_state,
                    record.execution_mode,
                    json.dumps(record.artifact_index),
                    record.retry_count,
                    record.title,
                    record.job_dir,
                    json.dumps(record.output_files),
                ),
            )
        return record

    def _row_to_job(self, row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            job_id=row["job_id"],
            source_file_path=row["source_file_path"],
            status=row["status"],
            current_stage=row["current_stage"],
            progress_percent=row["progress_percent"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            last_error_code=row["last_error_code"],
            last_error_message=row["last_error_message"],
            truth_state=row["truth_state"],
            execution_mode=row["execution_mode"],
            artifact_index=json.loads(row["artifact_index"] or "{}"),
            retry_count=row["retry_count"],
            title=row["title"],
            job_dir=row["job_dir"],
            output_files=json.loads(row["output_files"] or "[]"),
        )

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self) -> list[JobRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
        return [self._row_to_job(row) for row in rows]

    def list_user_job_ids(self, user_id: str) -> list[str]:
        normalized = self._normalize_user_id(user_id)
        with self._connect() as conn:
            rows = conn.execute("SELECT job_id FROM user_job_links WHERE user_id = ?", (normalized,)).fetchall()
        return [row["job_id"] for row in rows]

    def get_job_user_id(self, job_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT user_id FROM user_job_links WHERE job_id = ?", (job_id,)).fetchone()
        return row["user_id"] if row else None

    # NOTE: append_artifact_index is defined after update_job (single canonical version)

    def update_job(

        self,
        job_id: str,
        *,
        status: str | None = None,
        current_stage: str | object = _UNSET,
        progress_percent: int | object = _UNSET,
        started_at: str | None | object = _UNSET,
        finished_at: str | None | object = _UNSET,
        last_error_code: str | None | object = _UNSET,
        last_error_message: str | None | object = _UNSET,
        truth_state: str | object = _UNSET,
        artifact_index: dict[str, Any] | object = _UNSET,
        retry_count: int | object = _UNSET,
        job_dir: str | None | object = _UNSET,
        output_files: list[str] | object = _UNSET,
        title: str | None | object = _UNSET,
    ) -> JobRecord:
        current = self.get_job(job_id)
        if current is None:
            raise KeyError(f"Unknown job: {job_id}")
        if status is not None:
            assert_valid_job_transition(current.status, status)
        updates: dict[str, Any] = {"updated_at": utc_now_iso()}
        if status is not None:
            updates["status"] = status
        if current_stage is not _UNSET:
            updates["current_stage"] = current_stage
        if progress_percent is not _UNSET:
            updates["progress_percent"] = progress_percent
        if started_at is not _UNSET:
            updates["started_at"] = started_at
        if finished_at is not _UNSET:
            updates["finished_at"] = finished_at
        if last_error_code is not _UNSET:
            updates["last_error_code"] = last_error_code
        if last_error_message is not _UNSET:
            updates["last_error_message"] = last_error_message
        if truth_state is not _UNSET:
            updates["truth_state"] = truth_state
        if artifact_index is not _UNSET:
            updates["artifact_index"] = json.dumps(artifact_index)
        if retry_count is not _UNSET:
            updates["retry_count"] = retry_count
        if job_dir is not _UNSET:
            updates["job_dir"] = job_dir
        if output_files is not _UNSET:
            updates["output_files"] = json.dumps(output_files)
        if title is not _UNSET:
            updates["title"] = title
        _SAFE_JOB_COLS = {
            "updated_at", "status", "current_stage", "progress_percent",
            "started_at", "finished_at", "last_error_code", "last_error_message",
            "truth_state", "artifact_index", "retry_count", "job_dir",
            "output_files", "title",
        }
        assert set(updates.keys()) <= _SAFE_JOB_COLS, f"Unexpected job columns: {set(updates.keys()) - _SAFE_JOB_COLS}"
        assignments = ", ".join(f"{key} = ?" for key in updates)
        values = list(updates.values()) + [job_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {assignments} WHERE job_id = ?", values)
        return self.get_job(job_id)  # type: ignore[return-value]

    def append_artifact_index(self, job_id: str, **entries: Any) -> JobRecord:
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(f"Unknown job: {job_id}")
        artifact_index = dict(job.artifact_index)
        artifact_index.update(entries)
        return self.update_job(job_id, artifact_index=artifact_index)

    def claim_next_queued_job(self) -> JobRecord | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
                if row is None:
                    return None
                current = self._row_to_job(row)
                assert_valid_job_transition(current.status, "running")
                now = utc_now_iso()
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, updated_at = ?, started_at = COALESCE(started_at, ?), current_stage = ?
                    WHERE job_id = ?
                    """,
                    ("running", now, now, "runner_dispatch", current.job_id),
                )
            return self.get_job(current.job_id)

    def increment_retry_count(self, job_id: str, reason: str | None = None) -> JobRecord:
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(f"Unknown job: {job_id}")
        next_retry_count = job.retry_count + 1
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO retry_history (job_id, attempt_number, queued_at, reason) VALUES (?, ?, ?, ?)",
                (job_id, next_retry_count + 1, utc_now_iso(), reason),
            )
        return self.update_job(job_id, retry_count=next_retry_count)

    def retry_job(self, job_id: str, *, reason: str | None = None) -> JobRecord:
        job = self.increment_retry_count(job_id, reason=reason)
        return self.update_job(
            job_id,
            status="queued",
            current_stage="not_started",
            progress_percent=0,
            finished_at=None,
            last_error_code=None,
            last_error_message=None,
        )

    def upsert_stage_checkpoint(self, job_id: str, checkpoint: StageCheckpoint) -> None:
        validate_stage_status(checkpoint.stage_status)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO stage_checkpoints (
                    job_id, attempt_number, stage_name, stage_status, started_at,
                    finished_at, summary_path, truth_source, warnings, blockers
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, attempt_number, stage_name) DO UPDATE SET
                    stage_status = excluded.stage_status,
                    started_at = COALESCE(excluded.started_at, stage_checkpoints.started_at),
                    finished_at = excluded.finished_at,
                    summary_path = excluded.summary_path,
                    truth_source = excluded.truth_source,
                    warnings = excluded.warnings,
                    blockers = excluded.blockers
                """,
                (
                    job_id,
                    checkpoint.attempt_number,
                    checkpoint.stage_name,
                    checkpoint.stage_status,
                    checkpoint.started_at,
                    checkpoint.finished_at,
                    checkpoint.summary_path,
                    checkpoint.truth_source,
                    json.dumps(checkpoint.warnings),
                    json.dumps(checkpoint.blockers),
                ),
            )

    def list_stage_checkpoints(self, job_id: str, attempt_number: int | None = None) -> list[StageCheckpoint]:
        query = "SELECT * FROM stage_checkpoints WHERE job_id = ?"
        params: list[Any] = [job_id]
        if attempt_number is not None:
            query += " AND attempt_number = ?"
            params.append(attempt_number)
        query += " ORDER BY attempt_number ASC, rowid ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            StageCheckpoint(
                stage_name=row["stage_name"],
                stage_status=row["stage_status"],
                started_at=row["started_at"],
                finished_at=row["finished_at"],
                summary_path=row["summary_path"],
                truth_source=row["truth_source"],
                warnings=json.loads(row["warnings"] or "[]"),
                blockers=json.loads(row["blockers"] or "[]"),
                attempt_number=row["attempt_number"],
            )
            for row in rows
        ]

    def mark_running_jobs_interrupted(self) -> list[str]:
        affected: list[str] = []
        with self._connect() as conn:
            rows = conn.execute("SELECT job_id FROM jobs WHERE status = 'running'").fetchall()
            for row in rows:
                job_id = row["job_id"]
                affected.append(job_id)
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?, updated_at = ?, last_error_code = ?, last_error_message = ?
                    WHERE job_id = ?
                    """,
                    (
                        "recoverable_interrupted",
                        utc_now_iso(),
                        "job_interrupted_on_restart",
                        "The backend restarted while this job was running.",
                        job_id,
                    ),
                )
        return affected

    def snapshot(self) -> dict[str, Any]:
        jobs = [asdict(job) for job in self.list_jobs()]
        return {"jobs": jobs}

    def delete_job(self, job_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM stage_checkpoints WHERE job_id = ?", (job_id,))
            conn.execute("DELETE FROM retry_history WHERE job_id = ?", (job_id,))
            conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))

    # ─── Credit Management ───────────────────────────────────────────

    def get_user_credits(self, user_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT balance FROM user_credits WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                # auto-create for mock usage
                conn.execute("INSERT INTO user_credits (user_id, balance) VALUES (?, ?)", (user_id, 20))
                return 20
            return row["balance"]

    def update_user_credits(self, user_id: str, new_balance: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_credits (user_id, balance) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET balance = excluded.balance
                """,
                (user_id, new_balance),
            )

    def deduct_credits(self, user_id: str, amount: int) -> bool:
        """Deduct credits if balance is sufficient. Returns True on success."""
        with self._lock:
            current = self.get_user_credits(user_id)
            if current < amount:
                return False
            self.update_user_credits(user_id, current - amount)
            return True

    def add_credits(self, user_id: str, amount: int) -> int:
        """Add credits to user balance. Returns new balance."""
        with self._lock:
            current = self.get_user_credits(user_id)
            new_balance = current + amount
            self.update_user_credits(user_id, new_balance)
            return new_balance

    def get_user_plan(self, user_id: str) -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT plan FROM user_credits WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO user_credits (user_id, balance, plan) VALUES (?, ?, ?)", (user_id, 0, 'FREE'))
                return 'FREE'
            return row["plan"]

    def update_user_plan(self, user_id: str, plan_name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_credits (user_id, balance, plan)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET plan = excluded.plan
                """,
                (user_id, 0, plan_name.upper()),
            )

    # --- Auth & Session Management ---

    def _normalize_user_id(self, user_id: str) -> str:
        return str(user_id or "").strip().lower()

    def _hash_password(self, password: str, salt: str) -> str:
        return hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            120_000,
        ).hex()

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        normalized = self._normalize_user_id(user_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, email, display_name, created_at FROM users WHERE user_id = ?",
                (normalized,),
            ).fetchone()
        if row is None:
            return None
        return {
            "user_id": row["user_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "created_at": row["created_at"],
        }

    def create_user(self, *, email: str, password: str, display_name: str | None = None) -> dict[str, Any]:
        normalized = self._normalize_user_id(email)
        if not normalized:
            raise ValueError("Email is required")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters")
        existing = self.get_user(normalized)
        if existing is not None:
            raise ValueError("An account with this email already exists")

        salt = secrets.token_hex(16)
        password_hash = self._hash_password(password, salt)
        created_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, email, password_hash, password_salt, display_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (normalized, normalized, password_hash, salt, (display_name or "").strip() or None, created_at),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO user_credits (user_id, balance, plan)
                VALUES (?, ?, ?)
                """,
                (normalized, 20, "FREE"),
            )
        user = self.get_user(normalized)
        if user is None:
            raise ValueError("Failed to create user")
        return user

    def authenticate_user(self, *, email: str, password: str) -> dict[str, Any] | None:
        normalized = self._normalize_user_id(email)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT user_id, email, display_name, created_at, password_hash, password_salt
                FROM users
                WHERE user_id = ?
                """,
                (normalized,),
            ).fetchone()
        if row is None:
            return None
        computed = self._hash_password(password, row["password_salt"])
        if not hmac.compare_digest(computed, row["password_hash"]):
            return None
        return {
            "user_id": row["user_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "created_at": row["created_at"],
        }

    # Session lifetime — matches cookie max_age in server.py
    SESSION_LIFETIME_SECONDS = 60 * 60 * 24  # 24 hours

    def create_session(self, user_id: str) -> str:
        normalized = self._normalize_user_id(user_id)
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = (now + __import__('datetime').timedelta(seconds=self.SESSION_LIFETIME_SECONDS)).isoformat().replace("+00:00", "Z")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO user_sessions (session_token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token, normalized, utc_now_iso(), expires_at),
            )
        return token

    def update_user_password(self, user_id: str, new_password: str) -> None:
        normalized = self._normalize_user_id(user_id)
        salt = secrets.token_hex(16)
        password_hash = self._hash_password(new_password, salt)
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ?, password_salt = ? WHERE user_id = ?",
                (password_hash, salt, normalized),
            )

    def get_user_by_session(self, session_token: str | None) -> dict[str, Any] | None:
        token = str(session_token or "").strip()
        if not token:
            return None
        now_iso = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.user_id, u.email, u.display_name, u.created_at, s.expires_at
                FROM user_sessions s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.session_token = ?
                """,
                (token,),
            ).fetchone()
        if row is None:
            return None
        # Check server-side session expiry
        expires_at = row["expires_at"] if "expires_at" in row.keys() else None
        if expires_at and expires_at < now_iso:
            # Session expired — clean it up
            self.delete_session(token)
            return None
        return {
            "user_id": row["user_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "created_at": row["created_at"],
        }

    def cleanup_expired_sessions(self) -> int:
        """Delete all expired sessions. Returns count of cleaned sessions."""
        now_iso = utc_now_iso()
        with self._connect() as conn:
            result = conn.execute(
                "DELETE FROM user_sessions WHERE expires_at IS NOT NULL AND expires_at < ?",
                (now_iso,),
            )
            return result.rowcount if result.rowcount >= 0 else 0

    def delete_session(self, session_token: str | None) -> None:
        token = str(session_token or "").strip()
        if not token:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM user_sessions WHERE session_token = ?", (token,))

    def record_user_job(self, *, user_id: str, job_id: str) -> None:
        normalized = self._normalize_user_id(user_id)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO user_job_links (user_id, job_id, created_at)
                VALUES (?, ?, ?)
                """,
                (normalized, job_id, utc_now_iso()),
            )

    def count_user_jobs(self, user_id: str) -> int:
        normalized = self._normalize_user_id(user_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS job_count FROM user_job_links WHERE user_id = ?",
                (normalized,),
            ).fetchone()
        return int(row["job_count"] if row is not None else 0)

    def get_job_user_id(self, job_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT user_id FROM user_job_links WHERE job_id = ?", (job_id,)).fetchone()
        return row["user_id"] if row else None

