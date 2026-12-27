"""
Per-Run Review Conflict Summary — Batch 94

Builds a compact conflict summary from a session summary for direct UI consumption.
This is a per-run artifact, not append-only history.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_conflict_summary(
    session_summary: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build a per-run conflict summary from session summary.

    Returns:
        {
            "conflicted_reels": [...],
            "summary_stats": {
                "total_conflicts": int,
                "stale_revision_conflicts": int,
                "stale_hash_conflicts": int,
                "record_missing_conflicts": int,
                "already_changed_conflicts": int,
            },
            "blockers": [],
        }
    """
    conflicted_reels = list(session_summary.get("conflicted_reels", []))

    # Group by conflict reason.
    stale_revision = 0
    stale_hash = 0
    record_missing = 0
    already_changed = 0

    for conflict in conflicted_reels:
        reason = str(conflict.get("conflict_reason") or "")
        if "stale_revision" in reason:
            stale_revision += 1
        elif "stale_hash" in reason:
            stale_hash += 1
        elif "record_missing" in reason:
            record_missing += 1
        elif "already_changed" in reason:
            already_changed += 1

    return {
        "conflicted_reels": conflicted_reels,
        "summary_stats": {
            "total_conflicts": len(conflicted_reels),
            "stale_revision_conflicts": stale_revision,
            "stale_hash_conflicts": stale_hash,
            "record_missing_conflicts": record_missing,
            "already_changed_conflicts": already_changed,
        },
        "blockers": [],
    }
