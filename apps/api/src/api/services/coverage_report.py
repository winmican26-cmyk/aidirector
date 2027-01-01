"""Coverage report computed from a JobView and its persisted DirectorPlan."""

from __future__ import annotations

from collections import Counter
from typing import Any


def _items(view: Any, name: str) -> list[Any]:
    value = view.get(name) if isinstance(view, dict) else getattr(view, name, None)
    return list(value or [])


def _get(item: Any, name: str, default: Any = None) -> Any:
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)


def _stage_coverage(stage: Any) -> dict[str, Any]:
    detected = list(_get(stage, "detected_events", []) or [])
    included = list(_get(stage, "included_events", []) or [])
    dropped = list(_get(stage, "dropped_events", []) or [])

    def counts(events: list[Any]) -> dict[str, int]:
        return dict(
            sorted(
                Counter(str(_get(event, "event_type") or "unknown") for event in events).items()
            )
        )

    return {
        "detected": len(detected),
        "included": len(included),
        "dropped": len(dropped),
        "detected_by_type": counts(detected),
        "included_by_type": counts(included),
        "dropped_by_type": counts(dropped),
        "detected_events": detected,
        "included_events": included,
        "dropped_events": dropped,
        "maximum_clips": _get(stage, "maximum_clips"),
        "maximum_outputs": _get(stage, "maximum_outputs"),
        "target_duration_s": _get(stage, "target_duration_s"),
        "planned_duration_s": _get(stage, "planned_duration_s"),
    }


def build_coverage_report(view: Any) -> dict[str, Any]:
    scenes = _items(view, "scenes")
    candidates = _items(view, "candidates")
    render_jobs = _items(view, "render_jobs")
    render_outputs = _items(view, "render_outputs")
    exports = _items(view, "exports")

    output_to_render = {
        str(_get(output, "id")): str(_get(output, "render_job_id"))
        for output in render_outputs
    }
    ready_render_ids = {
        output_to_render[str(_get(export, "render_output_id"))]
        for export in exports
        if _get(export, "export_status") in {"uploaded", "published"}
        and str(_get(export, "render_output_id")) in output_to_render
    }
    ready_candidate_ids = {
        str(_get(render, "candidate_id"))
        for render in render_jobs
        if str(_get(render, "id")) in ready_render_ids and _get(render, "candidate_id")
    }
    uncovered = [
        {
            "candidate_id": str(_get(candidate, "id")),
            "reason": (
                "export_not_persisted"
                if any(
                    str(_get(render, "candidate_id")) == str(_get(candidate, "id"))
                    for render in render_jobs
                )
                else "not_in_render_plan"
            ),
        }
        for candidate in candidates
        if str(_get(candidate, "id")) not in ready_candidate_ids
    ]

    intervals = sorted(
        (
            float(_get(candidate, "start_s", _get(candidate, "t_start", 0)) or 0),
            float(_get(candidate, "end_s", _get(candidate, "t_end", 0)) or 0),
        )
        for candidate in candidates
        if float(_get(candidate, "end_s", _get(candidate, "t_end", 0)) or 0)
        > float(_get(candidate, "start_s", _get(candidate, "t_start", 0)) or 0)
    )
    covered_s = 0.0
    current_start = current_end = None
    for start, end in intervals:
        if current_start is None:
            current_start, current_end = start, end
        elif start <= current_end:
            current_end = max(current_end, end)
        else:
            covered_s += current_end - current_start
            current_start, current_end = start, end
    if current_start is not None:
        covered_s += current_end - current_start

    upload = _get(view, "upload")
    duration = _get(upload, "duration_s") if upload else None
    scene_event_types = Counter(
        str(_get(scene, "event_type") or _get(scene, "kind") or "unknown") for scene in scenes
    )
    plan = _get(view, "director_plan")
    persisted_coverage = _get(plan, "event_coverage", {}) if plan else {}
    coverage = {
        stage_name: _stage_coverage(_get(persisted_coverage, stage_name, {}))
        for stage_name in ("short_form", "long_form")
    }

    return {
        "job_id": str(_get(view, "job_id") or _get(_get(view, "job"), "id") or ""),
        "status": str(_get(view, "status") or _get(_get(view, "job"), "status") or ""),
        "scenes": len(scenes),
        "candidates": len(candidates),
        "variants": len(_items(view, "variants")),
        "render_jobs": len(render_jobs),
        "render_outputs": len(render_outputs),
        "exports": len(exports),
        "ready_candidates": len(ready_candidate_ids),
        "uncovered_candidates": uncovered,
        "candidate_timeline_covered_s": round(covered_s, 3),
        "source_duration_s": duration,
        "timeline_coverage_pct": round(100.0 * covered_s / duration, 2) if duration else None,
        "scene_event_types": dict(sorted(scene_event_types.items())),
        "event_coverage": coverage,
    }
