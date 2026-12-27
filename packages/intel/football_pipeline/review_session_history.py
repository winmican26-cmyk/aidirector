"""
Review Session History + Reversible Session Rollback — Batch 92

Makes review work traceable and reversible:
- Every session appends an immutable history entry
- Before/after snapshots captured per session
- One target session can be rolled back cleanly
- Rollback conditionally rebuilds reviewed export

This does NOT change scoring, ranking, or export logic.
It is a history and safety net layer for the review workflow.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .review_actions import REVIEW_STATUS_APPROVED, REVIEW_STATUS_REJECTED, REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT, REVIEW_STATUS_UNREVIEWED


_TRACKED_FIELDS = [
    "review_status",
    "pinned",
    "reviewer_note",
    "override_selected_for_export",
    "override_reason",
    "original_selected_for_export",
    "effective_selected_for_export",
    # Assignment fields (Batch 95)
    "assigned_reviewer_id",
    "assignment_status",
    "assignment_claimed_at",
    "assignment_expires_at",
    "assignment_released_at",
    "assignment_last_action_at",
    "assignment_note",
]


def load_review_session_history(path: str | Path) -> dict[str, Any] | None:
    """Load existing review session history from disk.

    Returns None if file does not exist or is invalid.
    """
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "history_entries" in data:
            return data
        return None
    except (json.JSONDecodeError, OSError):
        return None


def build_review_snapshot(review_actions_summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract compact per-candidate snapshot from review actions summary.

    Each snapshot entry includes only tracked fields sufficient to restore state.
    """
    snapshot: list[dict[str, Any]] = []
    for record in review_actions_summary.get("all_review_actions", []):
        entry: dict[str, Any] = {"representative_candidate_key": str(record.get("representative_candidate_key") or "")}
        for field in _TRACKED_FIELDS:
            entry[field] = record.get(field)
        snapshot.append(entry)
    # Sort deterministically
    snapshot.sort(key=lambda e: str(e.get("representative_candidate_key") or ""))
    return snapshot


def _compute_rollback_eligible(session_summary: dict[str, Any]) -> bool:
    """Determine if a session is eligible for rollback.

    Eligible if:
    - changed at least one record, or
    - changed effective export state, or
    - applied at least one review mutation
    """
    changed_count = len(session_summary.get("changed_reels", []))
    effective_changed = bool(session_summary.get("effective_export_changed", False))
    actions_applied = len(session_summary.get("applied_actions", []))
    return changed_count > 0 or effective_changed or actions_applied > 0


def append_review_session_history(
    existing_history: dict[str, Any] | None,
    session_summary: dict[str, Any],
    review_actions_before: dict[str, Any],
    review_actions_after: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Append one immutable session entry to review session history.

    Returns updated history dict with the new entry appended.
    """
    if not config.review_session_history_enabled:
        return {
            "history_entries": [],
            "summary_stats": {"total_sessions": 0},
            "blockers": [{"reason": "review_session_history_disabled"}],
        }

    # Initialize history if needed.
    if existing_history is None:
        history = {"history_entries": [], "summary_stats": {"total_sessions": 0}}
    else:
        history = copy.deepcopy(existing_history)

    # Compute session index.
    session_index = len(history["history_entries"]) + 1

    # Build snapshots.
    before_snapshot = []
    after_snapshot = []
    if config.review_session_history_include_snapshots:
        before_snapshot = build_review_snapshot(review_actions_before)
        after_snapshot = build_review_snapshot(review_actions_after)

    # Determine rollback eligibility.
    rollback_eligible = _compute_rollback_eligible(session_summary)

    # Build history entry.
    entry = {
        "session_id": session_summary.get("session_id", ""),
        "session_index": session_index,
        "requested_actions": session_summary.get("requested_actions", []),
        "applied_actions": session_summary.get("applied_actions", []),
        "matched_reels": session_summary.get("matched_reels", []),
        "changed_reels": session_summary.get("changed_reels", []),
        "skipped_reels": session_summary.get("skipped_reels", []),
        "before_review_snapshot": before_snapshot,
        "after_review_snapshot": after_snapshot,
        "effective_export_changed": session_summary.get("effective_export_changed", False),
        "rebuild_triggered": session_summary.get("rebuild_triggered", False),
        "reviewed_export_summary_path": session_summary.get("reviewed_export_summary_path"),
        "rollback_eligible": rollback_eligible,
        "rollback_status": "not_rolled_back",
    }

    history["history_entries"].append(entry)

    # Trim if max entries configured.
    max_entries = config.max_review_session_history_entries
    if max_entries > 0 and len(history["history_entries"]) > max_entries:
        # Keep newest entries deterministically.
        history["history_entries"] = history["history_entries"][-max_entries:]

    # Update summary stats.
    history["summary_stats"] = {
        "total_sessions": len(history["history_entries"]),
        "total_rolled_back": sum(1 for e in history["history_entries"] if e.get("rollback_status") == "rolled_back"),
        "total_eligible_for_rollback": sum(1 for e in history["history_entries"] if e.get("rollback_eligible", False)),
    }

    return history


def rollback_review_session(
    history_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    *,
    target_session_id: str,
    job_dir: Path,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Rollback a specific review session to its pre-session state.

    Rules:
    - Only rollback one session at a time
    - Restore review_actions state to session's before snapshot
    - Conditionally rebuild reviewed export if effective export changed
    - Target session marked as rolled_back in history
    - Original history entry preserved (not deleted)

    Returns rollback result dict.
    """
    if not config.review_session_rollback_enabled:
        return {
            "target_session_id": target_session_id,
            "rollback_applied": False,
            "rollback_reason": "rollback_disabled_by_config",
            "restored_review_actions_summary": review_actions_summary,
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary": None,
            "restored_candidates": [],
            "summary_stats": {},
            "blockers": [{"reason": "review_session_rollback_disabled"}],
        }

    # Find target session in history.
    target_entry = None
    for entry in history_summary.get("history_entries", []):
        if entry.get("session_id") == target_session_id:
            target_entry = entry
            break

    if target_entry is None:
        return {
            "target_session_id": target_session_id,
            "rollback_applied": False,
            "rollback_reason": "target_session_not_found_in_history",
            "restored_review_actions_summary": review_actions_summary,
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary": None,
            "restored_candidates": [],
            "summary_stats": {},
            "blockers": [{"reason": "target_session_not_found_in_history"}],
        }

    # Check if already rolled back.
    if target_entry.get("rollback_status") == "rolled_back":
        return {
            "target_session_id": target_session_id,
            "rollback_applied": False,
            "rollback_reason": "session_already_rolled_back",
            "restored_review_actions_summary": review_actions_summary,
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary": None,
            "restored_candidates": [],
            "summary_stats": {},
            "blockers": [{"reason": "session_already_rolled_back"}],
        }

    # Check eligibility.
    if not target_entry.get("rollback_eligible", False):
        return {
            "target_session_id": target_session_id,
            "rollback_applied": False,
            "rollback_reason": "session_not_eligible_for_rollback",
            "restored_review_actions_summary": review_actions_summary,
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary": None,
            "restored_candidates": [],
            "summary_stats": {},
            "blockers": [{"reason": "session_not_eligible_for_rollback"}],
        }

    # Restore review state from before snapshot.
    before_snapshot = target_entry.get("before_review_snapshot", [])
    if not before_snapshot:
        return {
            "target_session_id": target_session_id,
            "rollback_applied": False,
            "rollback_reason": "no_before_snapshot_available",
            "restored_review_actions_summary": review_actions_summary,
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "reviewed_export_summary": None,
            "restored_candidates": [],
            "summary_stats": {},
            "blockers": [{"reason": "no_before_snapshot_available"}],
        }

    # Build restored review actions.
    current_records = copy.deepcopy(review_actions_summary.get("all_review_actions", []))
    current_by_key = {str(r.get("representative_candidate_key") or ""): r for r in current_records}

    restored_candidates: list[str] = []
    for snapshot_entry in before_snapshot:
        key = str(snapshot_entry.get("representative_candidate_key") or "")
        if key not in current_by_key:
            continue

        record = current_by_key[key]
        # Restore tracked fields.
        for field in _TRACKED_FIELDS:
            if field in snapshot_entry:
                record[field] = snapshot_entry[field]
        current_by_key[key] = record
        restored_candidates.append(key)

    restored_records = sorted(current_by_key.values(), key=lambda r: str(r.get("representative_candidate_key") or ""))

    # Compute before/after effective selected counts.
    before_effective = sum(1 for r in current_records if r.get("effective_selected_for_export", False))
    after_effective = sum(1 for r in restored_records if r.get("effective_selected_for_export", False))
    effective_changed = before_effective != after_effective

    # Build restored review actions summary.
    restored_review_actions = dict(review_actions_summary)
    restored_review_actions["all_review_actions"] = restored_records

    # Conditionally rebuild reviewed export.
    rebuild_triggered = effective_changed and config.review_session_rollback_rebuild_on_effective_change_only
    reviewed_export_summary = None

    if rebuild_triggered:
        from .final_candidate_reel_export import rebuild_reviewed_candidate_reel_export, write_reviewed_candidate_reel_export

        original_export_path = job_dir / "final_candidate_reel_export_summary.json"
        original_export = {}
        if original_export_path.exists():
            original_export = json.loads(original_export_path.read_text(encoding="utf-8"))

        rebuild_result = rebuild_reviewed_candidate_reel_export(
            restored_review_actions,
            original_export,
            job_dir=job_dir,
            config=config,
        )
        write_result = write_reviewed_candidate_reel_export(
            rebuild_result,
            job_dir=job_dir,
            config=config,
        )

        reviewed_export_summary = {
            "total_selected": write_result.get("total_selected", 0),
            "total_excluded": write_result.get("total_excluded", 0),
            "decisions_changed_by_review": write_result.get("decisions_changed_by_review", 0),
            "export_folder": rebuild_result.get("export_folder"),
            "bundle_path": rebuild_result.get("bundle_path"),
            "manifest_path": rebuild_result.get("manifest_path"),
            "index_json_path": rebuild_result.get("index_json_path"),
            "index_md_path": rebuild_result.get("index_md_path"),
        }

    # Mark target session as rolled back in history.
    updated_history = copy.deepcopy(history_summary)
    for entry in updated_history.get("history_entries", []):
        if entry.get("session_id") == target_session_id:
            entry["rollback_status"] = "rolled_back"
            break

    return {
        "target_session_id": target_session_id,
        "rollback_applied": True,
        "rollback_reason": "user_requested_rollback",
        "restored_review_actions_summary": restored_review_actions,
        "updated_history_summary": updated_history,
        "effective_export_changed": effective_changed,
        "rebuild_triggered": rebuild_triggered,
        "reviewed_export_summary": reviewed_export_summary,
        "restored_candidates": sorted(restored_candidates),
        "summary_stats": {
            "before_effective_selected_count": before_effective,
            "after_effective_selected_count": after_effective,
            "restored_candidates_count": len(restored_candidates),
        },
        "blockers": [],
    }
