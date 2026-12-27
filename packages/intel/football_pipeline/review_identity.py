"""
Reviewer Identity and Timestamp Helpers — Batch 93

Provides deterministic reviewer resolution and timestamp generation
for all review-related mutations.

Supports test injection via config.review_time_mode = "fixed_for_tests".
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig


def resolve_reviewer_id(reviewer_id: str | None, config: PipelineConfig) -> str:
    """Resolve reviewer identity from explicit ID or config default.

    Returns:
        reviewer_id if truthy, else config default, else "unknown_reviewer"
    """
    if reviewer_id and reviewer_id.strip():
        return reviewer_id.strip()
    if config.reviewer_identity_enabled and config.default_reviewer_id.strip():
        return config.default_reviewer_id
    return "unknown_reviewer"


def resolve_action_timestamp(config: PipelineConfig, now_value: str | None = None) -> str:
    """Resolve deterministic ISO-like timestamp.

    If config.review_time_mode == "fixed_for_tests" and now_value is provided,
    returns now_value. Otherwise generates current UTC ISO timestamp.
    """
    if config.review_time_mode == "fixed_for_tests" and now_value:
        return now_value
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def stamp_review_record_for_create(
    record: dict[str, Any],
    reviewer_id: str,
    timestamp: str,
) -> dict[str, Any]:
    """Stamp a newly created review record with identity and time fields.

    Sets:
        review_created_at
        review_updated_at
        last_reviewer_id
        last_review_action_at
    """
    record = dict(record)
    record["review_created_at"] = timestamp
    record["review_updated_at"] = timestamp
    record["last_reviewer_id"] = reviewer_id
    record["last_review_action_at"] = timestamp
    return record


def stamp_review_record_for_update(
    record: dict[str, Any],
    reviewer_id: str,
    timestamp: str,
) -> dict[str, Any]:
    """Stamp an updated review record with new identity and time.

    Updates:
        last_reviewer_id
        last_review_action_at
        review_updated_at
    Preserves review_created_at.
    """
    record = dict(record)
    record["last_reviewer_id"] = reviewer_id
    record["last_review_action_at"] = timestamp
    record["review_updated_at"] = timestamp
    return record
