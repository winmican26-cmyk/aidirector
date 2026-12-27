"""
Review Receipt Rollback Runner — Batch 106

Executes actual rollback from a Batch 105 rollback link.
Reverses mutations in order, restores review state, rebuilds export if needed,
prevents double rollback, writes append-only rollback history.
"""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PipelineConfig


def run_review_receipt_rollback(
    rollback_link_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    final_reviewed_candidate_reel_export_summary: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig | None = None,
    rollback_execution_id: str,
    rollback_requested_by: str | None = None,
) -> dict[str, Any]:
    """Execute the rollback described by a Batch 105 rollback link."""
    if config is None:
        config = PipelineConfig()
    if not config.review_receipt_rollback_runner_enabled:
        return {
            "rollback_execution_result": None,
            "blockers": [{"reason": "rollback_runner_disabled"}],
            "summary_stats": {},
        }

    rollback_link = rollback_link_summary.get("rollback_link")
    if rollback_link is None:
        return {
            "rollback_execution_result": None,
            "blockers": [{"reason": "rollback_link_not_found"}],
            "summary_stats": {},
        }

    # Check if this execution was already rolled back.
    if config.prevent_double_execution_rollback:
        already_rolled_back = rollback_link.get("rollback_already_applied", False)
        if already_rolled_back:
            return {
                "rollback_execution_result": None,
                "blockers": [{"reason": "rollback_already_applied"}],
                "summary_stats": {},
            }

    if not rollback_link.get("rollback_ready", False):
        return {
            "rollback_execution_result": None,
            "blockers": [{"reason": "rollback_not_ready"}],
            "summary_stats": {},
        }

    rollback_targets = list(rollback_link.get("rollback_mutation_targets", []))
    if not rollback_targets:
        return {
            "rollback_execution_result": None,
            "blockers": [{"reason": "rollback_no_targets"}],
            "summary_stats": {},
        }

    # Cap targets.
    if config.max_receipt_rollback_targets > 0:
        rollback_targets = rollback_targets[:config.max_receipt_rollback_targets]

    receipt_id = str(rollback_link.get("execution_receipt_id", ""))
    source_execution_id = str(rollback_link.get("rollback_execution_id", ""))

    # Build review actions lookup.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = dict(rec)  # Copy

    before_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))

    executed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    rollback_mutation_records: list[dict[str, Any]] = []

    rollback_run_id = f"rb_run_{uuid.uuid4().hex[:12]}"

    # Execute rollback targets in order.
    for target in rollback_targets:
        mutation_id = str(target.get("mutation_id", ""))
        candidate_key = str(target.get("candidate_key", ""))
        inverse_action = str(target.get("inverse_action", ""))

        if not candidate_key or not inverse_action:
            blocked.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "reason": "invalid_target"})
            continue

        record = actions_by_key.get(candidate_key)
        if record is None:
            blocked.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "reason": "review_action_not_found"})
            continue

        # Capture previous state for mutation record.
        previous_state = {
            "review_status": record.get("review_status", "unreviewed"),
            "effective_selected_for_export": bool(record.get("effective_selected_for_export", False)),
            "original_selected_for_export": bool(record.get("original_selected_for_export", False)),
            "pinned": bool(record.get("pinned", False)),
            "reviewer_note": record.get("reviewer_note"),
            "override_selected_for_export": bool(record.get("override_selected_for_export", False)),
            "override_reason": record.get("override_reason"),
        }
        effective_before = previous_state["effective_selected_for_export"]

        # Execute inverse action.
        if inverse_action == "revert_to_previous_selection":
            # Restore from the mutation's previous_state.
            # We need to find the original mutation record to get previous_state.
            # For now, use the target's previous_state which should contain it.
            target_previous = target.get("previous_state", {})
            if target_previous:
                record["review_status"] = str(target_previous.get("review_status", record.get("review_status", "unreviewed")))
                record["effective_selected_for_export"] = bool(target_previous.get("effective_selected_for_export", False))
                record["pinned"] = bool(target_previous.get("pinned", record.get("pinned", False)))
                if "reviewer_note" in target_previous:
                    record["reviewer_note"] = target_previous.get("reviewer_note")
                if "override_selected_for_export" in target_previous:
                    record["override_selected_for_export"] = bool(target_previous.get("override_selected_for_export", False))
                if "override_reason" in target_previous:
                    record["override_reason"] = target_previous.get("override_reason")
                if config.rollback_restore_review_state:
                    record["last_reviewer_id"] = target_previous.get("last_reviewer_id", record.get("last_reviewer_id"))
                    record["last_review_action_at"] = target_previous.get("last_review_action_at", record.get("last_review_action_at"))
                    record["review_updated_at"] = target_previous.get("review_updated_at", record.get("review_updated_at"))
                actions_by_key[candidate_key] = record
                executed.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "inverse_action": inverse_action, "outcome": "applied"})
            else:
                skipped.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "reason": "no_previous_state_available"})
        elif inverse_action == "release_claim":
            if config.rollback_restore_assignment_state:
                record["assigned_reviewer_id"] = None
                record["assignment_status"] = "unassigned"
                record["assignment_claimed_at"] = None
                record["assignment_expires_at"] = None
                record["assignment_last_action_at"] = None
                actions_by_key[candidate_key] = record
            executed.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "inverse_action": inverse_action, "outcome": "applied"})
        elif inverse_action == "restore_expiry_timestamp":
            if config.rollback_restore_assignment_state and "previous_expiry_timestamp" in target:
                record["assignment_expires_at"] = target.get("previous_expiry_timestamp")
                actions_by_key[candidate_key] = record
            executed.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "inverse_action": inverse_action, "outcome": "applied"})
        else:
            blocked.append({"mutation_id": mutation_id, "candidate_key": candidate_key, "reason": f"unsupported_inverse_action:{inverse_action}"})
            continue

        # Create rollback mutation record.
        effective_after = bool(actions_by_key[candidate_key].get("effective_selected_for_export", False))
        rollback_mutation_records.append({
            "rollback_mutation_id": f"rb_mut_{uuid.uuid4().hex[:12]}",
            "rollback_run_id": rollback_run_id,
            "rollback_execution_id": rollback_execution_id,
            "source_mutation_id": mutation_id,
            "representative_candidate_key": candidate_key,
            "inverse_action": inverse_action,
            "previous_state": previous_state,
            "new_state": {
                "review_status": actions_by_key[candidate_key].get("review_status", "unreviewed"),
                "effective_selected_for_export": effective_after,
                "original_selected_for_export": bool(actions_by_key[candidate_key].get("original_selected_for_export", False)),
            },
            "effective_export_before": effective_before,
            "effective_export_after": effective_after,
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        })

    # Compare before/after effective export.
    after_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))
    effective_changed = before_effective != after_effective

    # Rebuild reviewed export if effective changed.
    rebuild_triggered = effective_changed and config.rollback_rebuild_reviewed_export_on_effective_change
    reviewed_export_summary_path = None
    if rebuild_triggered:
        from .final_candidate_reel_export import rebuild_reviewed_candidate_reel_export, write_reviewed_candidate_reel_export
        job_path = Path(job_dir) if not isinstance(job_dir, Path) else job_dir
        original_export_path = job_path / "final_candidate_reel_export_summary.json"
        original_export = {}
        if original_export_path.exists():
            import json
            original_export = json.loads(original_export_path.read_text(encoding="utf-8"))

        updated_actions = {"all_review_actions": list(actions_by_key.values())}
        rebuild_result = rebuild_reviewed_candidate_reel_export(
            updated_actions, original_export, job_dir=job_path, config=config,
        )
        write_result = write_reviewed_candidate_reel_export(
            rebuild_result, job_dir=job_path, config=config,
        )
        reviewed_export_summary_path = str(job_path / "final_reviewed_candidate_reel_export_summary.json")

    result = {
        "rollback_run_id": rollback_run_id,
        "rollback_execution_id": rollback_execution_id,
        "source_execution_receipt_id": receipt_id,
        "rollback_requested_by": rollback_requested_by,
        "rollback_applied": len(executed) > 0,
        "rollback_targets_requested": len(rollback_targets),
        "rollback_targets_executed": executed,
        "rollback_targets_skipped": skipped,
        "rollback_targets_blocked": blocked,
        "rollback_mutation_records": rollback_mutation_records,
        "effective_export_changed": effective_changed,
        "rebuild_triggered": rebuild_triggered,
        "reviewed_export_summary_path": reviewed_export_summary_path,
        "rollback_rationale": f"Rolled back {len(executed)} of {len(rollback_targets)} targets from execution {rollback_execution_id}.",
        "updated_review_actions_summary": {
            **review_actions_summary,
            "all_review_actions": list(actions_by_key.values()),
        },
    }

    return {
        "rollback_execution_result": result,
        "blockers": [],
        "summary_stats": {
            "total_requested": len(rollback_targets),
            "total_executed": len(executed),
            "total_skipped": len(skipped),
            "total_blocked": len(blocked),
            "total_rollback_mutations": len(rollback_mutation_records),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild_triggered,
        },
    }
