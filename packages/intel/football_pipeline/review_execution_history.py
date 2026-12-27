"""
Review Execution History — Batch 105

Append-only JSONL log of receipt executions.
Never overwrites. One record per execution.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .io import write_review_execution_history_append


def append_review_execution_history(
    receipt_execution_result: dict[str, Any],
    *,
    job_dir: Any,
    config: PipelineConfig | None = None,
) -> dict[str, Any]:
    """Append one record to the append-only execution history file."""
    if config is None:
        config = PipelineConfig()
    if not config.review_execution_history_enabled:
        return {
            "history_record": None,
            "blockers": [{"reason": "review_execution_history_disabled"}],
            "summary_stats": {},
        }

    result = receipt_execution_result.get("receipt_execution_result")
    if result is None:
        return {
            "history_record": None,
            "blockers": [{"reason": "receipt_execution_result_not_available"}],
            "summary_stats": {},
        }

    mutation_ids = [m.get("mutation_id") for m in result.get("mutation_records", []) if m.get("mutation_id")]

    # Cap mutations.
    if config.rollback_max_mutations_per_execution > 0:
        mutation_ids = mutation_ids[:config.rollback_max_mutations_per_execution]

    history_record = {
        "execution_history_id": f"hist_{uuid.uuid4().hex[:12]}",
        "execution_receipt_id": result.get("execution_receipt_id", ""),
        "execution_id": result.get("execution_id", ""),
        "reviewer_id": result.get("reviewer_id"),
        "actions_executed_count": len(result.get("actions_executed", [])),
        "actions_blocked_count": len(result.get("actions_blocked", [])),
        "effective_export_changed": result.get("effective_export_changed", False),
        "rebuild_triggered": result.get("rebuild_triggered", False),
        "mutation_ids": mutation_ids,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    }

    # Write to JSONL file.
    history_path = Path(job_dir) / "review_execution_history.jsonl" if not isinstance(job_dir, Path) else job_dir / "review_execution_history.jsonl"
    write_review_execution_history_append(history_path, history_record)

    return {
        "history_record": history_record,
        "blockers": [],
        "summary_stats": {
            "history_path": str(history_path),
            "appended": True,
        },
    }
