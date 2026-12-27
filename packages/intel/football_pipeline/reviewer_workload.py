"""
Reviewer Workload Balancing — Batch 99

Deterministic workload scoring per reviewer from:
- review actions (ownership, review status, pins)
- review assignment summary (active/expired claims)
- review queue (material changes, new candidates, priority)
- reviewer inbox (badges, assignment state)

Not auto-reassignment. Not ML. Pure rule-based coordination.
"""
from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_reviewer_workload_summary(
    review_actions_summary: dict[str, Any],
    review_assignment_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    reviewer_inbox_summary: dict[str, Any],
    *,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Build per-reviewer workload summary with scores, bands, and rationale."""
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_workload_enabled:
        return {
            "reviewer_workloads": [],
            "blockers": [{"reason": "reviewer_workload_disabled"}],
            "summary_stats": {"total_reviewers": 0},
        }

    # Collect all reviewer IDs from actions and inbox.
    reviewer_ids: set[str] = set()
    for rec in review_actions_summary.get("all_review_actions", []):
        rid = rec.get("assigned_reviewer_id") or rec.get("last_reviewer_id")
        if rid:
            reviewer_ids.add(rid)
        # Also check inbox entries.
    for entry in reviewer_inbox_summary.get("full_worklist", []):
        rid = entry.get("assigned_reviewer_id")
        if rid:
            reviewer_ids.add(rid)

    # Build lookups.
    actions_by_reviewer: dict[str, list[dict[str, Any]]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        rid = rec.get("assigned_reviewer_id") or rec.get("last_reviewer_id")
        if rid:
            actions_by_reviewer.setdefault(rid, []).append(rec)

    inbox_by_key: dict[str, dict[str, Any]] = {}
    for entry in reviewer_inbox_summary.get("full_worklist", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            inbox_by_key[key] = entry

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    workloads: list[dict[str, Any]] = []

    for reviewer_id in sorted(reviewer_ids):
        owned_records = actions_by_reviewer.get(reviewer_id, [])

        total_claimed_active = 0
        total_claimed_expired = 0
        total_unreviewed_owned = 0
        total_reviewed_owned = 0
        total_pending_attention = 0
        total_selected_effective = 0
        total_excluded_effective = 0
        total_pinned = 0
        claimed_high_priority_count = 0
        claimed_low_priority_count = 0
        material_change_owned_count = 0
        new_candidate_owned_count = 0

        for rec in owned_records:
            key = str(rec.get("representative_candidate_key") or "")
            status = str(rec.get("review_status", "unreviewed"))
            assigned_status = str(rec.get("assignment_status", "unassigned"))
            # Check active/expired from assignment_status since assignment_is_active may not be set.
            is_active = assigned_status == "assigned_active"
            is_expired = assigned_status == "assigned_expired"

            if is_active:
                total_claimed_active += 1
            if is_expired:
                total_claimed_expired += 1
            if status == "unreviewed":
                total_unreviewed_owned += 1
                total_pending_attention += 1
            else:
                total_reviewed_owned += 1

            effective = bool(rec.get("effective_selected_for_export", False))
            if effective:
                total_selected_effective += 1
            else:
                total_excluded_effective += 1

            if rec.get("pinned"):
                total_pinned += 1
                total_pending_attention += 1

            # Check inbox entry for priority and queue info.
            inbox_entry = inbox_by_key.get(key, {})
            queue_entry = queue_by_key.get(key, {})

            priority = str(inbox_entry.get("review_priority", ""))
            if priority in ("my_claim_needs_review", "material_change", "new_candidate"):
                claimed_high_priority_count += 1
            if priority in ("confirmed", "rejected", "low_priority"):
                claimed_low_priority_count += 1

            if queue_entry.get("changed_since_last_run"):
                material_change_owned_count += 1
            if "newly_added_candidate" in queue_entry.get("delta_reasons", []):
                new_candidate_owned_count += 1

        # Compute workload score.
        score = 0
        score += total_claimed_active * 3
        score += total_pending_attention * 4
        score += claimed_high_priority_count * 5
        score += total_pinned * 2
        score += material_change_owned_count * 3
        score += new_candidate_owned_count * 2

        # Determine band.
        if score >= config.reviewer_workload_very_high_threshold:
            band = "very_high"
        elif score >= config.reviewer_workload_high_threshold:
            band = "high"
        elif score >= config.reviewer_workload_medium_threshold:
            band = "medium"
        elif score >= config.reviewer_workload_low_threshold:
            band = "low"
        else:
            band = "idle"

        # Build rationale.
        rationale_parts: list[str] = []
        if total_claimed_active > 0:
            rationale_parts.append(f"{total_claimed_active} active claims")
        if total_pending_attention > 0:
            rationale_parts.append(f"{total_pending_attention} pending attention")
        if claimed_high_priority_count > 0:
            rationale_parts.append(f"{claimed_high_priority_count} high-priority claimed")
        if total_pinned > 0:
            rationale_parts.append(f"{total_pinned} pinned items")
        if material_change_owned_count > 0:
            rationale_parts.append(f"{material_change_owned_count} material changes")
        if new_candidate_owned_count > 0:
            rationale_parts.append(f"{new_candidate_owned_count} new candidates")
        rationale = "; ".join(rationale_parts) if rationale_parts else "No workload signals."

        workload = {
            "reviewer_id": reviewer_id,
            "total_claimed_active": total_claimed_active,
            "total_claimed_expired": total_claimed_expired,
            "total_unreviewed_owned": total_unreviewed_owned,
            "total_reviewed_owned": total_reviewed_owned,
            "total_pending_attention": total_pending_attention,
            "total_selected_effective": total_selected_effective,
            "total_excluded_effective": total_excluded_effective,
            "total_pinned": total_pinned,
            "claimed_high_priority_count": claimed_high_priority_count,
            "claimed_low_priority_count": claimed_low_priority_count,
            "material_change_owned_count": material_change_owned_count,
            "new_candidate_owned_count": new_candidate_owned_count,
            "workload_score": score,
            "workload_band": band,
            "workload_rationale": rationale,
        }
        workloads.append(workload)

    # Sort deterministically: workload_score desc, reviewer_id asc.
    workloads.sort(key=lambda w: (-w["workload_score"], w["reviewer_id"]))

    total_reviewers = len(workloads)
    overloaded = sum(1 for w in workloads if w["workload_band"] in ("very_high", "high"))
    underloaded = sum(1 for w in workloads if w["workload_band"] in ("low", "idle"))

    return {
        "reviewer_workloads": workloads,
        "blockers": [],
        "summary_stats": {
            "total_reviewers": total_reviewers,
            "overloaded_reviewers": overloaded,
            "underloaded_reviewers": underloaded,
        },
    }
