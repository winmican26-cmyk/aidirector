from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from football_pipeline.io import write_long_form_summary
from football_pipeline.long_form_planner import build_long_form_plan, merge_long_form_catalog
from football_pipeline.long_form_render import render_long_form_variants
from football_pipeline.long_form_sequence_engine import build_long_form_sequence
from football_pipeline.long_form_summary import build_long_form_summary
from football_pipeline.stage_contracts import LongFormStageResult

logger = logging.getLogger("omegaclips.long_form_pipeline")


def run_long_form_pipeline(
    orchestrator: Any,
    *,
    file_path: Path,
    job_dir: Path,
    debug_dir: Path,
    candidate_stage_result: Any,
    render_stage_result: Any,
    publishing_stage_result: Any,
    distribution_stage_result: Any,
) -> LongFormStageResult:
    if not orchestrator.cfg.long_form_enabled:
        summary = {
            "variants": [],
            "variant_count": 0,
            "honest_limits": "Long-form generation disabled by config.",
            "blockers": ["long_form_disabled_by_config"],
        }
        write_long_form_summary(debug_dir / "long_form_summary.json", summary)
        return LongFormStageResult(
            stage_name="long_form_generation",
            status="skipped",
            truth_source="unknown",
            summary_path=str(debug_dir / "long_form_summary.json"),
            artifacts={"long_form_summary": summary},
            blockers=["long_form_disabled_by_config"],
        )

    truth_source = str(
        render_stage_result.truth_source
        or publishing_stage_result.truth_source
        or distribution_stage_result.truth_source
        or "unknown"
    )

    clip_catalog = merge_long_form_catalog(
        render_plan_result=render_stage_result.artifacts.get("render_plan_result", {}),
        render_exec_result=render_stage_result.artifacts.get("render_exec_result", {}),
        event_typing_summary=candidate_stage_result.artifacts.get("event_typing_summary", {}),
        highlight_packaging_summary=candidate_stage_result.artifacts.get("highlight_packaging_summary", {}),
    )

    # If the rendered-clip catalog is empty (e.g. all short clips failed or ran in
    # synthetic mode), fall back to the source-video assembler which cuts directly
    # from the original file using packaged_events.
    if not clip_catalog:
        logger.warning(
            "long_form: rendered clip catalog is empty — falling back to source-video assembler"
        )
        return _fallback_source_assembler(
            orchestrator=orchestrator,
            file_path=file_path,
            job_dir=job_dir,
            debug_dir=debug_dir,
            candidate_stage_result=candidate_stage_result,
            truth_source=truth_source,
        )

    planner_outputs = [
        build_long_form_plan(
            clip_catalog=clip_catalog,
            match_duration_sec=float(candidate_stage_result.artifacts.get("match_duration_sec", 0.0) or 0.0) or 1.0,
            config=orchestrator.cfg,
            variant_name="narrative_balanced" if idx == 0 else "high_impact",
        )
        for idx in range(int(orchestrator.cfg.long_form_variant_count))
    ]

    # If every plan returned the insufficient-clips blocker, fall back too.
    all_blocked = all(
        "insufficient_high_confidence_clips_for_long_form" in p.get("blockers", [])
        for p in planner_outputs
    )
    if all_blocked:
        logger.warning(
            "long_form: all planner variants blocked (insufficient clips) — "
            "falling back to source-video assembler"
        )
        return _fallback_source_assembler(
            orchestrator=orchestrator,
            file_path=file_path,
            job_dir=job_dir,
            debug_dir=debug_dir,
            candidate_stage_result=candidate_stage_result,
            truth_source=truth_source,
        )

    sequence_outputs = [
        build_long_form_sequence(plan=planner_output, config=orchestrator.cfg)
        for planner_output in planner_outputs
    ]
    render_outputs = render_long_form_variants(
        source_video_path=file_path,
        sequence_results=sequence_outputs,
        output_dir=job_dir / "long_form",
        config=orchestrator.cfg,
    )
    summary = build_long_form_summary(
        source_video_path=file_path,
        planner_outputs=planner_outputs,
        sequence_outputs=sequence_outputs,
        render_outputs=render_outputs.get("variant_outputs", []),
    )
    write_long_form_summary(debug_dir / "long_form_summary.json", summary)

    blockers = list(render_outputs.get("blockers", []))
    variant_outputs = list(render_outputs.get("variant_outputs", []))
    successful_outputs = [item for item in variant_outputs if not item.get("blockers")]
    return LongFormStageResult(
        stage_name="long_form_generation",
        status="completed" if len(successful_outputs) == int(orchestrator.cfg.long_form_variant_count) else "blocked",
        truth_source=truth_source,
        summary_path=str(debug_dir / "long_form_summary.json"),
        artifacts={
            "long_form_summary": summary,
            "planner_outputs": planner_outputs,
            "sequence_outputs": sequence_outputs,
        },
        variant_outputs=variant_outputs,
        warnings=[],
        blockers=blockers,
    )


def _fallback_source_assembler(
    *,
    orchestrator: Any,
    file_path: Path,
    job_dir: Path,
    debug_dir: Path,
    candidate_stage_result: Any,
    truth_source: str,
) -> LongFormStageResult:
    """Assemble long-form directly from the source video when rendered clips are unavailable."""
    from football_pipeline.long_form_match_assembly import assemble_long_form_match

    # packaged_events is a direct field on CandidateStageResult, not in artifacts
    packaged_events: list[dict] = list(getattr(candidate_stage_result, "packaged_events", []))
    if not packaged_events:
        # Secondary: try highlight_packaging_summary stored in artifacts
        packaged_events = candidate_stage_result.artifacts.get(
            "highlight_packaging_summary", {}
        ).get("events", [])

    lf_result = assemble_long_form_match(
        source_video_path=str(file_path),
        packaged_events=packaged_events,
        config=orchestrator.cfg,
        output_dir=job_dir / "long_form",
        job_dir=str(job_dir),
    )

    summary = {
        "variants": [lf_result],
        "variant_count": 1,
        "honest_limits": "Assembled directly from source video (short-clip catalog was empty).",
        "blockers": lf_result.get("blockers", []),
        "warnings": lf_result.get("warnings", []),
    }
    write_long_form_summary(debug_dir / "long_form_summary.json", summary)

    output_path = lf_result.get("output_path", "")
    blockers = lf_result.get("blockers", [])
    variant_output = {
        "output_path": output_path,
        "output_exists": lf_result.get("output_exists", False),
        "duration_seconds": lf_result.get("duration_seconds", 0.0),
        "segment_count": lf_result.get("segment_count", 0),
        "blockers": blockers,
        "warnings": lf_result.get("warnings", []),
        "variant_name": "source_assembly_fallback",
    }
    return LongFormStageResult(
        stage_name="long_form_generation",
        status="completed" if output_path and not blockers else "blocked",
        truth_source=truth_source,
        summary_path=str(debug_dir / "long_form_summary.json"),
        artifacts={"long_form_summary": summary},
        variant_outputs=[variant_output],
        warnings=lf_result.get("warnings", []),
        blockers=blockers,
    )
