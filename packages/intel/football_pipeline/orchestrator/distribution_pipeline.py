from __future__ import annotations

from pathlib import Path
from typing import Any

from football_pipeline.io import (
    write_distribution_history_summary,
    write_distribution_planning_summary,
    write_metadata_variants_summary,
)
from football_pipeline.stage_contracts import DistributionStageResult


def run_distribution_pipeline(
    orchestrator: Any,
    *,
    job_id: str,
    debug_dir: Path,
    publishing_stage_result: Any,
    candidate_stage_result: Any,
) -> DistributionStageResult:
    publishing_result = publishing_stage_result.artifacts.get("publishing_result", {})
    metadata_variants = orchestrator._build_distribution_stage_metadata_variants(
        publishing_result=publishing_result,
        event_typing_summary=candidate_stage_result.artifacts.get("event_typing_summary", {}),
    )
    distribution_plan = orchestrator._build_distribution_stage_plan(
        metadata_variants=metadata_variants,
        publishing_result=publishing_result,
    )
    distribution_history = orchestrator._build_distribution_stage_history(
        distribution_plan=distribution_plan,
        publishing_result=publishing_result,
    )

    write_metadata_variants_summary(debug_dir / "metadata_variants_summary.json", metadata_variants)
    write_distribution_planning_summary(debug_dir / "distribution_planning_summary.json", distribution_plan)
    write_distribution_history_summary(debug_dir / "distribution_history_summary.json", distribution_history)

    entries = distribution_plan.get("distribution_entries", []) if isinstance(distribution_plan, dict) else []
    return DistributionStageResult(
        stage_name="distribution",
        status="completed" if distribution_plan else "skipped",
        truth_source=publishing_stage_result.truth_source if distribution_plan else "unknown",
        summary_path=str(debug_dir / "distribution_stage_summary.json"),
        artifacts={
            "metadata_variants": metadata_variants,
            "distribution_plan": distribution_plan,
            "distribution_history": distribution_history,
        },
        distribution_entries=entries,
    )
