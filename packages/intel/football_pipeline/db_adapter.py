"""
Database backend adapter — SQLite for dev, PostgreSQL for production.

Set DATABASE_URL=postgresql://user:pass@host:5432/dbname to switch to PostgreSQL.
Without DATABASE_URL the system falls back to SQLite (zero-config, current behaviour).

PostgreSQL dependency (only needed in production):
    pip install psycopg2-binary
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator, Sequence


# ─── Backend detection ───────────────────────────────────────────────────────

def pg_url() -> str | None:
    """Return the PostgreSQL connection URL if configured, else None."""
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("postgresql://") or url.startswith("postgres://"):
        return url
    return None


def is_postgres() -> bool:
    """True when DATABASE_URL points at a PostgreSQL server."""
    return pg_url() is not None


# ─── SQL dialect translation ──────────────────────────────────────────────────

def _to_pg_sql(sql: str) -> str:
    """Translate SQLite-dialect SQL to PostgreSQL-compatible SQL."""
    # Parameter placeholder: ? → %s
    sql = sql.replace("?", "%s")
    # INSERT OR IGNORE INTO → INSERT INTO  (ON CONFLICT DO NOTHING appended by callers)
    sql = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", sql, flags=re.IGNORECASE)
    return sql


# ─── PostgreSQL row / result wrappers ─────────────────────────────────────────

class _PGRow(dict):
    """Dict subclass that mirrors the sqlite3.Row column-name access interface."""

    def __getitem__(self, key: str) -> Any:  # type: ignore[override]
        return super().__getitem__(key)


class _PGResult:
    """Mimics the cursor returned by sqlite3's conn.execute()."""

    __slots__ = ("_rows",)

    def __init__(self, rows: list[_PGRow]) -> None:
        self._rows = rows

    def fetchone(self) -> _PGRow | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[_PGRow]:
        return self._rows


# ─── PostgreSQL connection wrapper ────────────────────────────────────────────

class _PGConn:
    """
    Wraps a psycopg2 connection so it exposes the same surface as
    sqlite3.Connection that JobStore actually uses:
      • conn.execute(sql, params) → result with .fetchone() / .fetchall()
      • conn.executescript(sql_block)
    """

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _PGResult:
        import psycopg2.extras  # type: ignore[import]
        had_or_ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\b", sql, re.IGNORECASE))
        adapted = _to_pg_sql(sql)
        if had_or_ignore:
            adapted = adapted.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        cur = self._raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            cur.execute(adapted, params if params else None)
        except Exception:
            self._raw.rollback()
            raise
        try:
            rows = [_PGRow(r) for r in (cur.fetchall() or [])]
        except Exception:
            rows = []
        return _PGResult(rows)

    def executescript(self, sql: str) -> None:
        """Execute a block of semicolon-separated SQL statements."""
        cur = self._raw.cursor()
        for raw_stmt in sql.split(";"):
            stmt = raw_stmt.strip()
            if not stmt or stmt.startswith("--"):
                continue
            had_or_ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\b", stmt, re.IGNORECASE))
            adapted = _to_pg_sql(stmt)
            if had_or_ignore:
                adapted = adapted.rstrip() + " ON CONFLICT DO NOTHING"
            try:
                cur.execute(adapted)
            except Exception as exc:
                err = str(exc).lower()
                if "already exists" in err or "duplicate" in err:
                    # DDL re-run is harmless; reset the aborted sub-transaction
                    self._raw.rollback()
                else:
                    raise


# ─── Context managers ─────────────────────────────────────────────────────────

@contextmanager
def _sqlite_connect(db_path: Any) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def _pg_connect(url: str) -> Iterator[_PGConn]:
    try:
        import psycopg2  # type: ignore[import]
    except ImportError as exc:
        raise ImportError(
            "PostgreSQL support requires psycopg2-binary. "
            "Install with: pip install psycopg2-binary"
        ) from exc
    raw = psycopg2.connect(url)
    raw.autocommit = False
    wrapper = _PGConn(raw)
    try:
        yield wrapper
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


@contextmanager
def db_connect(db_path: Any = None) -> Iterator[Any]:
    """
    Open a database connection, automatically selecting the right backend:
      • DATABASE_URL set (postgresql://...) → PostgreSQL via psycopg2
      • Otherwise                           → SQLite at db_path
    The yielded object has compatible execute() and executescript() methods.
    """
    url = pg_url()
    if url:
        with _pg_connect(url) as conn:
            yield conn
    else:
        with _sqlite_connect(db_path) as conn:
            yield conn
