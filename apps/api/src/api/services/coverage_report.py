"""Coverage report computed from a JobView (no extra persistence)."""
from __future__ import annotations
from collections import Counter
from typing import Any

def _items(view: Any, name: str) -> list[Any]:
    value = view.get(name) if isinstance(view, dict) else getattr(view, name, None)
    return list(value or [])

def _get(item: Any, name: str, default: Any = None) -> Any:
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)

def build_coverage_report(view: Any) -> dict[str, Any]:
    scenes = _items(view, "scenes")
    candidates = _items(view, "candidates")
    variants = _items(view, "variants")
    render_jobs = _items(view, "render_jobs")
    render_outputs = _items(view, "render_outputs")
    exports = _items(view, "exports")
    ready_candidate_ids = {
        str(_get(job, "candidate_id"))
        for job in render_jobs
        if _get(job, "candidate_id")
        and any(str(_get(out, "render_job_id")) == str(_get(job, "id")) for out in render_outputs)
    }
    uncovered = [
        {"candidate_id": str(_get(c, "id")), "reason": "no_render_output"}
        for c in candidates
        if str(_get(c, "id")) not in ready_candidate_ids
    ]
    intervals = sorted(
        (float(_get(c, "start_s", 0) or 0), float(_get(c, "end_s", 0) or 0))
        for c in candidates
        if float(_get(c, "end_s", 0) or 0) > float(_get(c, "start_s", 0) or 0)
    )
    covered_s = 0.0; cur_start = None; cur_end = None
    for start, end in intervals:
        if cur_start is None:
            cur_start, cur_end = start, end
        elif start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            covered_s += cur_end - cur_start; cur_start, cur_end = start, end
    if cur_start is not None:
        covered_s += cur_end - cur_start
    upload = view.get("upload") if isinstance(view, dict) else getattr(view, "upload", None)
    duration = _get(upload, "duration_s") if upload else None
    event_types = Counter(str(_get(s, "event_type") or "unknown") for s in scenes)
    return {
        "job_id": str(_get(view, "job_id") or _get(_get(view, "job"), "id") or ""),
        "status": str(_get(view, "status") or _get(_get(view, "job"), "status") or ""),
        "scenes": len(scenes),
        "candidates": len(candidates),
        "variants": len(variants),
        "render_jobs": len(render_jobs),
        "render_outputs": len(render_outputs),
        "exports": len(exports),
        "ready_candidates": len(ready_candidate_ids),
        "uncovered_candidates": uncovered,
        "candidate_timeline_covered_s": round(covered_s, 3),
        "source_duration_s": duration,
        "timeline_coverage_pct": round(100.0 * covered_s / duration, 2) if duration else None,
        "scene_event_types": dict(sorted(event_types.items())),
    }
