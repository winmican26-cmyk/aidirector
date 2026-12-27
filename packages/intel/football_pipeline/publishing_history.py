"""
Publishing History — Batch RG-8 (Component F)

Maintains structured history records of all publish attempts.
Essential for audit, retries, UI status, debugging, and future analytics.

Hard Rule 6: Publishing history keeps failures and blocks visible.
"""
from __future__ import annotations

from typing import Any
from .config import PipelineConfig


def append_publish_history_entries(
    publish_results: list[dict[str, Any]],
    *,
    existing_history: list[dict[str, Any]] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Append structured history records for publish attempts.

    Each history record includes: job id, bundle id, candidate key, platform,
    upload status, timestamps, response summary, warnings/blockers, retry count.

    Failures and blocks remain visible (Hard Rule 6).
    """
    if config is None:
        config = PipelineConfig()

    history = list(existing_history) if existing_history else []

    for result in publish_results:
        entry = {
            "publishing_job_id": result.get("publishing_job_id", "unknown"),
            "candidate_key": result.get("candidate_key", "unknown"),
            "delivery_bundle_id": result.get("delivery_bundle_id", "unknown"),
            "platform_target": result.get("platform_target", config.publish_target_platform),
            "upload_status": result.get("upload_status", "upload_failed"),
            "upload_mode": result.get("upload_mode", "unknown"),
            "retry_count": result.get("retry_count", 0),
            "upload_started_at": result.get("upload_started_at", ""),
            "upload_finished_at": result.get("upload_finished_at", ""),
            "youtube_video_id": result.get("youtube_video_id"),
            "youtube_video_url": result.get("youtube_video_url"),
            "platform_response_summary": result.get("platform_response_summary", {}),
            "publish_blockers": result.get("publish_blockers", []),
            "publish_warnings": result.get("publish_warnings", []),
            "publishing_rationale": result.get("publishing_rationale", ""),
        }
        history.append(entry)

    return {
        "history_version": config.publishing_history_version,
        "publishing_history_entries": history,
        "total_entries": len(history),
        "summary": {
            "uploaded_count": sum(1 for e in history if e["upload_status"] == "uploaded_successfully"),
            "uploaded_with_warnings_count": sum(1 for e in history if e["upload_status"] == "uploaded_with_warnings"),
            "failed_count": sum(1 for e in history if e["upload_status"] == "upload_failed"),
            "blocked_count": sum(1 for e in history if e["upload_status"] == "upload_blocked"),
            "skipped_count": sum(1 for e in history if e["upload_status"] == "upload_skipped_not_publishable"),
        },
        "blockers": [],
        "honest_limits": (
            "Publishing history records all attempts including failures and blocks. "
            "This is not guaranteed viral distribution or full multi-platform publishing. "
            "It does not guarantee YouTube API acceptance."
        ),
    }


def get_retry_history_for_candidate(
    history: dict[str, Any],
    candidate_key: str,
) -> list[dict[str, Any]]:
    """Get all publish attempts for a specific candidate."""
    entries = history.get("publishing_history_entries", [])
    return [e for e in entries if e.get("candidate_key") == candidate_key]


def classify_failure_types(
    history: dict[str, Any],
) -> dict[str, int]:
    """Classify failure types across all history entries."""
    entries = history.get("publishing_history_entries", [])
    classification: dict[str, int] = {}

    for entry in entries:
        status = entry.get("upload_status", "")
        blockers = entry.get("publish_blockers", [])

        if status == "upload_failed":
            if any("credential" in b.lower() for b in blockers):
                classification["missing_credentials"] = classification.get("missing_credentials", 0) + 1
            elif any("api" in b.lower() or "upload" in b.lower() for b in blockers):
                classification["platform_upload_failure"] = classification.get("platform_upload_failure", 0) + 1
            else:
                classification["unknown_failure"] = classification.get("unknown_failure", 0) + 1
        elif status == "upload_blocked":
            classification["blocked_by_eligibility"] = classification.get("blocked_by_eligibility", 0) + 1
        elif status == "upload_skipped_not_publishable":
            classification["skipped_not_publishable"] = classification.get("skipped_not_publishable", 0) + 1

    return classification
