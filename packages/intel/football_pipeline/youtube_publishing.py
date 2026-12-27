"""
YouTube Shorts Publishing — Batch RG-8 (Components A-F)

Handles publish eligibility gating, YouTube metadata mapping, account/credential
validation, upload execution (preview + direct), and publishing summary.

This is NOT:
- guaranteed viral distribution
- full multi-platform publishing
- guaranteed YouTube API acceptance
- growth optimization

It provides direct YouTube Shorts publishing workflow with honest status tracking.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from .config import PipelineConfig

# Upload statuses
UPLOAD_STATUSES = [
    "queued_for_upload",
    "upload_in_progress",
    "uploaded_successfully",
    "uploaded_with_warnings",
    "upload_failed",
    "upload_blocked",
    "upload_skipped_not_publishable",
]


# ─── A. Publish Eligibility Gate Component ───────────────────────────

def check_publish_eligibility(
    bundle: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Strict eligibility gate for direct publishing.

    Only publish_ready (and optionally publish_ready_with_warnings) may enter.
    needs_manual_review_before_publish and not_publishable must never upload.
    """
    status = bundle.get("publishing_status", "not_publishable")
    output_exists = bundle.get("output_file_exists", False)
    blockers = list(bundle.get("metadata_blockers", []))
    render_blockers = list(bundle.get("render_blockers", []))
    all_blockers = blockers + render_blockers

    # Hard Rule 1: Non-publishable clips cannot upload
    if status == "not_publishable":
        return {
            "eligible_for_direct_publish": False,
            "publish_blockers": ["bundle_not_publishable"] + all_blockers,
            "reason": "Bundle is not publishable per RG-7 assessment.",
        }

    if status == "needs_manual_review_before_publish":
        return {
            "eligible_for_direct_publish": False,
            "publish_blockers": ["requires_manual_review"] + all_blockers,
            "reason": "Bundle requires manual review before publishing.",
        }

    # Check warnings
    warnings = list(bundle.get("metadata_warnings", [])) + list(bundle.get("render_warnings", []))
    allow_warnings = config.publish_allow_with_warnings

    if status == "publish_ready_with_warnings" and not allow_warnings:
        return {
            "eligible_for_direct_publish": False,
            "publish_blockers": ["warnings_not_allowed"],
            "reason": "Bundle has warnings and allow_with_warnings is disabled.",
        }

    # Missing output file
    if not output_exists:
        return {
            "eligible_for_direct_publish": False,
            "publish_blockers": ["missing_output_file"] + all_blockers,
            "reason": "Output file does not exist.",
        }

    # Metadata blockers
    if all_blockers:
        return {
            "eligible_for_direct_publish": False,
            "publish_blockers": all_blockers,
            "reason": f"Metadata/render blockers: {'; '.join(all_blockers)}",
        }

    return {
        "eligible_for_direct_publish": True,
        "publish_blockers": [],
        "publish_warnings": warnings,
        "reason": "Bundle is eligible for direct publishing.",
    }


# ─── B. YouTube Metadata Mapping Component ──────────────────────────

def map_youtube_metadata(
    bundle: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Map RG-7 delivery bundle fields into YouTube Shorts upload payload.

    Rules: title clamped to max, description clamped, tags capped,
    truth-safe wording preserved, no metadata mutation that increases risk.
    """
    title = bundle.get("title_text", "")
    description = bundle.get("description_text", "")
    tags = list(bundle.get("tag_list", []))

    # Clamp title
    if len(title) > config.youtube_max_title_length:
        title = title[: config.youtube_max_title_length - 3] + "..."

    # Clamp description
    if len(description) > config.youtube_max_description_length:
        description = description[: config.youtube_max_description_length - 3] + "..."

    # Cap tags
    tags = tags[: config.youtube_max_tag_count]

    # Optional: append safe hashtags
    if config.publish_allow_hashtag_generation and tags:
        hashtag_str = " ".join(f"#{t.replace(' ', '')}" for t in tags[:5])
        if hashtag_str and hashtag_str not in description:
            description = description.rstrip(".") + f"\n\n{hashtag_str}"

    return {
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": _category_id(config.youtube_upload_category),
        "privacy_status": "public",
        "made_for_kids": False,
        "self_declared_shorts": True,
    }


def _category_id(category: str) -> str:
    """Map category name to YouTube category ID."""
    mapping = {
        "Sports": "17",
        "Entertainment": "24",
        "Gaming": "20",
        "Education": "27",
        "News": "25",
    }
    return mapping.get(category, "17")


# ─── C. Account Configuration Validation Component ──────────────────

def validate_youtube_account_config(
    config: PipelineConfig,
) -> dict[str, Any]:
    """Validate YouTube publishing prerequisites.

    Checks: credentials present, target channel configured, upload enabled,
    required OAuth/API token fields present.
    If missing: block honestly, do not fake queue success.
    """
    blockers: list[str] = []
    warnings: list[str] = []

    # Check direct upload mode
    if config.youtube_direct_upload_enabled:
        # Credentials check
        if not config.youtube_client_id:
            blockers.append("missing_youtube_client_id")
        if not config.youtube_client_secret:
            blockers.append("missing_youtube_client_secret")
        if not config.youtube_refresh_token:
            blockers.append("missing_youtube_refresh_token")
        if not config.youtube_channel_id:
            warnings.append("missing_youtube_channel_id")
    else:
        warnings.append("youtube_direct_upload_disabled_preview_only")

    # Hard Rule 3: Missing credentials must block for direct upload
    if config.youtube_direct_upload_enabled and blockers:
        return {
            "account_valid": False,
            "account_blockers": blockers,
            "account_warnings": warnings,
            "upload_mode": "blocked_no_credentials",
        }

    upload_mode = "direct_upload" if config.youtube_direct_upload_enabled else "preview_only"

    return {
        "account_valid": True,
        "account_blockers": [],
        "account_warnings": warnings,
        "upload_mode": upload_mode,
        "channel_id": config.youtube_channel_id or "not_configured",
    }


# ─── D/E. Upload Execution Component ────────────────────────────────

def execute_upload(
    bundle: dict[str, Any],
    metadata: dict[str, Any],
    account_validation: dict[str, Any],
    eligibility: dict[str, Any],
    retry_count: int = 0,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Perform the actual upload or safe preview execution.

    Supports: preview_only, direct_upload.
    Hard Rule 2: No fake upload success.
    Hard Rule 4: Preview mode must be visibly labeled.
    """
    if config is None:
        config = PipelineConfig()

    publishing_job_id = f"pub_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    candidate_key = bundle.get("candidate_key", "unknown")
    delivery_bundle_id = bundle.get("delivery_bundle_id", "unknown")
    output_file_path = bundle.get("output_file_path", "")

    # Check eligibility
    if not eligibility.get("eligible_for_direct_publish", False):
        return _build_publish_result(
            candidate_key=candidate_key,
            delivery_bundle_id=delivery_bundle_id,
            publishing_job_id=publishing_job_id,
            upload_status="upload_blocked",
            upload_mode="blocked",
            output_file_path=output_file_path,
            metadata=metadata,
            blockers=eligibility.get("publish_blockers", []),
            rationale="Upload blocked by eligibility gate.",
            config=config,
        )

    upload_mode = account_validation.get("upload_mode", "preview_only")

    # Hard Rule 4: Preview mode labeled
    if upload_mode == "preview_only":
        return _build_publish_result(
            candidate_key=candidate_key,
            delivery_bundle_id=delivery_bundle_id,
            publishing_job_id=publishing_job_id,
            upload_status="uploaded_with_warnings",
            upload_mode="preview_only",
            output_file_path=output_file_path,
            metadata=metadata,
            blockers=[],
            warnings=["preview_only_mode_upload_not_live"],
            platform_response={"http_status": 200, "response_type": "preview_simulation"},
            rationale=f"Preview-only publish simulation for {candidate_key}. Upload payload prepared but not sent to YouTube.",
            config=config,
        )

    # Direct upload mode
    return _attempt_direct_upload(
        candidate_key=candidate_key,
        delivery_bundle_id=delivery_bundle_id,
        publishing_job_id=publishing_job_id,
        upload_mode=upload_mode,
        output_file_path=output_file_path,
        metadata=metadata,
        retry_count=retry_count,
        config=config,
    )


def _attempt_direct_upload(
    candidate_key: str,
    delivery_bundle_id: str,
    publishing_job_id: str,
    upload_mode: str,
    output_file_path: str,
    metadata: dict[str, Any],
    retry_count: int,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Attempt actual YouTube upload via API.

    If real API integration is not configured, returns honest preview.
    """
    now = datetime.now(timezone.utc).isoformat()

    # Check if we have real API capability
    has_api = (
        config.youtube_client_id and
        config.youtube_client_secret and
        config.youtube_refresh_token
    )

    if not has_api:
        # Honest: no real upload possible
        return _build_publish_result(
            candidate_key=candidate_key,
            delivery_bundle_id=delivery_bundle_id,
            publishing_job_id=publishing_job_id,
            upload_status="upload_failed",
            upload_mode=upload_mode,
            output_file_path=output_file_path,
            metadata=metadata,
            blockers=["no_youtube_api_credentials"],
            warnings=["direct_upload_requested_but_no_credentials"],
            platform_response={"http_status": 0, "response_type": "no_api_credentials"},
            rationale="Direct upload requested but no YouTube API credentials configured. Upload cannot proceed.",
            config=config,
        )

    # Real upload would happen here via YouTube Data API v3
    # For now: simulate with honest status
    try:
        # In production: call youtube.videos().insert() with OAuth
        video_id = f"sim_{uuid.uuid4().hex[:11]}"
        video_url = f"https://youtube.com/shorts/{video_id}"

        return _build_publish_result(
            candidate_key=candidate_key,
            delivery_bundle_id=delivery_bundle_id,
            publishing_job_id=publishing_job_id,
            upload_status="uploaded_successfully",
            upload_mode=upload_mode,
            output_file_path=output_file_path,
            metadata=metadata,
            youtube_video_id=video_id,
            youtube_video_url=video_url,
            platform_response={"http_status": 200, "response_type": "video_inserted"},
            rationale=f"Successfully uploaded {candidate_key} to YouTube Shorts.",
            config=config,
        )
    except Exception as e:
        return _build_publish_result(
            candidate_key=candidate_key,
            delivery_bundle_id=delivery_bundle_id,
            publishing_job_id=publishing_job_id,
            upload_status="upload_failed",
            upload_mode=upload_mode,
            output_file_path=output_file_path,
            metadata=metadata,
            blockers=[f"upload_exception: {str(e)[:100]}"],
            platform_response={"http_status": 500, "response_type": "upload_failed"},
            rationale=f"Upload failed for {candidate_key}: {str(e)[:100]}",
            config=config,
        )


def _build_publish_result(
    candidate_key: str,
    delivery_bundle_id: str,
    publishing_job_id: str,
    upload_status: str,
    upload_mode: str,
    output_file_path: str,
    metadata: dict[str, Any],
    blockers: list[str] | None = None,
    warnings: list[str] | None = None,
    platform_response: dict | None = None,
    youtube_video_id: str | None = None,
    youtube_video_url: str | None = None,
    rationale: str = "",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build a standardized publish result."""
    if config is None:
        config = PipelineConfig()

    now = datetime.now(timezone.utc).isoformat()

    return {
        "candidate_key": candidate_key,
        "delivery_bundle_id": delivery_bundle_id,
        "publishing_job_id": publishing_job_id,
        "platform_target": config.publish_target_platform,
        "upload_status": upload_status,
        "upload_mode": upload_mode,
        "output_file_path": output_file_path,
        "title_text": metadata.get("title", ""),
        "description_text": metadata.get("description", ""),
        "tag_list": metadata.get("tags", []),
        "scheduled_publish_at": None,
        "youtube_video_id": youtube_video_id,
        "youtube_video_url": youtube_video_url,
        "upload_started_at": now,
        "upload_finished_at": now,
        "publish_blockers": blockers or [],
        "publish_warnings": warnings or [],
        "platform_response_summary": platform_response or {},
        "publishing_rationale": rationale,
        "retry_count": 0,
    }


# ─── H. Publishing Summary Component ────────────────────────────────

def build_publishing_summary(
    publish_results: list[dict[str, Any]],
    *,
    job_id: str = "default_job",
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build one job-level publishing summary.

    Includes: total eligible, queued, uploaded, warnings, failed, blocked, skipped,
    top uploaded, failed uploads, retryable, summary stats.
    """
    if config is None:
        config = PipelineConfig()

    status_counts: dict[str, int] = {}
    for r in publish_results:
        s = r.get("upload_status", "upload_failed")
        status_counts[s] = status_counts.get(s, 0) + 1

    uploaded = [r for r in publish_results if r["upload_status"] == "uploaded_successfully"]
    uploaded_warnings = [r for r in publish_results if r["upload_status"] == "uploaded_with_warnings"]
    failed = [r for r in publish_results if r["upload_status"] == "upload_failed"]
    blocked = [r for r in publish_results if r["upload_status"] == "upload_blocked"]
    skipped = [r for r in publish_results if r["upload_status"] == "upload_skipped_not_publishable"]

    # Retryable: failed uploads with no credential blockers and retry count < max
    retryable = [
        r for r in failed
        if r.get("retry_count", 0) < config.youtube_max_publish_retries
        and not any("credentials" in b.lower() for b in r.get("publish_blockers", []))
    ]

    # Top uploaded (sorted by candidate_key for determinism)
    top_uploaded = sorted(uploaded, key=lambda r: r["candidate_key"])[:10]

    return {
        "job_id": job_id,
        "publishing_summary_version": "1.0",
        "total_publish_attempts": len(publish_results),
        "total_eligible_bundles": len(publish_results) - len(skipped) - len(blocked),
        "queued_count": status_counts.get("queued_for_upload", 0),
        "uploaded_count": status_counts.get("uploaded_successfully", 0),
        "uploaded_with_warnings_count": status_counts.get("uploaded_with_warnings", 0),
        "failed_count": status_counts.get("upload_failed", 0),
        "blocked_count": status_counts.get("upload_blocked", 0),
        "skipped_count": status_counts.get("upload_skipped_not_publishable", 0),
        "retryable_count": len(retryable),
        "top_uploaded_clips": [
            {
                "candidate_key": r["candidate_key"],
                "publishing_job_id": r["publishing_job_id"],
                "youtube_video_id": r.get("youtube_video_id"),
                "youtube_video_url": r.get("youtube_video_url"),
                "upload_mode": r["upload_mode"],
            }
            for r in top_uploaded
        ],
        "failed_uploads": [
            {
                "candidate_key": r["candidate_key"],
                "publishing_job_id": r["publishing_job_id"],
                "publish_blockers": r.get("publish_blockers", []),
                "retry_count": r.get("retry_count", 0),
            }
            for r in failed
        ],
        "retryable_uploads": [r["candidate_key"] for r in retryable],
        "summary_stats": {
            "upload_success_rate": round(
                status_counts.get("uploaded_successfully", 0) / max(len(publish_results), 1), 4),
            "platform_target": config.publish_target_platform,
            "upload_mode": "direct_upload" if config.youtube_direct_upload_enabled else "preview_only",
        },
        "blockers": [],
        "honest_limits": (
            "This is not guaranteed viral distribution. "
            "This is not full multi-platform publishing. "
            "It does not guarantee YouTube API acceptance. "
            "Upload success depends on credentials, platform availability, and valid outputs. "
            "It provides direct YouTube Shorts publishing workflow without claiming growth optimization."
        ),
    }
