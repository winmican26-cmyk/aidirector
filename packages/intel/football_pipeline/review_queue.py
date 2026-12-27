"""
Review Queue Prioritization and Delta Surface — Batch 90
Reviewer Assignment, Ownership Claims, and Soft-Lock Workflow — Batch 95

Builds a review queue that tells the reviewer:
1. What needs attention first (pending review items)
2. What changed since the last run (new candidates, material changes)
3. Which reels are already reviewed and stable (sink lower in priority)
4. Assignment/ownership state for each reel

This does NOT change scoring, ranking, or export logic.
It organizes existing review state into an efficient attention queue.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .review_assignment import evaluate_assignment_state


# Queue priority levels (lower number = higher attention needed)
QUEUE_PRIORITY_REVIEW_NEEDED = "review_needed"         # Pending review
QUEUE_PRIORITY_NEWLY_ADDED = "newly_added"              # New candidate, needs review
QUEUE_PRIORITY_MATERIAL_CHANGE = "material_change"      # Machine decision changed materially
QUEUE_PRIORITY_REVIEW_OVERRIDDEN = "review_overridden"  # Human override applied — worth verifying
QUEUE_PRIORITY_REVIEW_CONFIRMED = "review_confirmed"    # Human approved — stable
QUEUE_PRIORITY_REVIEW_REJECTED = "review_rejected"      # Human rejected — stable

# Assignment-aware priority levels (Batch 95)
QUEUE_PRIORITY_CLAIMED_BY_ME = "claimed_by_me_review_needed"
QUEUE_PRIORITY_CLAIMED_BY_OTHER = "claimed_by_other_reviewer"
QUEUE_PRIORITY_EXPIRED_CLAIM = "expired_claim_review_needed"


def load_previous_review_state(path: str | Path) -> dict[str, Any] | None:
    """Load previous review state for delta comparison.

    Looks for review_actions_summary.json from a prior run.
    Returns None if not found or invalid.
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


def compute_review_deltas(
    previous_state: dict[str, Any] | None,
    current_surface: dict[str, Any],
    current_review_actions: dict[str, Any],
) -> dict[str, Any]:
    """Compute deltas between previous and current review state.

    Returns delta information including:
    - new candidates added
    - candidates removed
    - material machine decision changes
    - material confidence changes
    - material rank changes
    """
    previous_by_key: dict[str, dict[str, Any]] = {}
    if previous_state:
        for record in previous_state.get("all_review_actions", []):
            key = str(record.get("representative_candidate_key") or "")
            if key:
                previous_by_key[key] = record

    current_by_key: dict[str, dict[str, Any]] = {}
    for record in current_review_actions.get("all_review_actions", []):
        key = str(record.get("representative_candidate_key") or "")
        if key:
            current_by_key[key] = record

    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in current_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    new_candidates: list[str] = []
    removed_candidates: list[str] = []
    material_changes: dict[str, list[str]] = {}

    # Detect new candidates.
    for key in current_by_key:
        if key not in previous_by_key:
            new_candidates.append(key)

    # Detect removed candidates.
    for key in previous_by_key:
        if key not in current_by_key:
            removed_candidates.append(key)

    # Detect material changes in existing candidates.
    for key in current_by_key:
        if key not in previous_by_key:
            continue

        prev = previous_by_key[key]
        curr = current_by_key[key]
        surface = surface_by_key.get(key, {})
        reasons: list[str] = []

        # Check if machine decision changed (original_selected_for_export).
        prev_orig = bool(prev.get("original_selected_for_export", False))
        curr_orig = bool(curr.get("original_selected_for_export", False))
        if prev_orig != curr_orig:
            reasons.append("machine_decision_changed")

        # Check material confidence change (>0.10 difference).
        prev_conf = float(prev.get("refined_candidate_confidence", surface.get("refined_candidate_confidence", 0.0)) or 0.0)
        curr_conf = float(curr.get("refined_candidate_confidence", surface.get("refined_candidate_confidence", 0.0)) or 0.0)
        if abs(curr_conf - prev_conf) >= 0.10:
            reasons.append("confidence_changed_materially")

        # Check material rank change.
        prev_rank = prev.get("final_reel_rank")
        curr_rank = curr.get("final_reel_rank") or surface.get("final_reel_rank")
        if prev_rank is not None and curr_rank is not None:
            if abs(int(curr_rank) - int(prev_rank)) >= 2:
                reasons.append("rank_changed_materially")

        if reasons:
            material_changes[key] = reasons

    return {
        "new_candidates": sorted(new_candidates),
        "removed_candidates": sorted(removed_candidates),
        "material_changes": material_changes,
    }


def build_review_queue(
    review_surface: dict[str, Any],
    review_actions: dict[str, Any],
    previous_state: dict[str, Any] | None = None,
    reviewed_export: dict[str, Any] | None = None,
    *,
    reviewer_id: str | None = None,
    config: Any = None,
) -> dict[str, Any]:
    """Build a prioritized review queue from current state and optional previous state.

    Each queue entry includes:
    - representative_candidate_key
    - representative_candidate_label
    - review_state (from review_status)
    - queue_priority (deterministic priority level)
    - changed_since_last_run (bool)
    - delta_reasons (list of change types)
    - selected_for_export (original machine decision)
    - effective_selected_for_export (after review)
    - confidence (refined candidate confidence)
    - rank (final reel rank)
    - rationale (concise decision rationale)
    - Assignment metadata (Batch 95):
      - assigned_reviewer_id
      - assignment_status
      - assignment_claimed_at
      - assignment_expires_at
      - assignment_is_active
      - assignment_is_expired
      - assignment_owned_by_current_reviewer
      - assignment_note
    """
    if config is None:
        from .config import PipelineConfig
        config = PipelineConfig()

    # Compute deltas if previous state available.
    deltas = compute_review_deltas(previous_state, review_surface, review_actions)
    material_changes = deltas.get("material_changes", {})
    new_candidates = set(deltas.get("new_candidates", []))

    # Build surface lookup.
    surface_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_surface.get("all_review_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            surface_by_key[key] = entry

    reviewer = reviewer_id or config.default_reviewer_id

    queue_entries: list[dict[str, Any]] = []

    for record in review_actions.get("all_review_actions", []):
        key = str(record.get("representative_candidate_key") or "")
        if not key:
            continue

        surface = surface_by_key.get(key, {})
        review_status = str(record.get("review_status", "unreviewed"))
        original_selected = bool(record.get("original_selected_for_export", False))
        effective_selected = bool(record.get("effective_selected_for_export", False))
        confidence = float(record.get("refined_candidate_confidence", surface.get("refined_candidate_confidence", 0.0)) or 0.0)
        rank = record.get("final_reel_rank") or surface.get("final_reel_rank")
        rationale = surface.get("concise_decision_rationale", "")
        label = str(record.get("representative_candidate_label") or surface.get("representative_candidate_label") or key)

        # Determine delta info for this candidate.
        changed_since_last = key in material_changes or key in new_candidates
        delta_reasons = list(material_changes.get(key, []))
        if key in new_candidates:
            delta_reasons.append("newly_added_candidate")

        # Evaluate assignment state (Batch 95).
        assign_state = evaluate_assignment_state(record, reviewer_id=reviewer, now_value=None, config=config)

        # Determine queue priority with assignment awareness.
        queue_priority = _determine_queue_priority(
            review_status=review_status,
            changed_since_last=changed_since_last,
            is_new_candidate=key in new_candidates,
            assignment_state=assign_state,
            reviewer_id=reviewer,
            config=config,
        )

        entry = {
            "representative_candidate_key": key,
            "representative_candidate_label": label,
            "review_state": review_status,
            "queue_priority": queue_priority,
            "changed_since_last_run": changed_since_last,
            "delta_reasons": delta_reasons,
            "selected_for_export": original_selected,
            "effective_selected_for_export": effective_selected,
            "confidence": round(confidence, 4),
            "rank": rank,
            "rationale": rationale,
            "review_revision": record.get("review_revision"),
            "review_state_hash": record.get("review_state_hash"),
            # Assignment metadata (Batch 95)
            "assigned_reviewer_id": assign_state.get("assigned_reviewer_id"),
            "assignment_status": assign_state.get("assignment_status"),
            "assignment_claimed_at": record.get("assignment_claimed_at"),
            "assignment_expires_at": assign_state.get("assignment_expires_at"),
            "assignment_is_active": assign_state.get("assignment_is_active", False),
            "assignment_is_expired": assign_state.get("assignment_is_expired", False),
            "assignment_owned_by_current_reviewer": assign_state.get("assignment_owned_by_current_reviewer"),
            "assignment_note": record.get("assignment_note"),
        }
        queue_entries.append(entry)

    # Sort deterministically by queue priority, then rank, then key.
    priority_order = {
        QUEUE_PRIORITY_CLAIMED_BY_ME: 0,
        QUEUE_PRIORITY_REVIEW_NEEDED: 1,
        QUEUE_PRIORITY_NEWLY_ADDED: 2,
        QUEUE_PRIORITY_EXPIRED_CLAIM: 3,
        QUEUE_PRIORITY_MATERIAL_CHANGE: 4,
        QUEUE_PRIORITY_CLAIMED_BY_OTHER: 5,
        QUEUE_PRIORITY_REVIEW_OVERRIDDEN: 6,
        QUEUE_PRIORITY_REVIEW_CONFIRMED: 7,
        QUEUE_PRIORITY_REVIEW_REJECTED: 8,
    }

    queue_entries.sort(
        key=lambda e: (
            priority_order.get(e["queue_priority"], 99),
            e["rank"] or 999,
            str(e["representative_candidate_key"]),
        )
    )

    # Separate by state.
    pending = [e for e in queue_entries if e["review_state"] == "unreviewed"]
    confirmed = [e for e in queue_entries if e["review_state"] == "approved"]
    rejected = [e for e in queue_entries if e["review_state"] == "rejected"]
    overridden = [e for e in queue_entries if e["review_state"] == "overridden_for_export"]

    return {
        "total_candidates": len(queue_entries),
        "pending_review": pending,
        "review_confirmed": confirmed,
        "review_rejected": rejected,
        "review_overridden": overridden,
        "all_queue_entries": queue_entries,
        "deltas": deltas,
        "summary": {
            "pending_count": len(pending),
            "confirmed_count": len(confirmed),
            "rejected_count": len(rejected),
            "overridden_count": len(overridden),
            "new_candidates_count": len(deltas.get("new_candidates", [])),
            "removed_candidates_count": len(deltas.get("removed_candidates", [])),
            "material_changes_count": len(deltas.get("material_changes", {})),
            "needs_attention_count": len(pending) + len(deltas.get("new_candidates", [])) + len(deltas.get("material_changes", {})),
        },
    }


def _determine_queue_priority(
    review_status: str,
    changed_since_last: bool,
    is_new_candidate: bool,
    assignment_state: dict[str, Any],
    reviewer_id: str,
    config: Any,
) -> str:
    """Determine queue priority for a review entry with assignment awareness.

    Priority order (highest attention first):
    0. claimed_by_me_review_needed: I own it and it needs review
    1. review_needed: unreviewed, needs action
    2. newly_added: new candidate, needs first review
    3. expired_claim_review_needed: claim expired, available for claim
    4. material_change: machine decision/confidence/rank changed materially
    5. claimed_by_other_reviewer: owned by someone else
    6. review_overridden: human override applied — worth verifying
    7. review_confirmed: human approved — stable
    8. review_rejected: human rejected — stable
    """
    is_active = assignment_state.get("assignment_is_active", False)
    is_expired = assignment_state.get("assignment_is_expired", False)
    owned_by_current = assignment_state.get("assignment_owned_by_current_reviewer")

    # Active claim owned by current reviewer.
    if is_active and owned_by_current:
        return QUEUE_PRIORITY_CLAIMED_BY_ME

    # Expired claim — available for re-claim.
    if is_expired and review_status == "unreviewed":
        return QUEUE_PRIORITY_EXPIRED_CLAIM

    # Active claim owned by another reviewer.
    if is_active and owned_by_current is False:
        return QUEUE_PRIORITY_CLAIMED_BY_OTHER

    # Standard priority logic.
    if review_status == "unreviewed":
        if is_new_candidate:
            return QUEUE_PRIORITY_NEWLY_ADDED
        return QUEUE_PRIORITY_REVIEW_NEEDED

    if changed_since_last:
        return QUEUE_PRIORITY_MATERIAL_CHANGE

    if review_status == "overridden_for_export":
        return QUEUE_PRIORITY_REVIEW_OVERRIDDEN

    if review_status == "approved":
        return QUEUE_PRIORITY_REVIEW_CONFIRMED

    if review_status == "rejected":
        return QUEUE_PRIORITY_REVIEW_REJECTED

    # Fallback.
    return QUEUE_PRIORITY_REVIEW_NEEDED
