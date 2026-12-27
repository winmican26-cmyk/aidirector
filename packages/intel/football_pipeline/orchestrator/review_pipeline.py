from __future__ import annotations

from pathlib import Path
from typing import Any

from football_pipeline.io import write_review_queue_summary
from football_pipeline.stage_contracts import ReviewStageResult


def run_review_pipeline(
    orchestrator: Any,
    *,
    job_id: str,
    debug_dir: Path,
    candidate_stage_result: Any,
) -> ReviewStageResult:
    review_summary = {
        "job_id": job_id,
        "review_entries": [
            {
                "candidate_key": item.get("candidate_key", ""),
                "event_type_label": item.get("event_type_label", "unresolved_or_ambiguous_action"),
                "review_state": "ready_for_review",
            }
            for item in candidate_stage_result.packaged_events
        ],
        "summary": {
            "total_review_entries": len(candidate_stage_result.packaged_events),
            "review_workspace_status": "generated",
        },
    }
    summary_path = debug_dir / "review_stage_summary.json"
    write_review_queue_summary(summary_path, review_summary)
    return ReviewStageResult(
        stage_name="review",
        status="completed",
        truth_source=candidate_stage_result.truth_source,
        summary_path=str(summary_path),
        artifacts={"review_summary": review_summary},
        review_entries=review_summary["review_entries"],
    )
