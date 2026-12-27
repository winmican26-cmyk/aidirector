"""
Review Session Actions + Conditional Reviewed Export Rebuild — Batch 91
Reviewer Assignment, Ownership Claims, and Soft-Lock Workflow — Batch 95

Turns the review queue into an actionable review-session layer.

A reviewer can:
- apply batch actions from queue context
- approve/reject/pin groups of candidates
- claim/release/refresh/override review ownership
- trigger reviewed export rebuild ONLY when effective export changed

This does NOT change scoring, ranking, or export logic.
It is a workflow bridge between queue and review state.
"""
from __future__ import annotations

import copy
import uuid
from typing import Any

from .config import PipelineConfig
from .review_actions import apply_review_action, REVIEW_STATUS_APPROVED, REVIEW_STATUS_REJECTED, REVIEW_STATUS_UNREVIEWED, REVIEW_STATUS_OVERRIDDEN_FOR_EXPORT
from .review_identity import resolve_reviewer_id, resolve_action_timestamp
from .review_assignment import (
    apply_assignment_action,
    should_block_review_action_due_to_assignment,
    build_assignment_conflict_entry,
    CONFLICT_CLAIMED_BY_OTHER,
)


def run_review_session_actions(
    review_queue_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig,
    requested_actions: list[dict[str, Any]],
    reviewer_id: str | None = None,
    session_started_at: str | None = None,
    session_completed_at: str | None = None,
    expected_states_by_key: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply review session actions and conditionally rebuild reviewed export.

    Parameters:
        review_queue_summary: current review queue state
        review_actions_summary: current persisted review actions
        job_dir: output directory path
        config: pipeline configuration
        requested_actions: list of action request dicts
        reviewer_id: optional reviewer identity
        session_started_at: optional session start timestamp
        session_completed_at: optional session completion timestamp

    Returns:
        session result dict with matched/changed/skipped reels and rebuild flag
    """
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts_start = resolve_action_timestamp(config, session_started_at)
    ts_end = resolve_action_timestamp(config, session_completed_at)

    if not config.review_session_actions_enabled:
        return {
            "session_id": str(uuid.uuid4().hex[:12]),
            "blockers": [{"reason": "review_session_actions_disabled"}],
        }

    # Trim to max actions.
    if len(requested_actions) > config.review_session_max_actions_per_run:
        requested_actions = requested_actions[:config.review_session_max_actions_per_run]

    if not requested_actions:
        return {
            "session_id": str(uuid.uuid4().hex[:12]),
            "reviewer_id": reviewer,
            "session_started_at": ts_start,
            "session_completed_at": ts_end,
            "requested_actions": [],
            "applied_actions": [],
            "matched_reels": [],
            "changed_reels": [],
            "skipped_reels": [],
            "effective_export_changed": False,
            "rebuild_triggered": False,
            "updated_review_actions_summary": review_actions_summary,
            "reviewed_export_summary": None,
            "summary_stats": {
                "before_effective_selected_count": 0,
                "after_effective_selected_count": 0,
                "total_actions_applied": 0,
                "total_matched": 0,
                "total_changed": 0,
                "total_skipped": 0,
            },
            "blockers": [],
        }

    # Deep copy review records to track before/after.
    records = copy.deepcopy(review_actions_summary.get("all_review_actions", []))
    before_effective_selected = sum(1 for r in records if r.get("effective_selected_for_export", False))

    # Build queue lookup by candidate key.
    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    all_matched: list[dict[str, Any]] = []
    all_changed: list[dict[str, Any]] = []
    all_skipped: list[dict[str, Any]] = []
    all_conflicted: list[dict[str, Any]] = []
    all_assignment_results: list[dict[str, Any]] = []
    applied_actions_list: list[dict[str, Any]] = []
    session_id = str(uuid.uuid4().hex[:12])

    for action_req in requested_actions:
        action_name = str(action_req.get("action_name") or "")
        if not action_name:
            continue

        # Check if this is an assignment action.
        assignment_actions = {
            "claim_for_review", "release_review_claim", "refresh_review_claim",
            "override_review_claim", "clear_expired_claim",
            "claim_all_unassigned_review_needed", "release_all_claims_by_current_reviewer",
            "refresh_all_claims_by_current_reviewer", "claim_all_expired_review_needed",
        }

        if action_name in assignment_actions:
            result = apply_queue_assignment_batch_action(
                records,
                queue_by_key,
                action_name=action_name,
                config=config,
                reviewer_id=reviewer,
                action_timestamp=ts_end,
                session_id=session_id,
            )
            all_assignment_results.extend(result.get("assignment_action_results", []))
            applied_actions_list.append({
                "action_name": action_name,
                "matched_count": len(result["matched_reels"]),
                "changed_count": len(result.get("claimed_reels", [])),
                "skipped_count": len(result["skipped_reels"]),
                "conflict_count": len(result.get("conflicted_reels", [])),
            })
            all_matched.extend(result["matched_reels"])
            all_changed.extend(result.get("changed_reels", result.get("claimed_reels", [])))
            all_skipped.extend(result["skipped_reels"])
            all_conflicted.extend(result.get("conflicted_reels", []))
            records = result["records_after"]
        else:
            # Extract per-key expected states from action request if provided.
            action_expected_states = action_req.get("expected_states")
            if action_expected_states is None:
                action_expected_states = expected_states_by_key

            result = apply_queue_batch_action(
                records,
                queue_by_key,
                action_name=action_name,
                config=config,
                reviewer_id=reviewer,
                action_timestamp=ts_end,
                expected_states_by_key=action_expected_states,
                session_id=session_id,
            )

            applied_actions_list.append({
                "action_name": action_name,
                "matched_count": len(result["matched_reels"]),
                "changed_count": len(result["changed_reels"]),
                "skipped_count": len(result["skipped_reels"]),
                "conflict_count": len(result.get("conflicted_reels", [])),
            })
            all_matched.extend(result["matched_reels"])
            all_changed.extend(result["changed_reels"])
            all_skipped.extend(result["skipped_reels"])
            all_conflicted.extend(result.get("conflicted_reels", []))
            records = result["records_after"]

    # Compute after effective selected count.
    after_effective_selected = sum(1 for r in records if r.get("effective_selected_for_export", False))
    effective_export_changed = before_effective_selected != after_effective_selected

    # Determine if rebuild is required.
    rebuild_triggered = effective_export_changed and config.review_session_rebuild_on_effective_change_only

    # Build updated review actions summary.
    updated_review_actions = dict(review_actions_summary)
    updated_review_actions["all_review_actions"] = records

    # Compute reviewed export summary path if rebuilt.
    reviewed_export_summary = None
    if rebuild_triggered:
        from .final_candidate_reel_export import rebuild_reviewed_candidate_reel_export, write_reviewed_candidate_reel_export

        # We need original export summary — use the passed one if available, or reconstruct.
        # For session-level rebuild, use the existing reviewed export path.
        original_export_path = job_dir / "final_candidate_reel_export_summary.json"
        original_export = {}
        if original_export_path.exists():
            import json
            original_export = json.loads(original_export_path.read_text(encoding="utf-8"))

        rebuild_result = rebuild_reviewed_candidate_reel_export(
            updated_review_actions,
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

    session_id_final = str(uuid.uuid4().hex[:12])
    stale_protection_applied = expected_states_by_key is not None or any(
        a.get("expected_states") for a in requested_actions
    )

    # Compute assignment action summary stats.
    assignment_applied_count = sum(1 for r in all_assignment_results if r.get("action_outcome") == "success")
    assignment_conflict_count = sum(1 for r in all_assignment_results if r.get("action_outcome") == "conflict")
    claimed_reels = [r for r in all_assignment_results if r.get("action_name") == "claim_for_review" and r.get("action_outcome") == "success"]
    released_reels = [r for r in all_assignment_results if r.get("action_name") == "release_review_claim" and r.get("action_outcome") == "success"]
    overridden_claim_reels = [r for r in all_assignment_results if r.get("action_name") == "override_review_claim" and r.get("action_outcome") == "success"]
    expired_claims_cleared = [r for r in all_assignment_results if r.get("action_name") == "clear_expired_claim" and r.get("action_outcome") == "success"]

    # Determine if this was assignment-only session (no effective export change).
    assignment_only_session = all(
        str(a.get("action_name") or "") in {
            "claim_for_review", "release_review_claim", "refresh_review_claim",
            "override_review_claim", "clear_expired_claim",
            "claim_all_unassigned_review_needed", "release_all_claims_by_current_reviewer",
            "refresh_all_claims_by_current_reviewer", "claim_all_expired_review_needed",
        }
        for a in requested_actions
    )

    return {
        "session_id": session_id_final,
        "reviewer_id": reviewer,
        "session_started_at": ts_start,
        "session_completed_at": ts_end,
        "requested_actions": [{"action_name": a.get("action_name")} for a in requested_actions],
        "applied_actions": applied_actions_list,
        "matched_reels": all_matched,
        "changed_reels": all_changed,
        "skipped_reels": all_skipped,
        "conflicted_reels": all_conflicted,
        "conflict_count": len(all_conflicted),
        "stale_protection_applied": stale_protection_applied,
        "effective_export_changed": effective_export_changed,
        "rebuild_triggered": rebuild_triggered,
        "assignment_only_session": assignment_only_session,
        "assignment_action_results": all_assignment_results,
        "updated_review_actions_summary": updated_review_actions,
        "reviewed_export_summary": reviewed_export_summary,
        "summary_stats": {
            "before_effective_selected_count": before_effective_selected,
            "after_effective_selected_count": after_effective_selected,
            "total_actions_applied": len(applied_actions_list),
            "total_matched": len(all_matched),
            "total_changed": len(all_changed),
            "total_skipped": len(all_skipped),
            "total_conflicted": len(all_conflicted),
            "assignment_actions_applied_count": assignment_applied_count,
            "assignment_conflict_count": assignment_conflict_count,
            "claimed_reels": [r.get("representative_candidate_key") for r in claimed_reels],
            "released_reels": [r.get("representative_candidate_key") for r in released_reels],
            "overridden_claim_reels": [r.get("representative_candidate_key") for r in overridden_claim_reels],
            "expired_claims_cleared": [r.get("representative_candidate_key") for r in expired_claims_cleared],
        },
        "blockers": [],
    }


def apply_queue_batch_action(
    records: list[dict[str, Any]],
    queue_by_key: dict[str, dict[str, Any]],
    *,
    action_name: str,
    config: PipelineConfig,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
    expected_states_by_key: dict[str, Any] | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply a single batch action to review records using queue context.

    Returns:
        action_name
        matched_reels
        changed_reels
        skipped_reels
        conflicted_reels
        records_after
    """
    from .review_actions import apply_review_action
    from .review_identity import resolve_reviewer_id, resolve_action_timestamp

    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    records = copy.deepcopy(records)
    records_by_key = {str(r.get("representative_candidate_key") or ""): r for r in records}

    matched_keys: list[str] = []
    changed_keys: list[str] = []
    skipped_keys: list[str] = []
    conflicted_keys: list[str] = []
    conflicted_reels: list[dict[str, Any]] = []

    # Determine target keys based on action name.
    if action_name == "approve_all_pending_selected":
        for key, queue_entry in queue_by_key.items():
            review_state = str(queue_entry.get("review_state", ""))
            selected = bool(queue_entry.get("selected_for_export", False))
            if review_state in ("unreviewed", "pending_review") and selected:
                matched_keys.append(key)
            elif review_state in ("unreviewed", "pending_review"):
                skipped_keys.append(key)
            else:
                skipped_keys.append(key)

    elif action_name == "reject_all_pending_low_confidence":
        threshold = config.review_session_low_confidence_threshold
        for key, queue_entry in queue_by_key.items():
            review_state = str(queue_entry.get("review_state", ""))
            confidence = float(queue_entry.get("confidence", 0.0) or 0.0)
            if review_state in ("unreviewed", "pending_review") and confidence < threshold:
                matched_keys.append(key)
            elif review_state in ("unreviewed", "pending_review"):
                skipped_keys.append(key)
            else:
                skipped_keys.append(key)

    elif action_name == "pin_all_material_change_items":
        for key, queue_entry in queue_by_key.items():
            changed = bool(queue_entry.get("changed_since_last_run", False))
            delta_reasons = queue_entry.get("delta_reasons", [])
            if changed and delta_reasons:
                matched_keys.append(key)
            else:
                skipped_keys.append(key)

    elif action_name == "approve_all_high_confidence_pending":
        threshold = config.review_session_high_confidence_threshold
        for key, queue_entry in queue_by_key.items():
            review_state = str(queue_entry.get("review_state", ""))
            confidence = float(queue_entry.get("confidence", 0.0) or 0.0)
            if review_state in ("unreviewed", "pending_review") and confidence >= threshold:
                matched_keys.append(key)
            elif review_state in ("unreviewed", "pending_review"):
                skipped_keys.append(key)
            else:
                skipped_keys.append(key)

    elif action_name == "reject_all_unranked_pending":
        for key, queue_entry in queue_by_key.items():
            review_state = str(queue_entry.get("review_state", ""))
            rank = queue_entry.get("rank")
            if review_state in ("unreviewed", "pending_review") and rank is None:
                matched_keys.append(key)
            elif review_state in ("unreviewed", "pending_review"):
                skipped_keys.append(key)
            else:
                skipped_keys.append(key)

    elif action_name == "clear_all_pins_for_stable_reviewed":
        for key, queue_entry in queue_by_key.items():
            changed = bool(queue_entry.get("changed_since_last_run", False))
            review_state = str(queue_entry.get("review_state", ""))
            record = records_by_key.get(key, {})
            pinned = bool(record.get("pinned", False))
            if pinned and not changed and review_state in ("approved", "rejected", "overridden_for_export"):
                matched_keys.append(key)
            elif pinned:
                skipped_keys.append(key)
            else:
                skipped_keys.append(key)

    else:
        # Unknown action — skip all.
        skipped_keys = list(records_by_key.keys())

    # Deterministic ordering.
    matched_keys.sort()
    changed_keys.sort()
    skipped_keys.sort()

    # Apply actions to matched records.
    for key in matched_keys:
        record = records_by_key.get(key)
        if record is None:
            skipped_keys.append(key)
            continue

        before_effective = bool(record.get("effective_selected_for_export", False))

        # Check assignment blocking for decision actions.
        decision_action_map = {
            "approve_all_pending_selected": "approve",
            "reject_all_pending_low_confidence": "reject",
            "pin_all_material_change_items": "pin",
            "approve_all_high_confidence_pending": "approve",
            "reject_all_unranked_pending": "reject",
            "clear_all_pins_for_stable_reviewed": "unpin",
        }
        underlying_action = decision_action_map.get(action_name)
        if underlying_action:
            block_check = should_block_review_action_due_to_assignment(
                record, reviewer_id=reviewer, now_value=ts, action_name=underlying_action, config=config,
            )
            if block_check["blocked"]:
                conflicted_keys.append(key)
                conflicted_reels.append(build_assignment_conflict_entry(
                    candidate_key=key,
                    candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key),
                    attempted_action_name=action_name,
                    conflict_reason=block_check["block_reason"],
                    current_record=record,
                    session_id=session_id,
                    reviewer_id=reviewer,
                ))
                continue

        # Get expected state for this key if provided.
        expected_state = None
        if expected_states_by_key:
            expected_state = expected_states_by_key.get(key)
        expected_revision = expected_state.get("review_revision") if expected_state else None
        expected_hash = expected_state.get("review_state_hash") if expected_state else None

        if action_name == "approve_all_pending_selected":
            updated = apply_review_action(record, action="approve", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        elif action_name == "reject_all_pending_low_confidence":
            updated = apply_review_action(record, action="reject", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        elif action_name == "pin_all_material_change_items":
            updated = apply_review_action(record, action="pin", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        elif action_name == "approve_all_high_confidence_pending":
            updated = apply_review_action(record, action="approve", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        elif action_name == "reject_all_unranked_pending":
            updated = apply_review_action(record, action="reject", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        elif action_name == "clear_all_pins_for_stable_reviewed":
            updated = apply_review_action(record, action="unpin", config=config, reviewer_id=reviewer, action_timestamp=ts, expected_review_revision=expected_revision, expected_review_state_hash=expected_hash, candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key), session_id=session_id)
        else:
            updated = record

        # Check if this was a conflict result.
        if isinstance(updated, dict) and updated.get("has_conflict", False):
            conflicted_keys.append(key)
            conflicted_reels.append(updated["conflict_entry"])
            # Record stays unchanged.
            continue

        records_by_key[key] = updated
        after_effective = bool(updated.get("effective_selected_for_export", False))
        if before_effective != after_effective:
            changed_keys.append(key)

    # Re-sort changed keys.
    changed_keys.sort()

    # Remove duplicate skipped entries.
    skipped_keys = sorted(set(skipped_keys) - set(matched_keys))

    # Build ordered records list.
    records_after = sorted(records_by_key.values(), key=lambda r: str(r.get("representative_candidate_key") or ""))

    # Build matched/changed/skipped detail lists.
    matched_reels = [{"representative_candidate_key": k} for k in matched_keys]
    changed_reels = [{"representative_candidate_key": k} for k in changed_keys]
    skipped_reels = [{"representative_candidate_key": k} for k in skipped_keys]

    return {
        "action_name": action_name,
        "matched_reels": matched_reels,
        "changed_reels": changed_reels,
        "skipped_reels": skipped_reels,
        "conflicted_reels": conflicted_reels,
        "records_after": records_after,
    }


def apply_queue_assignment_batch_action(
    records: list[dict[str, Any]],
    queue_by_key: dict[str, dict[str, Any]],
    *,
    action_name: str,
    config: PipelineConfig,
    reviewer_id: str | None = None,
    action_timestamp: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Apply a batch assignment action to review records using queue context.

    Supports:
    - claim_for_review (single key via 'candidate_key' in action_name context)
    - release_review_claim
    - refresh_review_claim
    - override_review_claim
    - clear_expired_claim
    - claim_all_unassigned_review_needed (batch)
    - release_all_claims_by_current_reviewer (batch)
    - refresh_all_claims_by_current_reviewer (batch)
    - claim_all_expired_review_needed (batch)

    Returns:
        action_name
        matched_reels
        claimed_reels
        changed_reels
        skipped_reels
        conflicted_reels
        assignment_action_results
        records_after
    """
    reviewer = resolve_reviewer_id(reviewer_id, config)
    ts = resolve_action_timestamp(config, action_timestamp)

    records = copy.deepcopy(records)
    records_by_key = {str(r.get("representative_candidate_key") or ""): r for r in records}

    matched_keys: list[str] = []
    claimed_keys: list[str] = []
    changed_keys: list[str] = []
    skipped_keys: list[str] = []
    conflicted_keys: list[str] = []
    conflicted_reels: list[dict[str, Any]] = []
    assignment_results: list[dict[str, Any]] = []

    # Batch assignment actions.
    if action_name == "claim_all_unassigned_review_needed":
        for key, queue_entry in queue_by_key.items():
            record = records_by_key.get(key)
            if record is None:
                skipped_keys.append(key)
                continue
            status = str(record.get("assignment_status", "unassigned") or "unassigned")
            if status in ("unassigned", "assigned_released", "assigned_expired"):
                matched_keys.append(key)
            else:
                skipped_keys.append(key)

        for key in matched_keys:
            record = records_by_key[key]
            result = apply_assignment_action(record, action_name="claim_for_review", reviewer_id=reviewer, now_value=ts, config=config)
            assignment_results.append({
                "representative_candidate_key": key,
                "representative_candidate_label": queue_by_key.get(key, {}).get("representative_candidate_label", key),
                "action_name": "claim_for_review",
                **result,
            })
            if result["action_outcome"] == "success":
                claimed_keys.append(key)
                records_by_key[key] = result["record"]
            elif result["action_outcome"] == "conflict":
                conflicted_keys.append(key)
                conflicted_reels.append(build_assignment_conflict_entry(
                    candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key),
                    attempted_action_name="claim_for_review", conflict_reason=result.get("conflict_reason", ""),
                    current_record=record, session_id=session_id, reviewer_id=reviewer,
                ))

    elif action_name == "release_all_claims_by_current_reviewer":
        for key, record in records_by_key.items():
            assigned = record.get("assigned_reviewer_id")
            status = str(record.get("assignment_status", "unassigned") or "unassigned")
            if assigned == reviewer_id and status == "assigned_active":
                matched_keys.append(key)
            else:
                skipped_keys.append(key)

        for key in matched_keys:
            record = records_by_key[key]
            result = apply_assignment_action(record, action_name="release_review_claim", reviewer_id=reviewer, now_value=ts, config=config)
            assignment_results.append({
                "representative_candidate_key": key,
                "representative_candidate_label": queue_by_key.get(key, {}).get("representative_candidate_label", key),
                "action_name": "release_review_claim",
                **result,
            })
            if result["action_outcome"] == "success":
                changed_keys.append(key)
                records_by_key[key] = result["record"]
            elif result["action_outcome"] == "conflict":
                conflicted_keys.append(key)
                conflicted_reels.append(build_assignment_conflict_entry(
                    candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key),
                    attempted_action_name="release_review_claim", conflict_reason=result.get("conflict_reason", ""),
                    current_record=record, session_id=session_id, reviewer_id=reviewer,
                ))

    elif action_name == "refresh_all_claims_by_current_reviewer":
        for key, record in records_by_key.items():
            assigned = record.get("assigned_reviewer_id")
            status = str(record.get("assignment_status", "unassigned") or "unassigned")
            if assigned == reviewer_id and status == "assigned_active":
                matched_keys.append(key)
            else:
                skipped_keys.append(key)

        for key in matched_keys:
            record = records_by_key[key]
            result = apply_assignment_action(record, action_name="refresh_review_claim", reviewer_id=reviewer, now_value=ts, config=config)
            assignment_results.append({
                "representative_candidate_key": key,
                "representative_candidate_label": queue_by_key.get(key, {}).get("representative_candidate_label", key),
                "action_name": "refresh_review_claim",
                **result,
            })
            if result["action_outcome"] == "success":
                changed_keys.append(key)
                records_by_key[key] = result["record"]

    elif action_name == "claim_all_expired_review_needed":
        for key, queue_entry in queue_by_key.items():
            record = records_by_key.get(key)
            if record is None:
                skipped_keys.append(key)
                continue
            status = str(record.get("assignment_status", "unassigned") or "unassigned")
            expires_at = record.get("assignment_expires_at")
            # Lazy expiry check.
            is_expired = False
            if status == "assigned_active" and expires_at:
                from .review_assignment import _parse_iso_timestamp
                expires_epoch = _parse_iso_timestamp(expires_at)
                now_epoch = _parse_iso_timestamp(ts)
                if now_epoch > expires_epoch:
                    is_expired = True
            if is_expired or status in ("assigned_expired",):
                matched_keys.append(key)
            else:
                skipped_keys.append(key)

        for key in matched_keys:
            record = records_by_key[key]
            result = apply_assignment_action(record, action_name="claim_for_review", reviewer_id=reviewer, now_value=ts, config=config)
            assignment_results.append({
                "representative_candidate_key": key,
                "representative_candidate_label": queue_by_key.get(key, {}).get("representative_candidate_label", key),
                "action_name": "claim_for_review",
                **result,
            })
            if result["action_outcome"] == "success":
                claimed_keys.append(key)
                records_by_key[key] = result["record"]
            elif result["action_outcome"] == "conflict":
                conflicted_keys.append(key)
                conflicted_reels.append(build_assignment_conflict_entry(
                    candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key),
                    attempted_action_name="claim_for_review", conflict_reason=result.get("conflict_reason", ""),
                    current_record=record, session_id=session_id, reviewer_id=reviewer,
                ))

    # Single-key assignment actions (candidate_key supplied via queue context).
    elif action_name in ("claim_for_review", "release_review_claim", "refresh_review_claim", "override_review_claim", "clear_expired_claim"):
        # For single-key actions, match all queue entries (caller would filter beforehand).
        matched_keys = sorted(queue_by_key.keys())
        for key in matched_keys:
            record = records_by_key.get(key)
            if record is None:
                skipped_keys.append(key)
                continue
            result = apply_assignment_action(record, action_name=action_name, reviewer_id=reviewer, now_value=ts, config=config)
            assignment_results.append({
                "representative_candidate_key": key,
                "representative_candidate_label": queue_by_key.get(key, {}).get("representative_candidate_label", key),
                "action_name": action_name,
                **result,
            })
            if result["action_outcome"] == "success":
                if action_name == "claim_for_review":
                    claimed_keys.append(key)
                else:
                    changed_keys.append(key)
                records_by_key[key] = result["record"]
            elif result["action_outcome"] == "conflict":
                conflicted_keys.append(key)
                conflicted_reels.append(build_assignment_conflict_entry(
                    candidate_key=key, candidate_label=queue_by_key.get(key, {}).get("representative_candidate_label", key),
                    attempted_action_name=action_name, conflict_reason=result.get("conflict_reason", ""),
                    current_record=record, session_id=session_id, reviewer_id=reviewer,
                ))

    else:
        skipped_keys = sorted(records_by_key.keys())

    # Deterministic ordering.
    matched_keys.sort()
    claimed_keys.sort()
    changed_keys.sort()
    skipped_keys = sorted(set(skipped_keys))
    conflicted_keys.sort()

    records_after = sorted(records_by_key.values(), key=lambda r: str(r.get("representative_candidate_key") or ""))

    matched_reels = [{"representative_candidate_key": k} for k in matched_keys]
    claimed_reels = [{"representative_candidate_key": k} for k in claimed_keys]
    changed_reels = [{"representative_candidate_key": k} for k in changed_keys]
    skipped_reels = [{"representative_candidate_key": k} for k in skipped_keys]

    return {
        "action_name": action_name,
        "matched_reels": matched_reels,
        "claimed_reels": claimed_reels,
        "changed_reels": changed_reels,
        "skipped_reels": skipped_reels,
        "conflicted_reels": conflicted_reels,
        "assignment_action_results": assignment_results,
        "records_after": records_after,
    }
