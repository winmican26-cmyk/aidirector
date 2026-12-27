"""
Structured Review Annotations, Tags, and Evidence Cards — Batch 97

Provides persistent structured annotations for each candidate reel,
separate from free-text reviewer_note in review actions.

Supports controlled tags, boolean flags, and annotation status tracking.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PipelineConfig


# --- Controlled tag vocabulary ---

SUPPORTED_CONTENT_TAGS = {
    "goal_candidate", "assist_candidate", "dribble_candidate",
    "build_up_candidate", "celebration_candidate", "replay_heavy",
    "crowd_reaction", "commentary_peak", "multi_angle",
    "close_up", "wide_play",
}

SUPPORTED_REVIEW_TAGS = {
    "needs_second_review", "needs_manual_trim", "needs_identity_check",
    "needs_export_check", "safe_to_publish", "not_publish_ready",
    "high_interest", "low_interest",
}

SUPPORTED_QUALITY_TAGS = {
    "high_visual_quality", "low_visual_quality",
    "high_confidence_machine", "low_confidence_machine",
    "high_confidence_human", "unclear_evidence",
}

ALL_SUPPORTED_TAGS = SUPPORTED_CONTENT_TAGS | SUPPORTED_REVIEW_TAGS | SUPPORTED_QUALITY_TAGS

VALID_ANNOTATION_STATUSES = {
    "draft", "under_review", "approved", "archived",
}


def _validate_tags(tags: list[str], config: PipelineConfig) -> list[str]:
    """Filter tags to only supported ones unless custom tags allowed."""
    valid: list[str] = []
    for t in tags:
        if t in ALL_SUPPORTED_TAGS:
            if t not in valid:
                valid.append(t)
        elif config.review_annotations_allow_custom_tags:
            if t not in valid:
                valid.append(t)
    return valid


def _now_ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# --- Initialization ---


def initialize_review_annotations(
    review_surface: dict[str, Any],
    *,
    reviewer_id: str,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Create fresh annotation records from review surface.

    All new candidates start with empty tags/flags and 'draft' status.
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_annotations_enabled:
        return {
            "annotation_records": [],
            "summary_stats": {"total_records": 0},
            "blockers": [{"reason": "review_annotations_disabled"}],
        }

    ts = _now_ts()
    records: list[dict[str, Any]] = []

    for entry in review_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if not key:
            continue
        label = str(entry.get("representative_candidate_label") or key)

        record = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "annotation_tags": [],
            "annotation_flags": {
                "flag_publish_ready": False,
                "flag_needs_manual_review": False,
                "flag_needs_identity_verification": False,
                "flag_needs_trim": False,
                "flag_contains_strong_evidence": False,
                "flag_machine_selected": False,
                "flag_human_selected": False,
                "flag_decision_changed_by_review": False,
            },
            "annotation_summary": None,
            "annotation_confidence_note": None,
            "annotation_export_note": None,
            "annotation_evidence_note": None,
            "annotation_status": "draft",
            "annotated_by_reviewer_id": None,
            "annotation_created_at": ts,
            "annotation_updated_at": ts,
        }
        records.append(record)

    records.sort(key=lambda r: str(r["representative_candidate_key"]))
    return {
        "annotation_records": records,
        "summary_stats": {"total_records": len(records)},
        "blockers": [],
    }


# --- Persistence ---


def load_review_annotations(path: str | Path) -> dict[str, Any] | None:
    """Load existing review annotations from disk."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "annotation_records" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


# --- Merge ---


def merge_review_annotations(
    existing_annotations: dict[str, Any],
    current_surface: dict[str, Any],
    *,
    reviewer_id: str,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Merge existing annotations with current review surface.

    Strategy:
    - For candidates in both: preserve existing annotation tags/flags/notes,
      update label from surface
    - For new candidates: initialize fresh annotation
    - For candidates no longer in surface: drop them
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_annotations_enabled:
        return {
            "annotation_records": [],
            "summary_stats": {"total_records": 0},
            "blockers": [{"reason": "review_annotations_disabled"}],
        }

    # Build lookup maps.
    existing_by_key: dict[str, dict[str, Any]] = {}
    for rec in existing_annotations.get("annotation_records", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            existing_by_key[key] = rec

    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in current_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    ts = _now_ts()
    merged: list[dict[str, Any]] = []

    for key in sorted(surface_by_key.keys()):
        surface_entry = surface_by_key[key]
        label = str(surface_entry.get("representative_candidate_label") or key)

        if key in existing_by_key:
            # Preserve existing annotation, update label.
            existing = copy.deepcopy(existing_by_key[key])
            existing["representative_candidate_label"] = label
            existing["annotation_updated_at"] = ts
            merged.append(existing)
        else:
            # New candidate — fresh annotation.
            record = {
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "annotation_tags": [],
                "annotation_flags": {
                    "flag_publish_ready": False,
                    "flag_needs_manual_review": False,
                    "flag_needs_identity_verification": False,
                    "flag_needs_trim": False,
                    "flag_contains_strong_evidence": False,
                    "flag_machine_selected": False,
                    "flag_human_selected": False,
                    "flag_decision_changed_by_review": False,
                },
                "annotation_summary": None,
                "annotation_confidence_note": None,
                "annotation_export_note": None,
                "annotation_evidence_note": None,
                "annotation_status": "draft",
                "annotated_by_reviewer_id": None,
                "annotation_created_at": ts,
                "annotation_updated_at": ts,
            }
            merged.append(record)

    return {
        "annotation_records": merged,
        "summary_stats": {"total_records": len(merged)},
        "blockers": [],
    }


# --- Annotation updates ---


def apply_annotation_update(
    records: dict[str, Any],
    *,
    candidate_key: str,
    update_payload: dict[str, Any],
    reviewer_id: str,
    action_timestamp: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Apply one annotation update to matching candidate.

    Returns updated records dict.
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_annotations_enabled:
        return {
            **records,
            "blockers": [{"reason": "review_annotations_disabled"}],
        }

    records = copy.deepcopy(records)
    ts = action_timestamp or _now_ts()
    target = None
    for rec in records.get("annotation_records", []):
        if str(rec.get("representative_candidate_key") or "") == candidate_key:
            target = rec
            break

    if target is None:
        return {
            **records,
            "blockers": [{"reason": "candidate_key_not_found", "key": candidate_key}],
        }

    # Update tags.
    if "annotation_tags" in update_payload:
        raw_tags = update_payload["annotation_tags"]
        validated = _validate_tags(raw_tags, config)
        # Enforce max tags.
        if config.max_annotation_tags_per_reel > 0:
            validated = validated[:config.max_annotation_tags_per_reel]
        target["annotation_tags"] = validated

    # Update flags.
    if "annotation_flags" in update_payload:
        flags = update_payload["annotation_flags"]
        for fk, fv in flags.items():
            if fk in target.get("annotation_flags", {}):
                target["annotation_flags"][fk] = bool(fv)

    # Update text fields with length limits.
    for field in ("annotation_summary", "annotation_confidence_note", "annotation_export_note", "annotation_evidence_note"):
        if field in update_payload:
            val = update_payload[field]
            if val is not None and config.max_annotation_summary_length > 0:
                val = str(val)[:config.max_annotation_summary_length]
            target[field] = val

    # Update status.
    status = update_payload.get("annotation_status")
    if status and status in VALID_ANNOTATION_STATUSES:
        target["annotation_status"] = status

    # Update attribution.
    target["annotated_by_reviewer_id"] = reviewer_id
    target["annotation_updated_at"] = ts

    return records


def apply_batch_annotation_updates(
    records: dict[str, Any],
    updates: list[dict[str, Any]],
    *,
    reviewer_id: str,
    action_timestamp: str | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Apply multiple annotation updates sequentially."""
    if config is None:
        config = PipelineConfig()
    for upd in updates:
        key = str(upd.get("representative_candidate_key") or "")
        payload = {k: v for k, v in upd.items() if k != "representative_candidate_key"}
        records = apply_annotation_update(
            records, candidate_key=key, update_payload=payload,
            reviewer_id=reviewer_id, action_timestamp=action_timestamp, config=config,
        )
    return records


def build_review_annotations_summary(
    records: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build summary stats from annotation records."""
    if config is None:
        config = PipelineConfig()
    ann_records = records.get("annotation_records", [])

    total_with_tags = sum(1 for r in ann_records if r.get("annotation_tags"))
    total_draft = sum(1 for r in ann_records if r.get("annotation_status") == "draft")
    total_approved = sum(1 for r in ann_records if r.get("annotation_status") == "approved")
    total_publish_ready = sum(1 for r in ann_records if r.get("annotation_flags", {}).get("flag_publish_ready"))

    return {
        "annotation_records": ann_records,
        "summary_stats": {
            "total_records": len(ann_records),
            "total_with_tags": total_with_tags,
            "total_draft": total_draft,
            "total_approved": total_approved,
            "total_publish_ready": total_publish_ready,
        },
        "blockers": [],
    }
