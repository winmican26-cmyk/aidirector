from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def run_candidate_query(
    candidate_groups: list[dict[str, Any]],
    *,
    candidate_key: str,
    event_type_filter: str | None = None,
    min_confidence: float | None = None,
    config: PipelineConfig,
) -> dict[str, Any]:
    threshold = float(config.candidate_query_min_confidence if min_confidence is None else min_confidence)
    matching_group = next(
        (group for group in candidate_groups if str(group.get("candidate_key") or "") == candidate_key),
        None,
    )
    if matching_group is None:
        return {
            "query_candidate_key": candidate_key,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "min_confidence": threshold,
            },
            "matching_clips_events": [],
            "event_types_returned": [],
            "confidence_context": None,
            "rationale": f"No candidate retrieval group matched key {candidate_key}.",
            "blocker": "candidate_key_not_found",
        }

    confidence_context = matching_group.get("retrieval_confidence_context") or {}
    side_confidence = float(confidence_context.get("side_confidence", 0.0) or 0.0)
    if side_confidence < threshold:
        return {
            "query_candidate_key": candidate_key,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "min_confidence": threshold,
            },
            "matching_clips_events": [],
            "event_types_returned": [],
            "confidence_context": confidence_context,
            "rationale": f"Candidate group {candidate_key} stayed below query confidence threshold {threshold:.3f}.",
            "blocker": "candidate_query_confidence_below_threshold",
        }

    clips = list(matching_group.get("associated_clips", []))
    if event_type_filter and config.candidate_query_allow_event_type_filter:
        clips = [item for item in clips if str(item.get("event_type") or "") == event_type_filter]
    clips.sort(
        key=lambda item: (
            str(item.get("asset") or ""),
            str(item.get("event_type") or ""),
            int(item.get("event_index", 0) or 0),
        )
    )
    clips = clips[: int(config.max_query_results_per_candidate)]
    if not clips:
        return {
            "query_candidate_key": candidate_key,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "min_confidence": threshold,
            },
            "matching_clips_events": [],
            "event_types_returned": [],
            "confidence_context": confidence_context,
            "rationale": f"Candidate key {candidate_key} had no clips after applying the requested filters.",
            "blocker": "candidate_query_no_matching_clips",
        }

    return {
        "query_candidate_key": candidate_key,
        "query_filters_used": {
            "event_type_filter": event_type_filter,
            "min_confidence": threshold,
        },
        "matching_clips_events": clips,
        "event_types_returned": sorted({str(item.get("event_type") or "") for item in clips}),
        "confidence_context": confidence_context,
        "rationale": (
            f"Returned {len(clips)} clips for candidate key {candidate_key}"
            + (f" with event type filter {event_type_filter}." if event_type_filter else ".")
        ),
        "blocker": None,
    }


def build_candidate_query_results(
    candidate_groups: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    if not config.candidate_query_enabled:
        return {
            "query_results": [],
            "blockers": [{"reason": "candidate_query_disabled"}],
        }

    query_specs: list[tuple[str, str | None]] = []
    for group in candidate_groups:
        candidate_key = str(group.get("candidate_key") or "")
        if not candidate_key:
            continue
        query_specs.append((candidate_key, None))
        if config.candidate_query_allow_event_type_filter:
            for event_type in sorted({str(item.get("event_type") or "") for item in group.get("associated_clips", [])}):
                query_specs.append((candidate_key, event_type))

    results = [
        run_candidate_query(
            candidate_groups,
            candidate_key=candidate_key,
            event_type_filter=event_type_filter,
            config=config,
        )
        for candidate_key, event_type_filter in query_specs
    ]
    return {
        "query_results": results,
        "blockers": [
            {
                "query_candidate_key": item.get("query_candidate_key"),
                "reason": item.get("blocker"),
            }
            for item in results
            if item.get("blocker")
        ],
    }
