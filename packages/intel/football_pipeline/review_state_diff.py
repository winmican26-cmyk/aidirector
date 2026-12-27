"""
Review State Diff — Batch 107

Compares two review states and summarizes exactly what changed.
Deterministic, compact, tracks only meaningful fields.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig

_TRACKED_FIELDS = [
    "review_status",
    "effective_selected_for_export",
    "original_selected_for_export",
    "pinned",
    "assigned_reviewer_id",
    "assignment_status",
    "override_selected_for_export",
    "reviewer_note",
    "last_reviewer_id",
    "last_review_action_at",
]


def build_review_state_diff(
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Compare two review states and summarize exactly what changed."""
    if config is None:
        config = PipelineConfig()
    if not config.review_state_diff_enabled:
        return {
            "state_diff": None,
            "blockers": [{"reason": "review_state_diff_disabled"}],
            "summary_stats": {},
        }

    if not before_state or not after_state:
        return {
            "state_diff": None,
            "blockers": [{"reason": "no_before_after_state_available"}],
            "summary_stats": {},
        }

    before_records = before_state.get("all_review_actions", [])
    after_records = after_state.get("all_review_actions", [])

    before_by_key: dict[str, dict[str, Any]] = {}
    for rec in before_records:
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            before_by_key[key] = rec

    after_by_key: dict[str, dict[str, Any]] = {}
    for rec in after_records:
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            after_by_key[key] = rec

    all_keys = sorted(set(before_by_key.keys()) | set(after_by_key.keys()))

    changed_keys: list[str] = []
    unchanged_keys: list[str] = []
    field_change_counts: dict[str, int] = {}
    candidate_diffs: list[dict[str, Any]] = []

    for key in all_keys:
        before_rec = before_by_key.get(key)
        after_rec = after_by_key.get(key)

        # Candidate added/removed.
        if before_rec is None and after_rec is not None:
            changed_keys.append(key)
            candidate_diffs.append({
                "representative_candidate_key": key,
                "changed_fields": ["candidate_added"],
                "before_state": {},
                "after_state": _compact_state(after_rec),
                "diff_rationale": f"Candidate {key} was added.",
            })
            continue
        if before_rec is not None and after_rec is None:
            changed_keys.append(key)
            candidate_diffs.append({
                "representative_candidate_key": key,
                "changed_fields": ["candidate_removed"],
                "before_state": _compact_state(before_rec),
                "after_state": {},
                "diff_rationale": f"Candidate {key} was removed.",
            })
            continue

        # Compare tracked fields.
        changed_fields: list[str] = []
        before_snapshot: dict[str, Any] = {}
        after_snapshot: dict[str, Any] = {}

        for field in _TRACKED_FIELDS:
            before_val = before_rec.get(field)
            after_val = after_rec.get(field)
            if before_val != after_val:
                changed_fields.append(field)
                field_change_counts[field] = field_change_counts.get(field, 0) + 1
                before_snapshot[field] = before_val
                after_snapshot[field] = after_val

        # Optionally check annotation changes.
        if config.include_annotation_changes_in_outcome_tracking:
            ann_fields = ["annotation_tags", "annotation_flags"]
            for field in ann_fields:
                before_val = before_rec.get(field)
                after_val = after_rec.get(field)
                if before_val != after_val:
                    changed_fields.append(field)
                    field_change_counts[field] = field_change_counts.get(field, 0) + 1
                    before_snapshot[field] = before_val
                    after_snapshot[field] = after_val

        if changed_fields:
            changed_keys.append(key)
            rationale_parts = [f"{len(changed_fields)} field(s) changed"]
            if "review_status" in changed_fields:
                rationale_parts.append(f"review_status: {before_snapshot.get('review_status')}→{after_snapshot.get('review_status')}")
            if "effective_selected_for_export" in changed_fields:
                rationale_parts.append(f"export: {before_snapshot.get('effective_selected_for_export')}→{after_snapshot.get('effective_selected_for_export')}")
            if "assigned_reviewer_id" in changed_fields:
                rationale_parts.append(f"assignment: {before_snapshot.get('assigned_reviewer_id')}→{after_snapshot.get('assigned_reviewer_id')}")
            candidate_diffs.append({
                "representative_candidate_key": key,
                "changed_fields": changed_fields,
                "before_state": before_snapshot,
                "after_state": after_snapshot,
                "diff_rationale": "; ".join(rationale_parts),
            })
        else:
            unchanged_keys.append(key)

    # Cap candidates.
    if config.max_review_state_diff_candidates > 0:
        candidate_diffs = candidate_diffs[:config.max_review_state_diff_candidates]
        changed_keys = changed_keys[:config.max_review_state_diff_candidates]

    total_field_changes = sum(field_change_counts.values())

    state_diff = {
        "changed_candidate_keys": sorted(changed_keys),
        "unchanged_candidate_keys": sorted(unchanged_keys),
        "field_change_counts": field_change_counts,
        "candidate_diffs": candidate_diffs,
        "summary_stats": {
            "total_candidates_compared": len(all_keys),
            "total_candidates_changed": len(changed_keys),
            "total_field_changes": total_field_changes,
        },
    }

    return {
        "state_diff": state_diff,
        "blockers": [],
        "summary_stats": state_diff["summary_stats"],
    }


def _compact_state(rec: dict[str, Any]) -> dict[str, Any]:
    """Extract compact state snapshot for diff comparison."""
    compact: dict[str, Any] = {}
    for field in _TRACKED_FIELDS:
        compact[field] = rec.get(field)
    # Add annotation fields.
    compact["annotation_tags"] = rec.get("annotation_tags")
    compact["annotation_flags"] = rec.get("annotation_flags")
    return compact
