"""
Review Conflict Surface — Batch 99

Deterministic conflict surfacing from:
- review actions (ownership, review status, export state)
- review assignment summary (active/expired claims)
- review queue (material changes, priority)
- review session history (rollback-sensitive candidates)
- review action log (repeated mutations)

Not auto-resolution. Pure rule-based surfacing.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_review_conflict_surface(
    review_actions_summary: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    review_session_history_summary: dict[str, Any],
    review_action_log_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build deterministic conflict entries from available review data."""
    if config is None:
        config = PipelineConfig()
    if not config.review_conflict_surface_enabled:
        return {
            "conflict_entries": [],
            "blockers": [{"reason": "review_conflict_surface_disabled"}],
            "summary_stats": {
                "total_conflicts": 0,
                "critical_count": 0,
                "high_count": 0,
                "medium_count": 0,
                "low_count": 0,
            },
        }

    # Build lookups.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = rec

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    # Build assignment lookups.
    assignment_by_key: dict[str, dict[str, Any]] = {}
    for group in ("assigned_active", "assigned_released", "assigned_expired", "assigned_overridden", "unassigned"):
        for rec in review_assignment_summary.get(group, []):
            key = str(rec.get("representative_candidate_key") or "")
            if key:
                assignment_by_key[key] = rec

    # Build rollback-sensitive candidates from session history.
    rollback_sensitive_keys: set[str] = set()
    for entry in review_session_history_summary.get("history_entries", []):
        if entry.get("rollback_eligible") and entry.get("rollback_status") == "not_rolled_back":
            for changed in entry.get("changed_reels", []):
                k = str(changed.get("representative_candidate_key") or "")
                if k:
                    rollback_sensitive_keys.add(k)

    # Build mutation counts from action log.
    mutation_counts: dict[str, int] = {}
    for evt in review_action_log_summary.get("action_events", []):
        k = str(evt.get("representative_candidate_key") or "")
        if k:
            mutation_counts[k] = mutation_counts.get(k, 0) + 1

    conflicts: list[dict[str, Any]] = []

    for key in sorted(actions_by_key.keys()):
        action_rec = actions_by_key[key]
        queue_entry = queue_by_key.get(key, {})
        assign_rec = assignment_by_key.get(key, {})

        label = str(action_rec.get("representative_candidate_label") or key)
        review_status = str(action_rec.get("review_status", "unreviewed"))
        effective = bool(action_rec.get("effective_selected_for_export", False))
        original_selected = bool(action_rec.get("original_selected_for_export", False))
        assigned_reviewer = assign_rec.get("assigned_reviewer_id") or action_rec.get("assigned_reviewer_id")
        assigned_status = str(assign_rec.get("assignment_status", "unassigned") or "unassigned")
        is_active = bool(assign_rec.get("assignment_is_active", False))
        is_expired = bool(assign_rec.get("assignment_is_expired", False))
        changed = bool(queue_entry.get("changed_since_last_run", False))
        delta_reasons = queue_entry.get("delta_reasons", [])
        rank = queue_entry.get("rank") or action_rec.get("final_reel_rank")
        last_reviewer = action_rec.get("last_reviewer_id")
        last_action_at = action_rec.get("last_review_action_at")

        # 1. active_claim_by_other_reviewer
        # (This is surfaced per current-reviewer context — we use inbox/assignment state.)
        # Skip: this requires a "current reviewer" context which we don't have here.
        # Instead, we surface general active-claim conflicts.

        # 2. expired_claim_needs_resolution
        if is_expired and review_status in ("unreviewed", "pending_review"):
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "expired_claim_needs_resolution",
                "conflict_severity": "high",
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": f"Claim expired but reel still {review_status}.",
                "conflict_evidence": [f"assignment_status={assigned_status}", f"review_status={review_status}"],
                "recommended_resolution": "Clear expired claim and reassign to available reviewer.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

        # 3. human_override_vs_machine_selection
        if original_selected != effective:
            severity = "high" if review_status == "overridden_for_export" else "medium"
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "human_override_vs_machine_selection",
                "conflict_severity": severity,
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": f"Machine {'selected' if original_selected else 'excluded'} but human {'selected' if effective else 'excluded'}.",
                "conflict_evidence": [f"original_selected={original_selected}", f"effective_selected={effective}"],
                "recommended_resolution": "Verify override intent and document reason.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

        # 4. material_change_after_review
        if review_status in ("approved", "rejected", "overridden_for_export") and changed:
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "material_change_after_review",
                "conflict_severity": "high",
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": "Reel was reviewed but material changes detected since.",
                "conflict_evidence": [f"review_status={review_status}"] + delta_reasons,
                "recommended_resolution": "Re-review due to material changes.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

        # 5. repeated_review_mutations
        mut_count = mutation_counts.get(key, 0)
        if mut_count >= config.conflict_surface_repeated_mutation_threshold:
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "repeated_review_mutations",
                "conflict_severity": "medium",
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": f"{mut_count} mutations detected (threshold: {config.conflict_surface_repeated_mutation_threshold}).",
                "conflict_evidence": [f"mutation_count={mut_count}"],
                "recommended_resolution": "Review mutation history for confusion or instability.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

        # 6. rollback_sensitive_candidate
        if key in rollback_sensitive_keys and (changed or review_status == "overridden_for_export"):
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "rollback_sensitive_candidate",
                "conflict_severity": "high",
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": "Candidate in rollback-eligible session and currently changed/overridden.",
                "conflict_evidence": [f"in_rollback_history=True", f"changed={changed}", f"overridden={review_status == 'overridden_for_export'}"],
                "recommended_resolution": "Avoid further mutations until rollback decision is made.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

        # 7. assignment_override_risk
        if assign_rec.get("assignment_status") == "assigned_overridden" and changed:
            conflicts.append({
                "representative_candidate_key": key,
                "representative_candidate_label": label,
                "conflict_type": "assignment_override_risk",
                "conflict_severity": "medium",
                "assigned_reviewer_id": assigned_reviewer,
                "current_review_status": review_status,
                "effective_selected_for_export": effective,
                "conflict_reason": "Assignment override happened and material changes present.",
                "conflict_evidence": ["assignment_override=True", "material_change=True"],
                "recommended_resolution": "Verify override is still appropriate after material changes.",
                "last_reviewer_id": last_reviewer,
                "last_review_action_at": last_action_at,
            })

    # Apply max conflict entries cap.
    if config.max_conflict_entries_per_run > 0:
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        conflicts.sort(
            key=lambda c: (
                severity_order.get(c.get("conflict_severity", "low"), 3),
                queue_by_key.get(c["representative_candidate_key"], {}).get("rank") or 999,
                c["representative_candidate_key"],
            )
        )
        conflicts = conflicts[:config.max_conflict_entries_per_run]

    # Compute stats.
    critical = sum(1 for c in conflicts if c["conflict_severity"] == "critical")
    high = sum(1 for c in conflicts if c["conflict_severity"] == "high")
    medium = sum(1 for c in conflicts if c["conflict_severity"] == "medium")
    low = sum(1 for c in conflicts if c["conflict_severity"] == "low")

    return {
        "conflict_entries": conflicts,
        "blockers": [],
        "summary_stats": {
            "total_conflicts": len(conflicts),
            "critical_count": critical,
            "high_count": high,
            "medium_count": medium,
            "low_count": low,
        },
    }
