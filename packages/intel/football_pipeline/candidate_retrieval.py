from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_candidate_retrieval_groups(
    *,
    build_up_event_summary: dict[str, Any],
    dribble_sequence_summary: dict[str, Any],
    roster_context_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    if not config.candidate_retrieval_enabled:
        return {
            "candidate_retrieval_groups": [],
            "ungrouped_events": [],
            "blockers": [{"reason": "candidate_retrieval_disabled"}],
        }

    context_by_group = {
        str(item.get("linked_actor_group_id") or ""): item
        for item in roster_context_summary.get("linked_actor_contexts", [])
    }
    grouped: dict[str, dict[str, Any]] = {}
    ungrouped_events: list[dict[str, Any]] = []

    def _candidate_key(context: dict[str, Any]) -> tuple[str | None, str]:
        roster_candidates = context.get("roster_candidates") or []
        if config.group_by_roster_candidate and roster_candidates:
            candidate = roster_candidates[0]
            return str(candidate.get("candidate_id") or ""), "roster_candidate"
        if (
            config.group_by_side_plus_cue_when_no_roster_candidate
            and context.get("likely_team_side")
            and context.get("jersey_cue")
        ):
            return f"{context.get('likely_team_side')}__cue_{context.get('jersey_cue')}", "side_plus_cue"
        return None, "none"

    def _append_event(item: dict[str, Any], *, event_type: str, rendered_path: str | None, event_index: int) -> None:
        linked = item.get("linked_actor_metadata") or {}
        context = linked.get("roster_context_metadata") or context_by_group.get(str(linked.get("linked_actor_group_id") or ""))
        if not context:
            ungrouped_events.append(
                {
                    "asset": item.get("asset"),
                    "event_type": event_type,
                    "event_index": event_index,
                    "reason": "missing_roster_context_for_candidate_retrieval",
                }
            )
            return
        if float(context.get("side_confidence", 0.0) or 0.0) < float(config.candidate_retrieval_min_confidence):
            ungrouped_events.append(
                {
                    "asset": item.get("asset"),
                    "event_type": event_type,
                    "event_index": event_index,
                    "reason": "candidate_retrieval_confidence_below_threshold",
                }
            )
            return
        candidate_key, key_mode = _candidate_key(context)
        if not candidate_key:
            ungrouped_events.append(
                {
                    "asset": item.get("asset"),
                    "event_type": event_type,
                    "event_index": event_index,
                    "reason": "no_candidate_identity_key_available",
                }
            )
            return
        bucket = grouped.setdefault(
            candidate_key,
            {
                "candidate_key": candidate_key,
                "key_mode": key_mode,
                "supporting_side": context.get("likely_team_side"),
                "supporting_jersey_cue": context.get("jersey_cue"),
                "supporting_roster_candidate": (context.get("roster_candidates") or [None])[0],
                "retrieval_confidence_context": {
                    "side_confidence": context.get("side_confidence"),
                    "jersey_cue_confidence": context.get("jersey_cue_confidence"),
                },
                "associated_clips": [],
                "event_types": [],
                "rationale": (
                    f"Grouped clips under {candidate_key} using {key_mode} retrieval from linked actor context."
                ),
            },
        )
        if len(bucket["associated_clips"]) >= int(config.max_retrieved_clips_per_candidate):
            ungrouped_events.append(
                {
                    "asset": item.get("asset"),
                    "event_type": event_type,
                    "event_index": event_index,
                    "reason": "max_retrieved_clips_per_candidate_reached",
                }
            )
            return
        bucket["associated_clips"].append(
            {
                "asset": item.get("asset"),
                "event_type": event_type,
                "event_index": event_index,
                "linked_actor_group_id": linked.get("linked_actor_group_id"),
                "output_path": rendered_path,
                "roster_context_metadata": context,
            }
        )
        if event_type not in bucket["event_types"]:
            bucket["event_types"].append(event_type)

    for item in build_up_event_summary.get("build_up_candidates", []):
        _append_event(
            item,
            event_type="build_up_candidate",
            rendered_path=str(item.get("rendered_output_path") or ((item.get("rendered_output_metadata") or {}).get("captioned_output_path")) or ""),
            event_index=int((item.get("downstream_event_used") or {}).get("event_index", 0) or 0),
        )
    for item in dribble_sequence_summary.get("dribble_sequences", []):
        _append_event(
            item,
            event_type="dribble_sequence_candidate",
            rendered_path=str(item.get("rendered_output_path") or ((item.get("rendered_output_metadata") or {}).get("captioned_output_path")) or ""),
            event_index=int(item.get("event_index", 0) or 0),
        )

    groups = sorted(
        grouped.values(),
        key=lambda item: (
            str(item.get("candidate_key") or ""),
            str(item.get("supporting_side") or ""),
        ),
    )
    for group in groups:
        group["associated_clips"].sort(
            key=lambda item: (
                str(item.get("asset") or ""),
                str(item.get("event_type") or ""),
                int(item.get("event_index", 0) or 0),
            )
        )
    ungrouped_events.sort(
        key=lambda item: (
            str(item.get("asset") or ""),
            str(item.get("event_type") or ""),
            int(item.get("event_index", 0) or 0),
            str(item.get("reason") or ""),
        )
    )
    return {
        "candidate_retrieval_groups": groups,
        "ungrouped_events": ungrouped_events,
        "blockers": [
            {
                "asset": item.get("asset"),
                "event_type": item.get("event_type"),
                "event_index": item.get("event_index"),
                "reason": item.get("reason"),
            }
            for item in ungrouped_events
        ],
    }
