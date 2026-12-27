"""
Reviewer Inbox, Saved Filters, and Personalized Review Worklists — Batch 96

Builds a reviewer-specific inbox/worklist layer on top of:
- review actions
- review queue
- reviewer assignment / soft-locks
- reviewer identity

Answers:
- What should this reviewer work on right now?
- Which reels are assigned to me?
- Which match my saved filters?
- Which are urgent, new, changed, expired, or blocked?

This is a data/backend worklist layer, not frontend UI.
"""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from typing import Any

from .config import PipelineConfig
from .review_assignment import evaluate_assignment_state


# --- Saved Filter Persistence ---


def load_review_saved_filters(path: str) -> dict[str, Any] | None:
    """Load existing saved filters from disk.

    Returns None if file does not exist or is invalid.
    """
    from pathlib import Path
    path = Path(path)
    if not path.exists():
        return None
    try:
        import json
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "filters" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def save_review_filter(
    existing_filters: dict[str, Any] | None,
    *,
    reviewer_id: str,
    filter_payload: dict[str, Any],
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Save or update one filter for a reviewer.

    If filter_payload contains filter_id and it already exists for this reviewer,
    update in place. Otherwise create new.

    If filter_payload has is_default=True, all other filters for same reviewer
    become False.

    Returns updated filter store.
    """
    if config is None:
        config = PipelineConfig()
    if not config.review_saved_filters_enabled:
        return {
            "filters": [],
            "summary_stats": {"total_filters": 0, "total_reviewers": 0},
            "blockers": [{"reason": "review_saved_filters_disabled"}],
        }

    # Initialize if needed.
    if existing_filters is None:
        store: dict[str, Any] = {"filters": [], "summary_stats": {"total_filters": 0, "total_reviewers": 0}}
    else:
        store = copy.deepcopy(existing_filters)

    now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    filter_id = filter_payload.get("filter_id") or f"flt_{uuid.uuid4().hex[:12]}"
    filter_name = str(filter_payload.get("filter_name") or "Untitled Filter")
    criteria = filter_payload.get("criteria", {})

    # Count existing filters for this reviewer.
    reviewer_filters = [f for f in store["filters"] if f.get("reviewer_id") == reviewer_id]

    # Check if updating existing.
    existing_idx = None
    for i, f in enumerate(store["filters"]):
        if f.get("filter_id") == filter_id and f.get("reviewer_id") == reviewer_id:
            existing_idx = i
            break

    if existing_idx is not None:
        # Update in place.
        old_default = store["filters"][existing_idx].get("is_default", False)
        new_default = bool(filter_payload.get("is_default", old_default))
        store["filters"][existing_idx].update({
            "filter_id": filter_id,
            "filter_name": filter_name,
            "reviewer_id": reviewer_id,
            "criteria": criteria,
            "is_default": new_default,
            "updated_at": now_ts,
        })
    else:
        # Enforce max filters per reviewer.
        if config.max_saved_filters_per_reviewer > 0 and len(reviewer_filters) >= config.max_saved_filters_per_reviewer:
            return {
                **store,
                "blockers": [{"reason": "max_saved_filters_per_reviewer_exceeded", "reviewer_id": reviewer_id}],
            }

        is_default = bool(filter_payload.get("is_default", False))
        new_filter = {
            "filter_id": filter_id,
            "filter_name": filter_name,
            "reviewer_id": reviewer_id,
            "criteria": criteria,
            "created_at": now_ts,
            "updated_at": now_ts,
            "is_default": is_default,
        }
        store["filters"].append(new_filter)

    # Enforce unique default per reviewer.
    new_default = None
    if existing_idx is not None:
        new_default = store["filters"][existing_idx].get("is_default", False)
    else:
        # Find the just-added filter.
        for f in reversed(store["filters"]):
            if f.get("filter_id") == filter_id and f.get("reviewer_id") == reviewer_id:
                new_default = f.get("is_default", False)
                break

    if new_default:
        for f in store["filters"]:
            if f.get("reviewer_id") == reviewer_id and f.get("filter_id") != filter_id:
                f["is_default"] = False

    # Update summary stats.
    all_reviewers = set(f.get("reviewer_id") for f in store["filters"])
    store["summary_stats"] = {
        "total_filters": len(store["filters"]),
        "total_reviewers": len(all_reviewers),
    }

    return store


def delete_review_filter(
    existing_filters: dict[str, Any] | None,
    *,
    reviewer_id: str,
    filter_id: str,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Delete one filter cleanly. Returns updated store."""
    if config is None:
        config = PipelineConfig()
    if existing_filters is None:
        return {
            "filters": [],
            "summary_stats": {"total_filters": 0, "total_reviewers": 0},
            "blockers": [{"reason": "no_existing_filters"}],
        }

    store = copy.deepcopy(existing_filters)
    original_count = len(store["filters"])
    store["filters"] = [
        f for f in store["filters"]
        if not (f.get("filter_id") == filter_id and f.get("reviewer_id") == reviewer_id)
    ]

    deleted = len(store["filters"]) < original_count

    all_reviewers = set(f.get("reviewer_id") for f in store["filters"])
    store["summary_stats"] = {
        "total_filters": len(store["filters"]),
        "total_reviewers": len(all_reviewers),
    }

    if not deleted:
        store["blockers"] = [{"reason": "filter_not_found", "filter_id": filter_id, "reviewer_id": reviewer_id}]

    return store


def get_reviewer_default_filter(
    saved_filters: dict[str, Any] | None,
    *,
    reviewer_id: str,
) -> dict[str, Any] | None:
    """Return the default filter for a reviewer, or None."""
    if saved_filters is None:
        return None
    for f in saved_filters.get("filters", []):
        if f.get("reviewer_id") == reviewer_id and f.get("is_default", False):
            return f
    return None


def get_reviewer_filter_by_id(
    saved_filters: dict[str, Any] | None,
    *,
    reviewer_id: str,
    filter_id: str,
) -> dict[str, Any] | None:
    """Return a specific filter by ID for a reviewer."""
    if saved_filters is None:
        return None
    for f in saved_filters.get("filters", []):
        if f.get("filter_id") == filter_id and f.get("reviewer_id") == reviewer_id:
            return f
    return None


# --- Filter Application ---


def apply_review_filter(
    worklist: list[dict[str, Any]],
    criteria: dict[str, Any],
) -> list[dict[str, Any]]:
    """Apply filter criteria to a worklist, returning matching entries.

    Supported criteria:
    - review_status_in: list of statuses
    - selected_for_export: bool
    - effective_selected_for_export: bool
    - review_priority_in: list of priorities
    - queue_priority_in: list of queue priorities
    - assigned_to_me_only: bool
    - unassigned_only: bool
    - expired_claims_only: bool
    - changed_since_last_run: bool
    - has_badges_any: list of badge strings
    - min_confidence: float
    - max_confidence: float
    - min_rank: int
    - max_rank: int
    """
    results = list(worklist)

    # review_status_in
    status_filter = criteria.get("review_status_in")
    if status_filter:
        statuses = set(str(s) for s in status_filter)
        results = [e for e in results if str(e.get("review_status", "")) in statuses]

    # selected_for_export
    sfe = criteria.get("selected_for_export")
    if sfe is not None:
        results = [e for e in results if bool(e.get("selected_for_export", False)) == bool(sfe)]

    # effective_selected_for_export
    esfe = criteria.get("effective_selected_for_export")
    if esfe is not None:
        results = [e for e in results if bool(e.get("effective_selected_for_export", False)) == bool(esfe)]

    # review_priority_in
    rpi = criteria.get("review_priority_in")
    if rpi:
        priorities = set(str(p) for p in rpi)
        results = [e for e in results if str(e.get("review_priority", "")) in priorities]

    # queue_priority_in
    qpi = criteria.get("queue_priority_in")
    if qpi:
        q_priorities = set(str(p) for p in qpi)
        results = [e for e in results if str(e.get("queue_priority", "")) in q_priorities]

    # assigned_to_me_only
    if criteria.get("assigned_to_me_only"):
        results = [e for e in results if e.get("assignment_owned_by_current_reviewer") is True]

    # unassigned_only
    if criteria.get("unassigned_only"):
        results = [e for e in results if e.get("assigned_reviewer_id") is None]

    # expired_claims_only
    if criteria.get("expired_claims_only"):
        results = [e for e in results if e.get("assignment_is_expired") is True]

    # changed_since_last_run
    if criteria.get("changed_since_last_run"):
        results = [e for e in results if e.get("changed_since_last_run") is True]

    # has_badges_any
    badges = criteria.get("has_badges_any")
    if badges:
        badge_set = set(str(b) for b in badges)
        results = [e for e in results if badge_set & set(str(b) for b in e.get("review_badges", []))]

    # min_confidence
    min_conf = criteria.get("min_confidence")
    if min_conf is not None:
        results = [e for e in results if float(e.get("refined_candidate_confidence", 0.0) or 0.0) >= float(min_conf)]

    # max_confidence
    max_conf = criteria.get("max_confidence")
    if max_conf is not None:
        results = [e for e in results if float(e.get("refined_candidate_confidence", 0.0) or 0.0) <= float(max_conf)]

    # min_rank
    min_rank = criteria.get("min_rank")
    if min_rank is not None:
        rank_val = e_rank if (e_rank := e.get("final_reel_rank")) is not None else 999
        results = [e for e in results if (e_rank if (e_rank := e.get("final_reel_rank")) is not None else 999) >= int(min_rank)]

    # max_rank
    max_rank = criteria.get("max_rank")
    if max_rank is not None:
        results = [e for e in results if (e.get("final_reel_rank") or 999) <= int(max_rank)]

    return results


# --- Worklist Building ---


def _compute_review_badges(entry: dict[str, Any]) -> list[str]:
    """Compute compact badge list for a worklist entry."""
    badges: list[str] = []
    review_status = str(entry.get("review_status", "unreviewed"))
    if review_status == "approved":
        badges.append("approved")
    elif review_status == "rejected":
        badges.append("rejected")
    elif review_status == "overridden_for_export":
        badges.append("overridden")
    else:
        badges.append("unreviewed")

    if entry.get("pinned"):
        badges.append("pinned")
    if entry.get("changed_since_last_run"):
        badges.append("changed")
    if entry.get("assignment_is_expired"):
        badges.append("expired_claim")
    if entry.get("assignment_owned_by_current_reviewer") is True:
        badges.append("claimed_by_me")
    if entry.get("assigned_reviewer_id") and entry.get("assignment_owned_by_current_reviewer") is False:
        badges.append("claimed_by_other")
    if entry.get("effective_selected_for_export"):
        badges.append("selected_for_export")

    conf = float(entry.get("refined_candidate_confidence", 0.0) or 0.0)
    if conf >= 0.80:
        badges.append("high_confidence")
    elif conf < 0.40:
        badges.append("low_confidence")

    return badges


def _determine_review_priority(entry: dict[str, Any]) -> str:
    """Determine review priority for worklist ordering."""
    review_status = str(entry.get("review_status", "unreviewed"))
    queue_priority = str(entry.get("queue_priority", ""))
    owned = entry.get("assignment_owned_by_current_reviewer")
    is_expired = entry.get("assignment_is_expired")

    if owned is True:
        if review_status == "unreviewed":
            return "my_claim_needs_review"
        return "my_claim_reviewed"

    if is_expired:
        return "expired_claim_available"

    if review_status == "unreviewed":
        if queue_priority in ("newly_added",):
            return "new_candidate"
        if queue_priority in ("material_change",):
            return "material_change"
        return "unassigned_needs_review"

    if review_status == "overridden_for_export":
        return "overridden_verify"

    if review_status == "approved":
        return "confirmed"

    if review_status == "rejected":
        return "rejected"

    return "low_priority"


def _review_priority_order(priority: str) -> int:
    """Lower number = higher priority."""
    order = {
        "my_claim_needs_review": 0,
        "material_change": 1,
        "new_candidate": 2,
        "unassigned_needs_review": 3,
        "expired_claim_available": 4,
        "overridden_verify": 5,
        "my_claim_reviewed": 6,
        "confirmed": 7,
        "rejected": 8,
        "low_priority": 9,
    }
    return order.get(priority, 99)


def _build_worklist_entry(
    record: dict[str, Any],
    surface_entry: dict[str, Any],
    queue_entry: dict[str, Any],
    assign_state: dict[str, Any],
    reviewer_id: str,
) -> dict[str, Any]:
    """Build one compact inbox entry."""
    review_priority = _determine_review_priority({
        **record,
        "queue_priority": queue_entry.get("queue_priority", ""),
        **assign_state,
    })
    badges = _compute_review_badges({
        **record,
        **assign_state,
    })

    return {
        "representative_candidate_key": str(record.get("representative_candidate_key") or ""),
        "representative_candidate_label": str(record.get("representative_candidate_label") or ""),
        "review_status": str(record.get("review_status", "unreviewed")),
        "selected_for_export": bool(record.get("original_selected_for_export", False)),
        "effective_selected_for_export": bool(record.get("effective_selected_for_export", False)),
        "final_reel_rank": record.get("final_reel_rank"),
        "final_reel_score": record.get("final_reel_score"),
        "refined_candidate_confidence": float(record.get("refined_candidate_confidence", 0.0) or 0.0),
        "review_priority": review_priority,
        "queue_priority": queue_entry.get("queue_priority", "review_needed"),
        "review_badges": badges,
        "assigned_reviewer_id": assign_state.get("assigned_reviewer_id"),
        "assignment_status": assign_state.get("assignment_status", "unassigned"),
        "assignment_is_active": assign_state.get("assignment_is_active", False),
        "assignment_is_expired": assign_state.get("assignment_is_expired", False),
        "assignment_owned_by_current_reviewer": assign_state.get("assignment_owned_by_current_reviewer"),
        "changed_since_last_run": queue_entry.get("changed_since_last_run", False),
        "delta_reasons": queue_entry.get("delta_reasons", []),
        "presented_reel_path": surface_entry.get("presented_reel_path"),
        "final_export_path": surface_entry.get("final_export_path"),
        "concise_decision_rationale": surface_entry.get("concise_decision_rationale", ""),
        "last_reviewer_id": record.get("last_reviewer_id"),
        "last_review_action_at": record.get("last_review_action_at"),
        "last_touched_by_current_reviewer": record.get("last_reviewer_id") == reviewer_id,
    }


def bucket_reviewer_worklist(
    entries: list[dict[str, Any]],
    reviewer_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """Group worklist entries into deterministic inbox buckets.

    Buckets:
    - claimed_by_me
    - unclaimed_needing_review
    - expired_claims_available
    - assigned_to_others
    - material_changes
    - new_candidates
    - confirmed_by_me
    - rejected_by_me
    - overridden_by_me
    - stable_low_priority
    """
    buckets: dict[str, list[dict[str, Any]]] = {
        "claimed_by_me": [],
        "unclaimed_needing_review": [],
        "expired_claims_available": [],
        "assigned_to_others": [],
        "material_changes": [],
        "new_candidates": [],
        "confirmed_by_me": [],
        "rejected_by_me": [],
        "overridden_by_me": [],
        "stable_low_priority": [],
    }

    for entry in entries:
        owned = entry.get("assignment_owned_by_current_reviewer")
        is_expired = entry.get("assignment_is_expired")
        review_status = str(entry.get("review_status", "unreviewed"))
        changed = entry.get("changed_since_last_run", False)
        delta_reasons = entry.get("delta_reasons", [])
        last_touched = entry.get("last_touched_by_current_reviewer", False)
        is_new = "newly_added_candidate" in delta_reasons

        # claimed_by_me: active claim owned by current reviewer
        if owned is True and entry.get("assignment_is_active"):
            buckets["claimed_by_me"].append(entry)
            continue

        # expired_claims_available
        if is_expired:
            buckets["expired_claims_available"].append(entry)
            continue

        # assigned_to_others
        if owned is False and entry.get("assignment_is_active"):
            buckets["assigned_to_others"].append(entry)
            continue

        # material_changes
        if changed and delta_reasons:
            buckets["material_changes"].append(entry)
            continue

        # new_candidates
        if is_new:
            buckets["new_candidates"].append(entry)
            continue

        # confirmed_by_me
        if review_status == "approved" and last_touched:
            buckets["confirmed_by_me"].append(entry)
            continue

        # rejected_by_me
        if review_status == "rejected" and last_touched:
            buckets["rejected_by_me"].append(entry)
            continue

        # overridden_by_me
        if review_status == "overridden_for_export" and last_touched:
            buckets["overridden_by_me"].append(entry)
            continue

        # unclaimed_needing_review
        if review_status == "unreviewed" and owned is None:
            buckets["unclaimed_needing_review"].append(entry)
            continue

        # stable_low_priority: everything else
        buckets["stable_low_priority"].append(entry)

    return buckets


def compute_reviewer_inbox_stats(
    entries: list[dict[str, Any]],
    buckets: dict[str, list[dict[str, Any]]],
    reviewer_id: str,
) -> dict[str, Any]:
    """Compute summary stats for a reviewer inbox."""
    total_visible = len(entries)
    total_selected = sum(1 for e in entries if e.get("effective_selected_for_export"))
    total_excluded = sum(1 for e in entries if not e.get("effective_selected_for_export"))

    return {
        "total_visible": total_visible,
        "total_claimed_by_me": len(buckets.get("claimed_by_me", [])),
        "total_unclaimed_needing_review": len(buckets.get("unclaimed_needing_review", [])),
        "total_expired_claims_available": len(buckets.get("expired_claims_available", [])),
        "total_assigned_to_others": len(buckets.get("assigned_to_others", [])),
        "total_new_candidates": len(buckets.get("new_candidates", [])),
        "total_material_changes": len(buckets.get("material_changes", [])),
        "total_confirmed_by_me": len(buckets.get("confirmed_by_me", [])),
        "total_rejected_by_me": len(buckets.get("rejected_by_me", [])),
        "total_overridden_by_me": len(buckets.get("overridden_by_me", [])),
        "total_selected_effective": total_selected,
        "total_excluded_effective": total_excluded,
    }


def build_reviewer_inbox(
    surface: dict[str, Any],
    actions: dict[str, Any],
    assignment_summary: dict[str, Any],
    queue_summary: dict[str, Any],
    *,
    reviewer_id: str,
    saved_filters: dict[str, Any] | None = None,
    config: PipelineConfig | None = None,
    now_value: str | None = None,
) -> dict[str, Any]:
    """Build a complete reviewer inbox with full and filtered worklists.

    Returns dict with:
        reviewer_id
        default_filter_id
        full_worklist
        filtered_worklist
        bucketed_summary
        saved_filters
        summary_stats
        blockers
    """
    if config is None:
        config = PipelineConfig()
    if not config.reviewer_inbox_enabled:
        return {
            "reviewer_id": reviewer_id,
            "default_filter_id": None,
            "full_worklist": [],
            "filtered_worklist": [],
            "bucketed_summary": {},
            "saved_filters": saved_filters,
            "summary_stats": {"total_visible": 0},
            "blockers": [{"reason": "reviewer_inbox_disabled"}],
        }

    # Build surface/queue lookups.
    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    # Build full worklist entries.
    records = actions.get("all_review_actions", [])
    raw_entries: list[dict[str, Any]] = []

    for record in records:
        key = str(record.get("representative_candidate_key") or "")
        if not key:
            continue

        surface_entry = surface_by_key.get(key, {})
        queue_entry = queue_by_key.get(key, {})
        assign_state = evaluate_assignment_state(record, reviewer_id=reviewer_id, now_value=now_value, config=config)

        entry = _build_worklist_entry(record, surface_entry, queue_entry, assign_state, reviewer_id)
        raw_entries.append(entry)

    # Sort deterministically by review_priority, then rank, then key.
    raw_entries.sort(
        key=lambda e: (
            _review_priority_order(e.get("review_priority", "")),
            e.get("final_reel_rank") or 999,
            str(e.get("representative_candidate_key")),
        )
    )

    # Apply max entries if configured.
    if config.max_reviewer_inbox_entries > 0:
        raw_entries = raw_entries[:config.max_reviewer_inbox_entries]

    full_worklist = raw_entries

    # Bucket the full worklist.
    buckets = bucket_reviewer_worklist(full_worklist, reviewer_id)

    # Compute stats.
    stats = compute_reviewer_inbox_stats(full_worklist, buckets, reviewer_id)

    # Determine filtered worklist.
    default_filter = get_reviewer_default_filter(saved_filters, reviewer_id=reviewer_id)
    default_filter_id = default_filter.get("filter_id") if default_filter else None
    filtered_worklist = _build_filtered_worklist(
        full_worklist, buckets, saved_filters, reviewer_id, config,
    )

    return {
        "reviewer_id": reviewer_id,
        "default_filter_id": default_filter_id,
        "full_worklist": full_worklist,
        "filtered_worklist": filtered_worklist,
        "bucketed_summary": buckets,
        "saved_filters": saved_filters,
        "summary_stats": stats,
        "blockers": [],
    }


def _build_filtered_worklist(
    full_worklist: list[dict[str, Any]],
    buckets: dict[str, list[dict[str, Any]]],
    saved_filters: dict[str, Any] | None,
    reviewer_id: str,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Build filtered worklist using default filter or built-in defaults."""
    default_filter = get_reviewer_default_filter(saved_filters, reviewer_id=reviewer_id)

    if default_filter:
        criteria = default_filter.get("criteria", {})
        return apply_review_filter(full_worklist, criteria)

    # Built-in default: claimed_by_me first, then unclaimed, then expired.
    # Hide assigned_to_others unless config says otherwise.
    hide_others = config.reviewer_inbox_hide_assigned_to_others_by_default

    filtered: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add(bucket_entries: list[dict[str, Any]]) -> None:
        for e in bucket_entries:
            key = e.get("representative_candidate_key", "")
            if key not in seen_keys:
                filtered.append(e)
                seen_keys.add(key)

    # claimed_by_me first
    _add(buckets.get("claimed_by_me", []))

    # unclaimed_needing_review
    _add(buckets.get("unclaimed_needing_review", []))

    # expired_claims_available
    _add(buckets.get("expired_claims_available", []))

    # material_changes
    if config.reviewer_inbox_default_include_material_changes:
        _add(buckets.get("material_changes", []))

    # new_candidates
    if config.reviewer_inbox_default_include_new_candidates:
        _add(buckets.get("new_candidates", []))

    # stable_low_priority (confirmed/rejected)
    _add(buckets.get("confirmed_by_me", []))
    _add(buckets.get("rejected_by_me", []))
    _add(buckets.get("overridden_by_me", []))

    # assigned_to_others last (or hidden)
    if not hide_others:
        _add(buckets.get("assigned_to_others", []))

    # stable_low_priority remainder
    _add(buckets.get("stable_low_priority", []))

    return filtered
