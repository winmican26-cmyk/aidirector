from __future__ import annotations

from copy import deepcopy
from typing import Any

from football_pipeline.long_form_planner import LONG_FORM_PHASES


def build_long_form_sequence(
    *,
    plan: dict[str, Any],
    config: Any,
) -> dict[str, Any]:
    selected = [deepcopy(item) for item in plan.get("selected_clips", [])]
    if not selected:
        return {
            "variant_name": plan.get("variant_name"),
            "segments": [],
            "total_duration_sec": 0.0,
            "blockers": list(plan.get("blockers", [])) or ["long_form_plan_empty"],
            "warnings": list(plan.get("warnings", [])),
        }

    phase_lookup = {
        phase["phase_name"]: [deepcopy(item) for item in phase.get("clips", [])]
        for phase in plan.get("phases", [])
    }

    ordered_segments: list[dict[str, Any]] = []
    for phase_name in LONG_FORM_PHASES:
        phase_clips = phase_lookup.get(phase_name, [])
        ordered_segments.extend(_order_phase_clips(phase_name, phase_clips))

    ordered_segments = _enforce_repetition_penalties(ordered_segments)
    ordered_segments = _enforce_event_type_run_limit(ordered_segments)
    ordered_segments = _apply_duration_control(ordered_segments, config)
    # RG-Q3: Final merge to prevent overlap duplication after duration adjustments
    ordered_segments = _merge_overlapping_segments(ordered_segments)
    total_duration = round(sum(float(item.get("long_form_duration_sec", 0.0) or 0.0) for item in ordered_segments), 3)

    blockers: list[str] = []
    warnings = list(plan.get("warnings", []))
    if total_duration < 180.0:
        blockers.append("long_form_duration_below_minimum_watchable_threshold")
    if total_duration < float(config.long_form_target_duration_min_sec):
        warnings.append("long_form_duration_below_target_range")
    if total_duration > float(config.long_form_target_duration_max_sec):
        warnings.append("long_form_duration_above_target_range")

    return {
        "variant_name": plan.get("variant_name"),
        "segments": ordered_segments,
        "total_duration_sec": total_duration,
        "blockers": blockers,
        "warnings": warnings,
    }


def _order_phase_clips(phase_name: str, phase_clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if phase_name == "opening":
        return sorted(phase_clips, key=lambda item: (-float(item.get("planner_score", 0.0) or 0.0), float(item.get("source_start_sec", 0.0) or 0.0)))
    if phase_name == "key_events":
        return sorted(
            phase_clips,
            key=lambda item: (
                -float(item.get("event_importance", 0.0) or 0.0),
                float(item.get("source_start_sec", 0.0) or 0.0),
            ),
        )
    return sorted(phase_clips, key=lambda item: float(item.get("source_start_sec", 0.0) or 0.0))


def _enforce_repetition_penalties(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(segments) < 2:
        return segments
    reordered = list(segments)
    for idx in range(1, len(reordered)):
        prev = reordered[idx - 1]
        current = reordered[idx]
        if (
            prev.get("caption_cluster") == current.get("caption_cluster")
            and prev.get("camera_cluster") == current.get("camera_cluster")
        ):
            swap_idx = _find_better_swap_candidate(reordered, idx, prev)
            if swap_idx is not None:
                reordered[idx], reordered[swap_idx] = reordered[swap_idx], reordered[idx]
    return reordered


def _enforce_event_type_run_limit(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(segments) < 3:
        return segments
    reordered = list(segments)
    idx = 2
    while idx < len(reordered):
        a = reordered[idx - 2]
        b = reordered[idx - 1]
        c = reordered[idx]
        if a.get("event_type") == b.get("event_type") == c.get("event_type"):
            swap_idx = _find_distinct_event_swap(reordered, idx)
            if swap_idx is not None:
                reordered[idx], reordered[swap_idx] = reordered[swap_idx], reordered[idx]
        idx += 1
    return reordered


def _apply_duration_control(segments: list[dict[str, Any]], config: Any) -> list[dict[str, Any]]:
    adjusted = [deepcopy(item) for item in segments]
    max_target = float(config.long_form_target_duration_max_sec)
    min_target = float(config.long_form_target_duration_min_sec)
    total_duration = sum(float(item.get("long_form_duration_sec", 0.0) or 0.0) for item in adjusted)

    trim_priority = {"opening": 0, "key_events": 1, "closing_moments": 1, "first_half_build": 2, "second_half_narrative": 2}
    while total_duration > max_target and adjusted:
        trimmable = sorted(
            adjusted,
            key=lambda item: (
                trim_priority.get(str(item.get("phase") or ""), 3),
                -float(item.get("long_form_duration_sec", 0.0) or 0.0),
            ),
            reverse=True,
        )
        changed = False
        for item in trimmable:
            current_duration = float(item.get("long_form_duration_sec", 0.0) or 0.0)
            if current_duration <= 32.0:
                continue
            reduction = min(10.0, total_duration - max_target)
            item["long_form_duration_sec"] = round(current_duration - reduction, 3)
            item["long_form_end_sec"] = round(float(item.get("long_form_start_sec", 0.0) or 0.0) + item["long_form_duration_sec"], 3)
            total_duration -= reduction
            changed = True
            break
        if not changed:
            break

    if total_duration < min_target:
        growable = sorted(
            adjusted,
            key=lambda item: (
                0 if str(item.get("phase") or "") in {"first_half_build", "second_half_narrative", "closing_moments"} else 1,
                float(item.get("planner_score", 0.0) or 0.0),
            ),
            reverse=True,
        )
        for item in growable:
            if total_duration >= min_target:
                break
            current_duration = float(item.get("long_form_duration_sec", 0.0) or 0.0)
            growth = min(18.0, min_target - total_duration)
            item["long_form_duration_sec"] = round(current_duration + growth, 3)
            item["long_form_end_sec"] = round(float(item.get("long_form_start_sec", 0.0) or 0.0) + item["long_form_duration_sec"], 3)
            total_duration += growth
    return adjusted


def _find_better_swap_candidate(segments: list[dict[str, Any]], start_idx: int, previous: dict[str, Any]) -> int | None:
    for idx in range(start_idx + 1, len(segments)):
        candidate = segments[idx]
        if candidate.get("caption_cluster") != previous.get("caption_cluster") or candidate.get("camera_cluster") != previous.get("camera_cluster"):
            return idx
    return None


def _find_distinct_event_swap(segments: list[dict[str, Any]], start_idx: int) -> int | None:
    repeated_type = segments[start_idx].get("event_type")
    for idx in range(start_idx + 1, len(segments)):
        if segments[idx].get("event_type") != repeated_type:
            return idx
    return None


def _merge_overlapping_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    RG-Q3: Merges segments that overlap in source time to prevent repetitive playback.
    """
    if not segments:
        return segments
    
    # Sort primarily by source start time for global merging
    sorted_by_time = sorted(segments, key=lambda x: float(x.get("long_form_start_sec", 0.0) or 0.0))
    
    merged: list[dict[str, Any]] = []
    
    for current in sorted_by_time:
        if not merged:
            merged.append(current)
            continue
        
        last = merged[-1]
        last_end = float(last.get("long_form_end_sec", 0.0) or 0.0)
        curr_start = float(current.get("long_form_start_sec", 0.0) or 0.0)
        curr_end = float(current.get("long_form_end_sec", 0.0) or 0.0)
        
        # Check for overlap (with a small 0.5s tolerance)
        if curr_start < last_end - 0.5:
            # Overlap detected. Extend the last segment.
            new_end = max(last_end, curr_end)
            last["long_form_end_sec"] = round(new_end, 3)
            last["long_form_duration_sec"] = round(new_end - float(last["long_form_start_sec"]), 3)
            # Combine captions if they are different
            if current.get("caption_text") and current.get("caption_text") not in last.get("caption_text", ""):
                last["caption_text"] = f"{last.get('caption_text', '')} | {current['caption_text']}".strip(" | ")
        else:
            merged.append(current)
            
    return merged
