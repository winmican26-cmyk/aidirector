from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from typing import Any


LONG_FORM_PHASES = [
    "opening",
    "first_half_build",
    "key_events",
    "second_half_narrative",
    "closing_moments",
]


MANDATORY_EVENT_TYPES = {
    "goal",
    "likely_goal_moment",
    "penalty",
    "likely_penalty_kick",
    "red_card",
    "likely_red_card_moment",
}
DIVERSITY_QUOTAS = {
    "likely_save_like_aftermath": 4,
    "likely_dribble_breakthrough": 4,
    "likely_shot_like_action": 6,
    "likely_tackle_action": 4,
    "likely_foul_or_hard_tackle": 4,
    "likely_yellow_card_moment": 4,
    "likely_cutback_or_final_pass": 4,
    "likely_cross_like_delivery": 4,
    "likely_scramble_box_action": 4,
}
EVENT_IMPORTANCE = {
    "likely_goal_moment":              1.0,
    "goal":                            1.0,
    "likely_penalty_kick":             0.95,
    "penalty":                         0.94,
    "likely_red_card_moment":          0.93,
    "red_card":                        0.93,
    "likely_save_like_aftermath":      0.86,
    "likely_keeper_punch_or_claim":    0.82,
    "likely_dribble_breakthrough":     0.80,
    "likely_shot_like_action":         0.78,
    "likely_tackle_action":            0.74,
    "likely_foul_or_hard_tackle":      0.73,
    "likely_aerial_contest":           0.70,
    "likely_cutback_or_final_pass":    0.72,
    "likely_cross_like_delivery":      0.68,
    "likely_scramble_box_action":      0.70,
    "likely_yellow_card_moment":       0.68,
    "likely_corner_kick_restart":      0.62,
    "likely_free_kick_restart":        0.60,
    "likely_clearance_or_reset_touch": 0.52,
    "likely_throw_in_restart":         0.45,
    "likely_goal_kick_restart":        0.44,
    "unresolved_or_ambiguous_action":  0.50,
}


def merge_long_form_catalog(
    *,
    render_plan_result: dict[str, Any],
    render_exec_result: dict[str, Any],
    event_typing_summary: dict[str, Any] | None = None,
    highlight_packaging_summary: dict[str, Any] | None = None,
    query_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    event_lookup = {
        str(item.get("candidate_key") or ""): item
        for item in (event_typing_summary or {}).get("events", [])
        if item.get("candidate_key")
    }
    packaging_lookup = {
        str(item.get("candidate_key") or ""): item
        for item in (highlight_packaging_summary or {}).get("events", [])
        if item.get("candidate_key")
    }
    plan_lookup = {
        str(item.get("render_plan_id") or item.get("candidate_key") or ""): item
        for item in render_plan_result.get("render_plans", [])
        if item.get("render_plan_id") or item.get("candidate_key")
    }
    query_boosts = _build_query_boosts(query_context or {})

    catalog: list[dict[str, Any]] = []
    for execution_entry in render_exec_result.get("execution_results", []):
        status = str(execution_entry.get("render_execution_status") or "render_failed")
        if status not in {"render_succeeded", "render_succeeded_with_warnings"}:
            continue
        key = str(execution_entry.get("render_plan_id") or execution_entry.get("candidate_key") or "")
        plan_entry = plan_lookup.get(key, {})
        candidate_key = str(execution_entry.get("candidate_key") or plan_entry.get("candidate_key") or "")
        event_entry = event_lookup.get(candidate_key, {})
        packaging_entry = packaging_lookup.get(candidate_key, {})
        event_type = (
            str(event_entry.get("event_type_label") or "")
            or str(packaging_entry.get("event_type_label") or "")
            or str(plan_entry.get("event_type_label") or "")
            or "unresolved_or_ambiguous_action"
        )
        caption_primary = str(plan_entry.get("primary_caption_text") or "")
        caption_secondary = str(plan_entry.get("secondary_caption_text") or "")
        caption_text = " ".join(part for part in [caption_primary, caption_secondary] if part).strip()
        source_start = float(plan_entry.get("source_start_sec", 0.0) or 0.0)
        source_end = float(plan_entry.get("source_end_sec", source_start + float(execution_entry.get("output_duration_sec", 0.0) or 0.0)) or source_start)
        peak_sec = float(packaging_entry.get("clip_peak_sec", plan_entry.get("source_end_sec", source_end)) or source_end)
        base_duration = max(4.0, source_end - source_start)
        quality_score = max(
            float(execution_entry.get("render_qc_score_v2", execution_entry.get("render_qc_score", 0.0)) or 0.0),
            float(packaging_entry.get("packaging_quality_score", 0.0) or 0.0),
        )
        catalog.append(
            {
                "candidate_key": candidate_key,
                "render_plan_id": str(plan_entry.get("render_plan_id") or execution_entry.get("render_plan_id") or ""),
                "event_id": str(plan_entry.get("event_id") or ""),
                "event_type": event_type,
                "source_start_sec": source_start,
                "source_end_sec": source_end,
                "peak_sec": peak_sec,
                "base_duration_sec": round(base_duration, 3),
                "output_duration_sec": float(execution_entry.get("output_duration_sec", base_duration) or base_duration),
                "caption_text": caption_text,
                "render_qc_score": float(execution_entry.get("render_qc_score", 0.0) or 0.0),
                "render_qc_score_v2": float(execution_entry.get("render_qc_score_v2", execution_entry.get("render_qc_score", 0.0)) or 0.0),
                "export_priority_score": float(plan_entry.get("export_priority_score", 0.0) or 0.0),
                "packaging_quality_score": float(packaging_entry.get("packaging_quality_score", 0.0) or 0.0),
                "event_type_score": float(event_entry.get("event_type_score", 0.0) or 0.0),
                "audio_present": bool(execution_entry.get("audio_present")),
                "truth_source": str(execution_entry.get("truth_source") or render_exec_result.get("truth_source") or "unknown"),
                "output_file_path": str(execution_entry.get("output_file_path") or ""),
                "query_boost": float(query_boosts.get(candidate_key, 0.0)),
                "camera_cluster": str(plan_entry.get("render_style_profile", {}).get("crop_strategy_label") or "unknown"),
                "caption_cluster": _caption_cluster(caption_text),
            }
        )
    catalog.sort(key=lambda item: (item["source_start_sec"], item["candidate_key"]))
    return catalog


def build_long_form_plan(
    *,
    clip_catalog: list[dict[str, Any]],
    match_duration_sec: float,
    config: Any,
    variant_name: str,
) -> dict[str, Any]:
    filtered = [
        deepcopy(item)
        for item in clip_catalog
        if _is_clip_eligible(item, config)
    ]
    if len(filtered) < int(config.long_form_min_clips):
        return {
            "variant_name": variant_name,
            "phases": [],
            "selected_clips": [],
            "total_estimated_duration_sec": 0.0,
            "blockers": ["insufficient_high_confidence_clips_for_long_form"],
            "warnings": [],
            "honest_limits": _long_form_honest_limits(),
        }

    scored = [_score_clip(item, match_duration_sec, variant_name) for item in filtered]
    scored.sort(key=lambda item: (-float(item["planner_score"]), item["source_start_sec"]))
    phase_allocations = _allocate_phase_buckets(scored, match_duration_sec, variant_name)
    selected = _collect_unique_phase_clips(phase_allocations, config)
    selected = _trim_near_identical_neighbors(selected)

    phase_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in selected:
        phase_map[item["phase"]].append(item)

    phases: list[dict[str, Any]] = []
    total_duration = 0.0
    for phase_name in LONG_FORM_PHASES:
        phase_clips = phase_map.get(phase_name, [])
        for clip in phase_clips:
            expansion = _expanded_window(clip, match_duration_sec, variant_name, phase_name, config)
            clip["long_form_start_sec"] = expansion["start_sec"]
            clip["long_form_end_sec"] = expansion["end_sec"]
            clip["long_form_duration_sec"] = expansion["duration_sec"]
            total_duration += clip["long_form_duration_sec"]
        phases.append(
            {
                "phase_name": phase_name,
                "clips": phase_clips,
                "estimated_duration_sec": round(sum(float(item.get("long_form_duration_sec", 0.0) or 0.0) for item in phase_clips), 3),
            }
        )

    warnings: list[str] = []
    if not any(phase["phase_name"] == "opening" and phase["clips"] for phase in phases):
        warnings.append("opening_hook_not_strongly_supported")
    if not any(phase["phase_name"] == "key_events" and phase["clips"] for phase in phases):
        warnings.append("climax_phase_not_strongly_supported")

    return {
        "variant_name": variant_name,
        "phases": phases,
        "selected_clips": selected,
        "total_estimated_duration_sec": round(total_duration, 3),
        "blockers": [], "coverage": {"mandatory_selected": sum(1 for item in selected if str(item.get("event_type") or "") in MANDATORY_EVENT_TYPES), "event_types": sorted({str(item.get("event_type") or "") for item in selected})},
        "warnings": warnings,
        "honest_limits": _long_form_honest_limits(),
    }


def _is_clip_eligible(item: dict[str, Any], config: Any) -> bool:
    quality = max(float(item.get("render_qc_score_v2", 0.0) or 0.0), float(item.get("packaging_quality_score", 0.0) or 0.0))
    priority = float(item.get("export_priority_score", 0.0) or 0.0)
    return bool(item.get("output_file_path")) and (str(item.get("event_type") or "") in MANDATORY_EVENT_TYPES or str(item.get("event_type") or "") in DIVERSITY_QUOTAS or (quality >= 0.5 and priority >= 0.35))


def _score_clip(item: dict[str, Any], match_duration_sec: float, variant_name: str) -> dict[str, Any]:
    event_type = str(item.get("event_type") or "unresolved_or_ambiguous_action")
    event_importance = EVENT_IMPORTANCE.get(event_type, 0.55)
    timeline_ratio = (float(item.get("source_start_sec", 0.0) or 0.0) / max(match_duration_sec, 1.0))
    narrative_weight = 1.0
    if variant_name == "high_impact":
        narrative_weight += event_importance * 0.25
        if timeline_ratio > 0.7:
            narrative_weight += 0.08
    else:
        if 0.2 <= timeline_ratio <= 0.85:
            narrative_weight += 0.06
    planner_score = (
        event_importance * 0.4
        + float(item.get("export_priority_score", 0.0) or 0.0) * 0.25
        + float(item.get("render_qc_score_v2", 0.0) or 0.0) * 0.2
        + float(item.get("query_boost", 0.0) or 0.0) * 0.1
        + float(item.get("event_type_score", 0.0) or 0.0) * 0.05
    ) * narrative_weight
    scored = deepcopy(item)
    scored["event_importance"] = round(event_importance, 4)
    scored["planner_score"] = round(planner_score, 4)
    return scored


def _allocate_phase_buckets(scored: list[dict[str, Any]], match_duration_sec: float, variant_name: str) -> dict[str, list[dict[str, Any]]]:
    opening = scored[:2]
    late_threshold = max(match_duration_sec * 0.72, match_duration_sec - 900.0)
    closing = [item for item in scored if float(item.get("source_start_sec", 0.0) or 0.0) >= late_threshold][:3]
    key_events = [
        item for item in scored
        if float(item.get("event_importance", 0.0) or 0.0) >= (0.82 if variant_name == "high_impact" else 0.75)
    ][: max(4 if variant_name == "high_impact" else 3, 2)]
    halftime = match_duration_sec / 2.0
    first_half = [
        item
        for item in sorted(scored, key=lambda entry: float(entry.get("source_start_sec", 0.0) or 0.0))
        if float(item.get("source_start_sec", 0.0) or 0.0) < halftime * 0.98
    ][:24]
    second_half = [
        item for item in sorted(scored, key=lambda entry: float(entry.get("source_start_sec", 0.0) or 0.0))
        if float(item.get("source_start_sec", 0.0) or 0.0) >= halftime * 0.98
    ][:24]

    return {
        "opening": [deepcopy(item) for item in opening],
        "first_half_build": [deepcopy(item) for item in first_half],
        "key_events": [deepcopy(item) for item in key_events],
        "second_half_narrative": [deepcopy(item) for item in second_half],
        "closing_moments": [deepcopy(item) for item in closing],
    }


def _collect_unique_phase_clips(phase_allocations: dict[str, list[dict[str, Any]]], config: Any) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    max_clips = max(int(config.long_form_max_clips), 60)
    for phase_name in LONG_FORM_PHASES:
        for item in phase_allocations.get(phase_name, []):
            key = str(item.get("candidate_key") or "")
            if not key or key in seen_keys:
                continue
            item["phase"] = phase_name
            selected.append(item)
            seen_keys.add(key)
            if len(selected) >= max_clips:
                return selected
    return selected


def _trim_near_identical_neighbors(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in selected:
        if cleaned:
            last = cleaned[-1]
            same_camera = last.get("camera_cluster") == item.get("camera_cluster")
            same_caption = last.get("caption_cluster") == item.get("caption_cluster")
            time_gap = abs(float(last.get("source_start_sec", 0.0) or 0.0) - float(item.get("source_start_sec", 0.0) or 0.0))
            if same_camera and same_caption and time_gap < 18.0:
                continue
        cleaned.append(item)
    return cleaned


def _expanded_window(item: dict[str, Any], match_duration_sec: float, variant_name: str, phase_name: str, config: Any) -> dict[str, float]:
    peak_sec = float(item.get("peak_sec", item.get("source_end_sec", 0.0)) or 0.0)
    base_duration = float(item.get("base_duration_sec", 12.0) or 12.0)
    
    # RG-Q3: Use standardized buffer instead of phase-based variance
    buffer = float(config.long_form_buffer_sec)
    
    start_sec = max(0.0, peak_sec - buffer)
    # Ensure we cover at least the base clip duration if the buffer is small
    end_sec = min(match_duration_sec, max(peak_sec + buffer, start_sec + base_duration))
    
    return {
        "start_sec": round(start_sec, 3),
        "end_sec": round(end_sec, 3),
        "duration_sec": round(max(2.0, end_sec - start_sec), 3),
    }


def _build_query_boosts(query_context: dict[str, Any]) -> dict[str, float]:
    boosts: dict[str, float] = {}
    for result in query_context.get("results", []) or []:
        key = str(result.get("candidate_key") or "")
        if not key:
            continue
        boosts[key] = max(boosts.get(key, 0.0), float(result.get("score", 0.0) or 0.0) * 0.05)
    return boosts


def _caption_cluster(text: str) -> str:
    tokens = [token for token in text.lower().split() if len(token) >= 4]
    return " ".join(tokens[:2]) if tokens else "none"


def _long_form_honest_limits() -> str:
    return (
        "No true commentary generation. No semantic storytelling hallucination. "
        "Long-form assembly relies on validated clip anchors, source timing, clip quality, and upstream football detection quality. "
        "It is not equal to a human-edited broadcast recap package."
    )
