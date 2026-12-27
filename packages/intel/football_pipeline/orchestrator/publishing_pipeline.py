from __future__ import annotations

from pathlib import Path
from typing import Any

from football_pipeline.io import write_publishing_metadata_summary
from football_pipeline.stage_contracts import PublishingStageResult


def run_publishing_pipeline(
    orchestrator: Any,
    *,
    debug_dir: Path,
    render_stage_result: Any,
    candidate_stage_result: Any,
) -> PublishingStageResult:
    publishing_result = orchestrator._build_publishing_stage_package(
        final_export_manifest=render_stage_result.artifacts.get("final_export_manifest", {}),
        render_output_registry=render_stage_result.artifacts.get("render_output_registry", {}),
        caption_result=render_stage_result.artifacts.get("caption_result", {}),
        event_typing_summary=candidate_stage_result.artifacts.get("event_typing_summary", {}),
    )
    summary_path = debug_dir / "publishing_stage_summary.json"
    write_publishing_metadata_summary(summary_path, publishing_result)
    return PublishingStageResult(
        stage_name="publishing",
        status="completed",
        truth_source=render_stage_result.truth_source,
        summary_path=str(summary_path),
        artifacts={"publishing_result": publishing_result},
        publish_ready_count=publishing_result.get("manifest", {}).get("publish_ready_count", 0),
    )
