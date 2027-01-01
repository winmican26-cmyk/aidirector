"""Helpers for persisting user-visible pipeline stage status on a Job."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def set_pipeline_stage(
    job: Any,
    stage: str,
    status: str,
    *,
    error: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    timing = dict(job.pipeline_timing or {})
    stages = dict(timing.get("stages") or {})
    previous = dict(stages.get(stage) or {})
    now = datetime.now(timezone.utc).isoformat()
    state = {
        **previous,
        "status": status,
        "error": error,
        "started_at": (
            now
            if status == "running" and previous.get("status") != "running"
            else previous.get("started_at")
        ),
        "updated_at": now,
        "finished_at": now if status in {"succeeded", "failed", "degraded"} else None,
    }
    if details is not None:
        state["details"] = {**(previous.get("details") or {}), **details}
    stages[stage] = state
    timing["stages"] = stages
    job.pipeline_timing = timing
