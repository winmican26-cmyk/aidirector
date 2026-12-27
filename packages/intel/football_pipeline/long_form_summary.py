from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from football_pipeline.io import write_json


def build_long_form_summary(
    *,
    source_video_path: str | Path,
    planner_outputs: list[dict[str, Any]],
    sequence_outputs: list[dict[str, Any]],
    render_outputs: list[dict[str, Any]],
) -> dict[str, Any]:
    variants: list[dict[str, Any]] = []
    truth_counter: Counter[str] = Counter()
    event_counter: Counter[str] = Counter()
    for plan, sequence, rendered in zip(planner_outputs, sequence_outputs, render_outputs):
        selected = list(plan.get("selected_clips", []))
        for clip in selected:
            truth_counter[str(clip.get("truth_source") or "unknown")] += 1
            event_counter[str(clip.get("event_type") or "unresolved_or_ambiguous_action")] += 1
        phases = [
            {
                "phase_name": phase.get("phase_name"),
                "clip_count": len(phase.get("clips", [])),
                "estimated_duration_sec": float(phase.get("estimated_duration_sec", 0.0) or 0.0),
            }
            for phase in plan.get("phases", [])
        ]
        variants.append(
            {
                "variant_name": plan.get("variant_name"),
                "output_path": rendered.get("output_path"),
                "output_filename": rendered.get("output_filename"),
                "clip_count": len(selected),
                "duration_sec": float(rendered.get("duration_sec", sequence.get("total_duration_sec", 0.0)) or 0.0),
                "phases_breakdown": phases,
                "event_distribution": dict(Counter(str(item.get("event_type") or "unresolved_or_ambiguous_action") for item in selected)),
                "quality_score": round(_variant_quality_score(selected, rendered, sequence), 4),
                "truth_state_aggregation": dict(Counter(str(item.get("truth_source") or "unknown") for item in selected)),
                "sequence_warnings": list(sequence.get("warnings", [])),
                "render_blockers": list(rendered.get("blockers", [])),
            }
        )

    variant_differences = _build_variant_differences(planner_outputs)
    return {
        "source_video_path": str(source_video_path),
        "variant_count": len(variants),
        "variants": variants,
        "event_distribution": dict(event_counter),
        "truth_state_aggregation": dict(truth_counter),
        "variant_differences": variant_differences,
        "honest_limits": (
            "No true commentary generation. No semantic storytelling. "
            "Long-form output depends on clip quality, upstream event detection, and real source material."
        ),
    }


def write_long_form_summary(path: str | Path, summary: dict[str, Any]) -> None:
    write_json(path, summary)


def _variant_quality_score(selected: list[dict[str, Any]], rendered: dict[str, Any], sequence: dict[str, Any]) -> float:
    if not selected:
        return 0.0
    avg_clip_quality = sum(float(item.get("render_qc_score_v2", 0.0) or 0.0) for item in selected) / max(len(selected), 1)
    duration = float(rendered.get("duration_sec", sequence.get("total_duration_sec", 0.0)) or 0.0)
    duration_score = 1.0 if 420.0 <= duration <= 600.0 else max(0.0, 1.0 - (abs(duration - 510.0) / 300.0))
    blocker_penalty = 0.2 if rendered.get("blockers") else 0.0
    warning_penalty = min(0.15, len(sequence.get("warnings", [])) * 0.05)
    return max(0.0, avg_clip_quality * 0.7 + duration_score * 0.3 - blocker_penalty - warning_penalty)


def _build_variant_differences(planner_outputs: list[dict[str, Any]]) -> dict[str, Any]:
    if len(planner_outputs) < 2:
        return {
            "selection_overlap_ratio": 1.0,
            "unique_to_variant_1": [],
            "unique_to_variant_2": [],
            "difference_summary": "Only one long-form variant was generated.",
        }
    first = {str(item.get("candidate_key") or "") for item in planner_outputs[0].get("selected_clips", []) if item.get("candidate_key")}
    second = {str(item.get("candidate_key") or "") for item in planner_outputs[1].get("selected_clips", []) if item.get("candidate_key")}
    union = first | second
    overlap = first & second
    overlap_ratio = len(overlap) / max(len(union), 1)
    return {
        "selection_overlap_ratio": round(overlap_ratio, 4),
        "unique_to_variant_1": sorted(first - second),
        "unique_to_variant_2": sorted(second - first),
        "difference_summary": (
            "Variant 1 stays more balanced across narrative phases. "
            "Variant 2 leans harder into high-impact moments and tighter pacing."
        ),
    }
