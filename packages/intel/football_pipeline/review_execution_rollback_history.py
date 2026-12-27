"""
Review Execution Rollback History — Batch 106

Append-only JSONL log of rollback runs.
Never overwrites. One record per rollback execution.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .io import write_review_execution_rollback_history_append


def append_review_execution_rollback_history(
    rollback_execution_result: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Append one record to the append-only rollback history file."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_rollback_history_enabled:
        return {
            "history_record": None,
            "blockers": [{"reason": "review_execution_rollback_history_disabled"}],
            "summary_stats": {},
        }

    result = rollback_execution_result.get("rollback_execution_result")
    if result is None:
        return {
            "history_record": None,
            "blockers": [{"reason": "rollback_execution_result_not_available"}],
            "summary_stats": {},
        }

    # Collect mutation IDs.
    source_mutation_ids = []
    rollback_mutation_ids = []
    for m in result.get("rollback_targets_executed", []):
        source_mutation_ids.append(m.get("mutation_id"))
    for m in result.get("rollback_mutation_records", []):
        rollback_mutation_ids.append(m.get("rollback_mutation_id"))

    history_record = {
        "rollback_history_id": f"rb_hist_{uuid.uuid4().hex[:12]}",
        "rollback_run_id": result.get("rollback_run_id", ""),
        "rollback_execution_id": result.get("rollback_execution_id", ""),
        "source_execution_receipt_id": result.get("source_execution_receipt_id", ""),
        "rollback_requested_by": result.get("rollback_requested_by"),
        "rollback_applied": result.get("rollback_applied", False),
        "rollback_targets_executed_count": len(result.get("rollback_targets_executed", [])),
        "rollback_targets_blocked_count": len(result.get("rollback_targets_blocked", [])),
        "effective_export_changed": result.get("effective_export_changed", False),
        "rebuild_triggered": result.get("rebuild_triggered", False),
        "source_mutation_ids": source_mutation_ids,
        "rollback_mutation_ids": rollback_mutation_ids,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    }

    # Write to JSONL file.
    history_path = Path(job_dir) / "review_execution_rollback_history.jsonl" if not isinstance(job_dir, Path) else job_dir / "review_execution_rollback_history.jsonl"
    write_review_execution_rollback_history_append(history_path, history_record)

    return {
        "history_record": history_record,
        "blockers": [],
        "summary_stats": {
            "history_path": str(history_path),
            "appended": True,
        },
    }
