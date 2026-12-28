from __future__ import annotations

from pathlib import Path
from typing import Any

from football_pipeline.caption_intelligence_summary import build_caption_intelligence_summary
from football_pipeline.io import (
    write_caption_generation_summary,
    write_caption_intelligence_summary,
    write_final_render_plan_summary,
    write_render_execution_summary,
    write_render_output_registry_summary,
    write_render_validation_summary,
    write_smart_crop_framing_summary,
    write_render_composition_summary,
)
from football_pipeline.stage_contracts import RenderStageResult


def run_render_pipeline(
    orchestrator: Any,
    *,
    file_path: Path,
    job_id: str,
    debug_dir: Path,
    candidate_stage_result: Any,
    watermark_text: str | None = None,
) -> RenderStageResult:
    packaged_events = candidate_stage_result.packaged_events; print(f"RENDER_DIAG packaged={len(packaged_events)} first={packaged_events[:2]!r}", flush=True)
    event_typing_summary = candidate_stage_result.artifacts.get("event_typing_summary", {})
    highlight_packaging_summary = candidate_stage_result.artifacts.get("highlight_packaging_summary", {})

    smart_crop_result = orchestrator._build_render_stage_smart_crop(
        packaged_events=packaged_events,
        event_typing_summary=event_typing_summary,
    )
    write_smart_crop_framing_summary(debug_dir / "smart_crop_framing_summary.json", smart_crop_result)

    render_comp_result = orchestrator._build_render_stage_composition(
        packaged_events=packaged_events,
        smart_crop_result=smart_crop_result,
        event_typing_summary=event_typing_summary,
    )
    write_render_composition_summary(debug_dir / "render_composition_summary.json", render_comp_result)

    caption_result = orchestrator._build_render_stage_captions(
        packaged_events=packaged_events,
        event_typing_summary=event_typing_summary,
        highlight_packaging_summary=highlight_packaging_summary,
        smart_crop_result=smart_crop_result,
        render_comp_result=render_comp_result,
    )
    write_caption_generation_summary(debug_dir / "caption_generation_summary.json", caption_result)
    caption_intelligence_summary = build_caption_intelligence_summary(caption_result, config=orchestrator.cfg)
    write_caption_intelligence_summary(debug_dir / "caption_intelligence_summary.json", caption_intelligence_summary)

    render_plan_result = orchestrator._build_render_stage_plan(
        packaged_events=packaged_events,
        smart_crop_result=smart_crop_result,
        render_comp_result=render_comp_result,
        caption_result=caption_result,
        event_typing_summary=event_typing_summary,
    )
    write_final_render_plan_summary(debug_dir / "final_render_plan_summary.json", render_plan_result)

    render_exec_result = orchestrator._execute_render_stage_plan(
        render_plan_result=render_plan_result,
        file_path=file_path,
        watermark_text=watermark_text,
    )
    write_render_execution_summary(debug_dir / "render_execution_summary.json", render_exec_result); print(f"RENDER_DIAG plan={str(render_plan_result)[:2000]!r} exec={str(render_exec_result)[:4000]!r}", flush=True)

    final_export_manifest = orchestrator._build_render_stage_export_manifest(
        render_plan_result=render_plan_result,
        job_id=job_id,
    )
    render_output_registry = orchestrator._build_render_stage_output_registry(
        render_exec_result=render_exec_result,
        job_id=job_id,
    )
    write_render_output_registry_summary(debug_dir / "render_output_registry_summary.json", render_output_registry)

    render_validation_summary = {
        "summary": {
            "total_execution_results": len(render_exec_result.get("execution_results", [])),
            "succeeded": sum(
                1
                for item in render_exec_result.get("execution_results", [])
                if item.get("render_execution_status") in {"render_succeeded", "render_succeeded_with_warnings"}
            ),
        }
    }
    write_render_validation_summary(debug_dir / "render_validation_summary.json", render_validation_summary)

    output_files = [
        str(Path(item.get("output_file_path", "")))
        for item in render_exec_result.get("execution_results", [])
        if item.get("output_file_exists") and item.get("output_file_path")
    ]
    rendered_clip_count = len(output_files)
    return RenderStageResult(
        stage_name="render",
        status="completed" if rendered_clip_count or render_exec_result.get("execution_results") else "blocked",
        truth_source=candidate_stage_result.truth_source,
        summary_path=str(debug_dir / "render_stage_summary.json"),
        artifacts={
            "smart_crop_result": smart_crop_result,
            "render_comp_result": render_comp_result,
            "caption_result": caption_result,
            "caption_intelligence_summary": caption_intelligence_summary,
            "render_plan_result": render_plan_result,
            "render_exec_result": render_exec_result,
            "final_export_manifest": final_export_manifest,
            "render_output_registry": render_output_registry,
            "render_validation_summary": render_validation_summary,
        },
        output_files=output_files,
        rendered_clip_count=rendered_clip_count,
        blockers=[] if rendered_clip_count or render_exec_result.get("execution_results") else ["render_stage_produced_no_outputs"],
    )
