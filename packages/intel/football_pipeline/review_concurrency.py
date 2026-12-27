"""
Review Concurrency Helpers — Batch 94

Provides revision tracking, deterministic state hashing,
and optimistic concurrency conflict detection for review records.

This does NOT change scoring, ranking, or export logic.
It adds stale-state protection to the review workflow.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .config import PipelineConfig


# Deterministic tracked fields for state hashing.
# Excludes transient/ordering-only fields.
_STATE_HASH_FIELDS = [
    "review_status",
    "pinned",
    "reviewer_note",
    "override_selected_for_export",
    "override_reason",
    "original_selected_for_export",
    "effective_selected_for_export",
    "last_reviewer_id",
    "last_review_action_at",
]


def compute_review_state_hash(record: dict[str, Any], config: PipelineConfig) -> str | None:
    """Compute deterministic hash from tracked review-state fields.

    Returns None if hashing is disabled via config.
    """
    if not config.review_state_hash_enabled:
        return None

    state = {}
    for field in _STATE_HASH_FIELDS:
        state[field] = record.get(field)

    # Deterministic JSON serialization.
    canonical = json.dumps(state, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def initialize_review_revision_fields(record: dict[str, Any], config: PipelineConfig) -> dict[str, Any]:
    """Set revision = 1 and compute initial hash on record creation.

    Returns new dict with review_revision and review_state_hash fields.
    """
    record = dict(record)
    record["review_revision"] = 1
    record["review_state_hash"] = compute_review_state_hash(record, config)
    return record


def bump_review_revision_fields(record: dict[str, Any], config: PipelineConfig) -> dict[str, Any]:
    """Increment revision by 1 and recompute hash.

    Returns new dict with updated review_revision and review_state_hash.
    """
    record = dict(record)
    record["review_revision"] = int(record.get("review_revision", 0)) + 1
    record["review_state_hash"] = compute_review_state_hash(record, config)
    return record


def extract_expected_state_for_key(
    expected_states: dict[str, Any] | None,
    candidate_key: str,
) -> dict[str, Any] | None:
    """Extract expected revision/hash for a specific candidate key.

    Returns None if expected_states is None or key not present.
    """
    if expected_states is None:
        return None
    return expected_states.get(candidate_key)


def check_review_conflict(
    current_record: dict[str, Any],
    expected_state: dict[str, Any] | None,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Check if applying an action would conflict with current record state.

    Returns:
        {
            "has_conflict": bool,
            "conflict_reason": str | None,
            "expected_review_revision": int | None,
            "actual_review_revision": int,
            "expected_review_state_hash": str | None,
            "actual_review_state_hash": str | None,
        }

    If expected_state is None, no conflict is raised (backward compatibility).
    """
    actual_revision = int(current_record.get("review_revision", 0))
    actual_hash = current_record.get("review_state_hash")

    if expected_state is None:
        return {
            "has_conflict": False,
            "conflict_reason": None,
            "expected_review_revision": None,
            "actual_review_revision": actual_revision,
            "expected_review_state_hash": None,
            "actual_review_state_hash": actual_hash,
        }

    expected_revision = expected_state.get("review_revision")
    expected_hash = expected_state.get("review_state_hash")

    # Check for missing precondition if config requires it.
    if config.review_revision_required_for_session_actions and expected_revision is None:
        return {
            "has_conflict": True,
            "conflict_reason": "stale_revision_mismatch",
            "expected_review_revision": expected_revision,
            "actual_review_revision": actual_revision,
            "expected_review_state_hash": expected_hash,
            "actual_review_state_hash": actual_hash,
        }

    # Check revision mismatch.
    if expected_revision is not None and expected_revision != actual_revision:
        return {
            "has_conflict": True,
            "conflict_reason": "stale_revision_mismatch",
            "expected_review_revision": expected_revision,
            "actual_review_revision": actual_revision,
            "expected_review_state_hash": expected_hash,
            "actual_review_state_hash": actual_hash,
        }

    # Check hash mismatch.
    if expected_hash is not None and expected_hash != actual_hash:
        return {
            "has_conflict": True,
            "conflict_reason": "stale_hash_mismatch",
            "expected_review_revision": expected_revision,
            "actual_review_revision": actual_revision,
            "expected_review_state_hash": expected_hash,
            "actual_review_state_hash": actual_hash,
        }

    return {
        "has_conflict": False,
        "conflict_reason": None,
        "expected_review_revision": expected_revision,
        "actual_review_revision": actual_revision,
        "expected_review_state_hash": expected_hash,
        "actual_review_state_hash": actual_hash,
    }


def build_conflict_entry(
    candidate_key: str,
    candidate_label: str,
    attempted_action_name: str,
    conflict_result: dict[str, Any],
    current_record: dict[str, Any],
    session_id: str | None = None,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Build standardized conflict payload.

    Returns conflict dict suitable for session summary or conflict log.
    """
    return {
        "representative_candidate_key": candidate_key,
        "representative_candidate_label": candidate_label,
        "attempted_action_name": attempted_action_name,
        "expected_review_revision": conflict_result.get("expected_review_revision"),
        "actual_review_revision": conflict_result.get("actual_review_revision"),
        "expected_review_state_hash": conflict_result.get("expected_review_state_hash"),
        "actual_review_state_hash": conflict_result.get("actual_review_state_hash"),
        "conflict_reason": conflict_result.get("conflict_reason"),
        "current_last_reviewer_id": current_record.get("last_reviewer_id"),
        "current_last_review_action_at": current_record.get("last_review_action_at"),
        "session_id": session_id,
        "reviewer_id": reviewer_id,
    }
