"""
Review Outcome Tracking — Batch 107

Produces one compact "what happened" artifact after execution or rollback.
Reads before/after states, compares them, classifies the outcome.
Does NOT mutate anything.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_outcome_tracking_summary(
    *,
    execution_summary: dict[str, Any] | None = None,
    rollback_summary: dict[str, Any] | None = None,
    before_review_actions_summary: dict[str, Any] | None = None,
    after_review_actions_summary: dict[str, Any] | None = None,
    before_reviewed_export_summary: dict[str, Any] | None = None,
    after_reviewed_export_summary: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Produce one compact outcome tracking summary after execution or rollback."""
    if config is None:
        config = PipelineConfig()
    if not config.review_outcome_tracking_enabled:
        return {
            "outcome_tracking": None,
            "blockers": [{"reason": "review_outcome_tracking_disabled"}],
            "summary_stats": {},
        }

    # Determine operation type.
    if execution_summary and execution_summary.get("receipt_execution_result"):
        operation_type = "receipt_execution"
        receipt_result = execution_summary.get("receipt_execution_result", {})
        receipt_id = receipt_result.get("source_execution_receipt_id")
        rollback_id = None
    elif rollback_summary and rollback_summary.get("rollback_execution_result"):
        operation_type = "receipt_rollback"
        rollback_result = rollback_summary.get("rollback_execution_result", {})
        receipt_id = rollback_result.get("source_execution_receipt_id")
        rollback_id = rollback_result.get("rollback_execution_id")
    else:
        operation_type = "no_op"
        receipt_id = None
        rollback_id = None

    if operation_type == "no_op":
        return {
            "outcome_tracking": {
                "operation_type": "no_op",
                "source_execution_receipt_id": None,
                "source_rollback_execution_id": None,
                "review_state_diff": {},
                "export_state_diff": {},
                "net_effect_summary": {
                    "effective_selected_added": 0,
                    "effective_selected_removed": 0,
                    "review_status_changed": 0,
                    "assignments_changed": 0,
                    "annotations_changed": 0,
                    "export_membership_changed": 0,
                },
                "outcome_classification": "no_effect",
                "outcome_rationale": "No operation executed.",
                "reviewed_export_size_before": 0,
                "reviewed_export_size_after": 0,
            },
            "blockers": [],
            "summary_stats": {},
        }

    # Build state diff if before/after available.
    review_state_diff = {}
    if before_review_actions_summary and after_review_actions_summary:
        from .review_state_diff import build_review_state_diff
        diff_result = build_review_state_diff(before_review_actions_summary, after_review_actions_summary, config=config)
        review_state_diff = diff_result.get("state_diff", {})

    # Build export diff.
    export_state_diff = {}
    export_added: list[str] = []
    export_removed: list[str] = []
    if config.include_export_membership_changes_in_outcome_tracking and before_reviewed_export_summary and after_reviewed_export_summary:
        before_selected = set()
        for rec in before_reviewed_export_summary.get("selected_reels", []):
            key = str(rec.get("representative_candidate_key") or "")
            if key:
                before_selected.add(key)
        after_selected = set()
        for rec in after_reviewed_export_summary.get("selected_reels", []):
            key = str(rec.get("representative_candidate_key") or "")
            if key:
                after_selected.add(key)
        export_added = sorted(after_selected - before_selected)
        export_removed = sorted(before_selected - after_selected)
        export_state_diff = {
            "reels_added_to_export": export_added,
            "reels_removed_from_export": export_removed,
            "reels_unchanged_in_export": sorted(before_selected & after_selected),
        }

    # Compute net effect summary.
    effective_selected_added = 0
    effective_selected_removed = 0
    review_status_changed = 0
    assignments_changed = 0
    annotations_changed = 0

    if review_state_diff:
        field_counts = review_state_diff.get("field_change_counts", {})
        effective_selected_added = field_counts.get("effective_selected_for_export", 0)
        # Count False→True as added, True→False as removed.
        added_count = 0
        removed_count = 0
        for cd in review_state_diff.get("candidate_diffs", []):
            if "effective_selected_for_export" in cd.get("changed_fields", []):
                before_val = cd.get("before_state", {}).get("effective_selected_for_export", False)
                after_val = cd.get("after_state", {}).get("effective_selected_for_export", False)
                if not before_val and after_val:
                    added_count += 1
                elif before_val and not after_val:
                    removed_count += 1
        effective_selected_added = added_count
        effective_selected_removed = removed_count
        review_status_changed = field_counts.get("review_status", 0)
        if config.include_assignment_changes_in_outcome_tracking:
            assignments_changed = field_counts.get("assigned_reviewer_id", 0) + field_counts.get("assignment_status", 0)
        if config.include_annotation_changes_in_outcome_tracking:
            annotations_changed = field_counts.get("annotation_tags", 0) + field_counts.get("annotation_flags", 0)

    export_membership_changed = len(export_added) + len(export_removed)

    # Determine outcome classification.
    if operation_type == "receipt_rollback" and review_status_changed > 0:
        outcome_classification = "rollback_restoration"
    elif export_membership_changed > 0:
        outcome_classification = "material_export_change"
    elif review_status_changed > 0:
        outcome_classification = "review_state_change_only"
    elif assignments_changed > 0 and config.include_assignment_changes_in_outcome_tracking:
        outcome_classification = "assignment_only_change"
    elif annotations_changed > 0 and config.include_annotation_changes_in_outcome_tracking:
        outcome_classification = "annotation_only_change"
    else:
        outcome_classification = "no_effect"

    # Build rationale.
    rationale_parts: list[str] = []
    if operation_type == "receipt_execution":
        rationale_parts.append("Execution")
    elif operation_type == "receipt_rollback":
        rationale_parts.append("Rollback")
    else:
        rationale_parts.append("No operation")

    if review_status_changed > 0:
        rationale_parts.append(f"changed {review_status_changed} review records")
    if effective_selected_added > 0:
        rationale_parts.append(f"added {effective_selected_added} reel(s) to reviewed export")
    if effective_selected_removed > 0:
        rationale_parts.append(f"removed {effective_selected_removed} reel(s) from reviewed export")
    if assignments_changed > 0:
        rationale_parts.append(f"changed {assignments_changed} assignment metadata")
    if annotations_changed > 0:
        rationale_parts.append(f"changed {annotations_changed} annotation metadata")
    if not rationale_parts or len(rationale_parts) == 1:
        rationale_parts.append("no tracked state changed")

    # Export sizes.
    export_size_before = len(before_reviewed_export_summary.get("selected_reels", [])) if before_reviewed_export_summary else 0
    export_size_after = len(after_reviewed_export_summary.get("selected_reels", [])) if after_reviewed_export_summary else 0

    outcome_tracking = {
        "operation_type": operation_type,
        "source_execution_receipt_id": receipt_id,
        "source_rollback_execution_id": rollback_id,
        "review_state_diff": review_state_diff,
        "export_state_diff": export_state_diff,
        "net_effect_summary": {
            "effective_selected_added": effective_selected_added,
            "effective_selected_removed": effective_selected_removed,
            "review_status_changed": review_status_changed,
            "assignments_changed": assignments_changed,
            "annotations_changed": annotations_changed,
            "export_membership_changed": export_membership_changed,
        },
        "outcome_classification": outcome_classification,
        "outcome_rationale": "; ".join(rationale_parts) + ".",
        "reviewed_export_size_before": export_size_before,
        "reviewed_export_size_after": export_size_after,
    }

    return {
        "outcome_tracking": outcome_tracking,
        "blockers": [],
        "summary_stats": {
            "operation_type": operation_type,
            "outcome_classification": outcome_classification,
        },
    }
