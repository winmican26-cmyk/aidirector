"""
Review Actions and Overrides Layer — Batch 87

Creates a writable, persistent review-actions summary so human reviewers can
approve, reject, pin, override export decisions, and attach notes per reel.

This does NOT change scoring, ranking, or export logic.
It layers human decisions on top of machine-made pipeline decisions.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .review_identity import (
    resolve_reviewer_id,
    resolve_action_timestamp,
    stamp_review_record_for_create,
    stamp_review_record_for_update,
)
from .review_concurrency import (
    compute_review_state_hash,
    initialize_review_revision_fields,
    bump_review_revision_fields,
    extract_expected_state_for_key,
    check_review_conflict,
    build_conflict_entry,
)
from .review_assignment import initialize_assignment_fields

REVIEW_STATUS_UNREVIEWED = "unreviewed"
REVIEW_STATUS_APPROVED = "approved"
REVIEW_STATUS_REJECTED = "rejected"
REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT = "overridden_for_export"

VALID_REVIEW_STATUSES = {
    REVIEW_STATUS_UNREVIEWED,
    REVIEW_STATUS_APPROVED,
    REVIEW_STATUS_REJECTED,
    REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT,
}


def initialize_review_records(
    review_surface: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Initialize review records from final review surface summary.

    Each record starts in 'unreviewed' state with original export decisions
    preserved and no overrides applied.
    """
    if config is None:
        config = PipelineConfig()
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    records: list[dict[str, Any]] = []

    for entry in review_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if not key:
            continue

        original_selected = bool(entry.get("selected_for_export", False))

        record = {
            "representative_candidate_key": key,
            "representative_candidate_label": str(
                entry.get("representative_candidate_label") or key
            ),
            "review_status": REVIEW_STATUS_UNREVIEWED,
            "pinned": False,
            "reviewer_note": None,
            "override_selected_for_export": False,
            "override_reason": None,
            "final_review_state": "pending_review",
            "original_selected_for_export": original_selected,
            "effective_selected_for_export": original_selected,
        }
        # Stamp with creation identity/timestamps.
        record = stamp_review_record_for_create(record, reviewer, ts)
        # Initialize revision and hash fields.
        record = initialize_review_revision_fields(record, config)
        # Initialize assignment fields (Batch 95).
        record = initialize_assignment_fields(record, config=config)
        records.append(record)

    # Sort deterministically by key
    records.sort(key=lambda r: str(r["representative_candidate_key"]))
    return records


def apply_review_action(
    record: dict[str, Any],
    *,
    action: str,
    reviewer_note: str | None = None,
    override_reason: str | None = None,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
    expected_review_revision: int | None = None,
    expected_review_state_hash: str | None = None,
    candidate_key: str | None = None,
    candidate_label: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply a single review action to a review record.

    Supported actions:
    - approve: mark as approved, no override needed
    - reject: mark as rejected, no override needed
    - pin: pin for reviewer attention
    - unpin: remove pin
    - add_note: attach reviewer note without changing status
    - override_for_export: force export despite original exclusion
    - undo_override: restore original export decision

    If expected_review_revision or expected_review_state_hash is provided,
    validates against current record state before mutation. On mismatch,
    returns conflict payload without modifying the record.

    Returns updated record with reviewer identity, timestamps, and revision/hash stamped.
    Or returns conflict payload if optimistic concurrency check fails.
    """
    if config is None:
        config = PipelineConfig()
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    # Build expected state dict if provided.
    expected_state = None
    if expected_review_revision is not None or expected_review_state_hash is not None:
        expected_state = {
            "review_revision": expected_review_revision,
            "review_state_hash": expected_review_state_hash,
        }

    # Check for conflict if expected state provided.
    if expected_state is not None and config.review_optimistic_concurrency_enabled:
        conflict_result = check_review_conflict(record, expected_state, config)
        if conflict_result["has_conflict"]:
            return {
                "has_conflict": True,
                "conflict_entry": build_conflict_entry(
                    candidate_key=candidate_key or str(record.get("representative_candidate_key") or ""),
                    candidate_label=candidate_label or str(record.get("representative_candidate_label") or ""),
                    attempted_action_name=action,
                    conflict_result=conflict_result,
                    current_record=record,
                    session_id=session_id,
                    reviewer_id=reviewer,
                ),
                "record": record,  # Original record unchanged
            }

    record = dict(record)  # Copy to avoid mutation

    if action == "approve":
        record["review_status"] = REVIEW_STATUS_APPROVED
        record["override_selected_for_export"] = False
        record["override_reason"] = None
        record["effective_selected_for_export"] = record["original_selected_for_export"]
        record["final_review_state"] = "approved"
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "reject":
        record["review_status"] = REVIEW_STATUS_REJECTED
        record["override_selected_for_export"] = False
        record["override_reason"] = None
        record["effective_selected_for_export"] = False
        record["final_review_state"] = "rejected"
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "pin":
        record["pinned"] = True
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "unpin":
        record["pinned"] = False
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "add_note":
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "override_for_export":
        record["review_status"] = REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT
        record["override_selected_for_export"] = True
        record["effective_selected_for_export"] = True
        record["final_review_state"] = "overridden_for_export"
        if override_reason:
            record["override_reason"] = override_reason
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    elif action == "undo_override":
        record["override_selected_for_export"] = False
        record["override_reason"] = None
        record["effective_selected_for_export"] = record["original_selected_for_export"]
        record["final_review_state"] = "pending_review"
        record["review_status"] = REVIEW_STATUS_UNREVIEWED
        if reviewer_note:
            record["reviewer_note"] = reviewer_note

    else:
        raise ValueError(f"Unknown review action: {action}")

    # Stamp update identity/timestamps.
    record = stamp_review_record_for_update(record, reviewer, ts)
    # Bump revision and recompute hash.
    record = bump_review_revision_fields(record, config)
    return record


def build_review_actions_summary(
    review_surface: dict[str, Any],
    review_actions: list[dict[str, Any]] | None = None,
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
) -> dict[str, Any]:
    """Build a review actions summary from review surface and actions.

    If review_actions is None, initializes from review_surface with identity/timestamp stamps.
    If provided, uses the existing actions.
    """
    if review_actions is None:
        if config is None:
            config = PipelineConfig()
        review_actions = initialize_review_records(review_surface, config=config, reviewer_id=reviewer_id, action_timestamp=action_timestamp)

    # Separate by review status
    approved = [r for r in review_actions if r["review_status"] == REVIEW_STATUS_APPROVED]
    rejected = [r for r in review_actions if r["review_status"] == REVIEW_STATUS_REJECTED]
    overridden = [r for r in review_actions if r["review_status"] == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT]
    unreviewed = [r for r in review_actions if r["review_status"] == REVIEW_STATUS_UNREVIEWED]
    pinned = [r for r in review_actions if r.get("pinned", False)]

    # Compute effective export counts
    effective_selected = [r for r in review_actions if r["effective_selected_for_export"]]
    effective_excluded = [r for r in review_actions if not r["effective_selected_for_export"]]

    return {
        "total_reels": len(review_actions),
        "approved": approved,
        "rejected": rejected,
        "overridden_for_export": overridden,
        "unreviewed": unreviewed,
        "pinned": pinned,
        "effective_selected_for_export": effective_selected,
        "effective_excluded_from_export": effective_excluded,
        "all_review_actions": review_actions,
        "blockers": [],
    }


def apply_batch_review_actions(
    review_surface: dict[str, Any],
    actions: list[dict[str, Any]],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Apply a batch of review actions to review records.

    Each action dict must contain:
    - representative_candidate_key (required)
    - action (required): one of the supported actions
    - reviewer_note (optional)
    - override_reason (optional): required for override_for_export action

    Returns updated list of review records with reviewer identity and timestamps stamped.
    """
    if config is None:
        config = PipelineConfig()
    records = initialize_review_records(review_surface, config=config, reviewer_id=reviewer_id, action_timestamp=action_timestamp)
    records_by_key = {r["representative_candidate_key"]: r for r in records}

    for action_entry in actions:
        key = str(action_entry.get("representative_candidate_key") or "")
        action = str(action_entry.get("action") or "")
        note = action_entry.get("reviewer_note")
        reason = action_entry.get("override_reason")

        if key not in records_by_key:
            continue

        record = records_by_key[key]
        updated = apply_review_action(record, action=action, reviewer_note=note, override_reason=reason, config=config, reviewer_id=reviewer_id, action_timestamp=action_timestamp)
        records_by_key[key] = updated

    # Return in original order
    return list(records_by_key.values())


# --- Persistence and Merge Functions (Batch 88) ---


def load_review_actions_summary(path: str | Path) -> dict[str, Any] | None:
    """Load existing review actions summary from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "all_review_actions" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def merge_review_state(
    existing_summary: dict[str, Any],
    new_surface: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Merge existing review decisions with new review surface.

    Strategy:
    - For candidates that exist in both: preserve existing review decisions,
      update original_selected_for_export and label from new surface
    - For new candidates (not in existing): initialize as unreviewed with identity/timestamp stamps
    - For candidates no longer in new surface: drop them (they were removed
      by pipeline changes)

    Returns merged list of review records.
    """
    if config is None:
        config = PipelineConfig()
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    # Build existing lookup
    existing_by_key: dict[str, dict[str, Any]] = {}
    for record in existing_summary.get("all_review_actions", []):
        key = str(record.get("representative_candidate_key") or "")
        if key:
            existing_by_key[key] = record

    # Build new surface lookup for updated pipeline data
    new_by_key: dict[str, dict[str, Any]] = {}
    for entry in new_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            new_by_key[key] = entry

    merged: list[dict[str, Any]] = []
    all_keys = set(new_by_key.keys())

    for key in all_keys:
        new_entry = new_by_key[key]
        original_selected = bool(new_entry.get("selected_for_export", False))

        if key in existing_by_key:
            # Preserve existing review decisions but update pipeline data
            existing = existing_by_key[key]
            existing = dict(existing)  # Copy

            # Update label from new surface
            existing["representative_candidate_label"] = str(
                new_entry.get("representative_candidate_label")
                or existing.get("representative_candidate_label")
                or key
            )

            # Update original_selected_for_export from new pipeline run
            existing["original_selected_for_export"] = original_selected

            # Recompute effective_selected_for_export:
            # - If review_status is "rejected": effective is always False
            # - If review_status is "overridden_for_export": effective is always True
            # - Otherwise: effective matches original_selected_for_export
            status = existing.get("review_status", REVIEW_STATUS_UNREVIEWED)
            if status == REVIEW_STATUS_REJECTED:
                existing["effective_selected_for_export"] = False
            elif status == REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT:
                existing["effective_selected_for_export"] = True
            else:
                existing["effective_selected_for_export"] = original_selected

            merged.append(existing)
        else:
            # New candidate — initialize as unreviewed with identity/timestamp stamps
            record = {
                "representative_candidate_key": key,
                "representative_candidate_label": str(
                    new_entry.get("representative_candidate_label") or key
                ),
                "review_status": REVIEW_STATUS_UNREVIEWED,
                "pinned": False,
                "reviewer_note": None,
                "override_selected_for_export": False,
                "override_reason": None,
                "final_review_state": "pending_review",
                "original_selected_for_export": original_selected,
                "effective_selected_for_export": original_selected,
            }
            record = stamp_review_record_for_create(record, reviewer, ts)
            record = initialize_review_revision_fields(record, config)
            # Initialize assignment fields (Batch 95).
            record = initialize_assignment_fields(record, config=config)
            merged.append(record)

    # Sort deterministically by key
    merged.sort(key=lambda r: str(r["representative_candidate_key"]))
    return merged


def apply_incremental_review_actions(
    existing_records: list[dict[str, Any]],
    new_actions: list[dict[str, Any]],
    *,
    config: PipelineConfig | None = None,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Apply new review actions to existing review records.

    Only actions for known candidate keys are applied.
    Unknown keys are silently ignored.

    Returns updated list of review records with reviewer identity and timestamps stamped.
    """
    if config is None:
        config = PipelineConfig()
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    records_by_key = {
        str(r.get("representative_candidate_key") or ""): dict(r)
        for r in existing_records
    }

    for action_entry in new_actions:
        key = str(action_entry.get("representative_candidate_key") or "")
        action = str(action_entry.get("action") or "")
        note = action_entry.get("reviewer_note")
        reason = action_entry.get("override_reason")

        if key not in records_by_key:
            continue

        record = records_by_key[key]
        updated = apply_review_action(record, action=action, reviewer_note=note, override_reason=reason, config=config, reviewer_id=reviewer_id, action_timestamp=action_timestamp)
        records_by_key[key] = updated

    # Return sorted deterministically
    return sorted(records_by_key.values(), key=lambda r: str(r["representative_candidate_key"]))
