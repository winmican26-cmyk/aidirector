"""
Review Receipt Execution Runner — Batch 105

Executes ONLY actions explicitly approved in a receipt's ready_to_execute_action_ids.
Binds every mutation to the execution_receipt_id.
Creates mutation records for rollback linkage.
Uses Batch 91 action machinery for actual mutations.
"""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .review_actions import apply_review_action, REVIEW_STATUS_APPROVED, REVIEW_STATUS_REJECTED


def execute_review_receipt(
    execution_receipt_summary: dict[str, Any],
    review_actions_summary: dict[str, Any],
    review_queue_summary: dict[str, Any],
    final_reviewed_candidate_reel_export_summary: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig | None = None,
    execution_receipt_id: str,
    reviewer_id: str | None = None,
) -> dict[str, Any]:
    """Execute only ready_to_execute_action_ids from the receipt."""
    if config is None:
        config = PipelineConfig()
    if not config.review_receipt_execution_enabled:
        return {
            "receipt_execution_result": None,
            "blockers": [{"reason": "review_receipt_execution_disabled"}],
            "summary_stats": {},
        }

    receipt = execution_receipt_summary.get("execution_receipt")
    if receipt is None:
        return {
            "receipt_execution_result": None,
            "blockers": [{"reason": "execution_receipt_not_available"}],
            "summary_stats": {},
        }

    if receipt.get("execution_receipt_id") != execution_receipt_id:
        return {
            "receipt_execution_result": None,
            "blockers": [{"reason": "execution_receipt_id_mismatch"}],
            "summary_stats": {},
        }

    receipt_status = str(receipt.get("receipt_status", "draft"))
    if receipt_status not in ("approved_safe_subset_ready", "approved_nothing_executable"):
        return {
            "receipt_execution_result": None,
            "blockers": [{"reason": f"receipt_status_not_executable:{receipt_status}"}],
            "summary_stats": {},
        }

    ready_ids = list(receipt.get("ready_to_execute_action_ids", []))
    blocked_ids = list(receipt.get("blocked_action_ids", []))
    approved_ids = list(receipt.get("approved_action_ids", []))

    # Cap actions.
    if config.max_receipt_execution_actions > 0:
        ready_ids = ready_ids[:config.max_receipt_execution_actions]

    # Build action lookups from console planned_actions.
    planned_actions = {}
    for action in receipt.get("planned_actions", []):
        pa_id = str(action.get("planned_action_id") or "")
        if pa_id:
            planned_actions[pa_id] = action

    # Build review actions lookup.
    actions_by_key: dict[str, dict[str, Any]] = {}
    for rec in review_actions_summary.get("all_review_actions", []):
        key = str(rec.get("representative_candidate_key") or "")
        if key:
            actions_by_key[key] = dict(rec)  # Copy

    queue_by_key: dict[str, dict[str, Any]] = {}
    for entry in review_queue_summary.get("all_queue_entries", []):
        key = str(entry.get("representative_candidate_key") or "")
        if key:
            queue_by_key[key] = entry

    before_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))

    executed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    mutation_records: list[dict[str, Any]] = []

    # Map planned_action_id to candidate_key.
    pa_id_to_key: dict[str, str] = {}
    for pa_id, action in planned_actions.items():
        key = str(action.get("representative_candidate_key") or "")
        if key:
            pa_id_to_key[pa_id] = key

    # Execute only ready IDs.
    for pa_id in sorted(ready_ids):
        if pa_id not in pa_id_to_key:
            skipped.append({"planned_action_id": pa_id, "reason": "candidate_key_not_found"})
            continue

        key = pa_id_to_key[pa_id]
        action_rec = actions_by_key.get(key)
        if action_rec is None:
            skipped.append({"planned_action_id": pa_id, "reason": "review_action_not_found"})
            continue

        planned = planned_actions[pa_id]
        action_name = str(planned.get("action_name") or "no_action")
        label = str(action_rec.get("representative_candidate_label") or key)

        # Capture previous state.
        previous_state = {
            "review_status": action_rec.get("review_status", "unreviewed"),
            "effective_selected_for_export": bool(action_rec.get("effective_selected_for_export", False)),
            "original_selected_for_export": bool(action_rec.get("original_selected_for_export", False)),
        }
        effective_before = previous_state["effective_selected_for_export"]

        # Execute via Batch 91 machinery.
        if action_name == "approve":
            updated = apply_review_action(
                action_rec, action="approve", config=config,
                reviewer_id=reviewer_id, action_timestamp=None,
                candidate_key=key, candidate_label=label,
            )
            actions_by_key[key] = updated
            effective_after = bool(updated.get("effective_selected_for_export", False))
            executed.append({"planned_action_id": pa_id, "action_name": action_name, "action_outcome": "applied"})
            mutation_records.append({
                "mutation_id": f"mut_{uuid.uuid4().hex[:12]}",
                "execution_receipt_id": execution_receipt_id,
                "representative_candidate_key": key,
                "action_name": action_name,
                "previous_state": previous_state,
                "new_state": {
                    "review_status": updated.get("review_status", "unreviewed"),
                    "effective_selected_for_export": effective_after,
                    "original_selected_for_export": bool(updated.get("original_selected_for_export", False)),
                },
                "effective_export_before": effective_before,
                "effective_export_after": effective_after,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            })
        elif action_name == "reject":
            updated = apply_review_action(
                action_rec, action="reject", config=config,
                reviewer_id=reviewer_id, action_timestamp=None,
                candidate_key=key, candidate_label=label,
            )
            actions_by_key[key] = updated
            effective_after = bool(updated.get("effective_selected_for_export", False))
            executed.append({"planned_action_id": pa_id, "action_name": action_name, "action_outcome": "applied"})
            mutation_records.append({
                "mutation_id": f"mut_{uuid.uuid4().hex[:12]}",
                "execution_receipt_id": execution_receipt_id,
                "representative_candidate_key": key,
                "action_name": action_name,
                "previous_state": previous_state,
                "new_state": {
                    "review_status": updated.get("review_status", "unreviewed"),
                    "effective_selected_for_export": effective_after,
                    "original_selected_for_export": bool(updated.get("original_selected_for_export", False)),
                },
                "effective_export_before": effective_before,
                "effective_export_after": effective_after,
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            })
        else:
            # Unsupported action name — skip.
            skipped.append({"planned_action_id": pa_id, "action_name": action_name, "reason": "unsupported_action_for_execution"})

    # Record blocked actions (from receipt).
    for pa_id in sorted(blocked_ids):
        planned = planned_actions.get(pa_id, {})
        action_name = str(planned.get("action_name") or "unknown")
        blocked.append({"planned_action_id": pa_id, "action_name": action_name, "action_outcome": "blocked_by_receipt"})

    after_effective = sum(1 for r in actions_by_key.values() if r.get("effective_selected_for_export", False))
    effective_changed = before_effective != after_effective

    # Rebuild reviewed export if effective changed.
    rebuild_triggered = effective_changed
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

    execution_id = f"exec_{uuid.uuid4().hex[:12]}"

    result = {
        "execution_id": execution_id,
        "execution_receipt_id": execution_receipt_id,
        "reviewer_id": reviewer_id,
        "actions_requested": len(ready_ids),
        "actions_executed": executed,
        "actions_skipped": skipped,
        "actions_blocked": blocked,
        "mutation_records": mutation_records,
        "effective_export_changed": effective_changed,
        "rebuild_triggered": rebuild_triggered,
        "reviewed_export_summary_path": reviewed_export_summary_path,
        "execution_rationale": f"Executed {len(executed)} of {len(ready_ids)} ready actions from receipt {execution_receipt_id}.",
        "updated_review_actions_summary": {
            **review_actions_summary,
            "all_review_actions": list(actions_by_key.values()),
        },
    }

    return {
        "receipt_execution_result": result,
        "blockers": [],
        "summary_stats": {
            "total_requested": len(ready_ids),
            "total_executed": len(executed),
            "total_skipped": len(skipped),
            "total_blocked": len(blocked),
            "total_mutations": len(mutation_records),
            "effective_export_changed": effective_changed,
            "rebuild_triggered": rebuild_triggered,
        },
    }
