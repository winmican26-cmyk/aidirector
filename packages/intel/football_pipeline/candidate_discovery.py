from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def summarize_candidate_groups(
    candidate_groups: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Summarize all candidate identities found in an asset for browsing.

    Takes the candidate retrieval groups and produces a flat, browse-ready
    summary for each candidate key.  This does NOT execute any queries;
    it only describes what identities exist so a user can choose which
    ones to query.
    """
    if not config.candidate_discovery_enabled:
        return {
            "discovered_candidates": [],
            "blockers": [{"reason": "candidate_discovery_disabled"}],
        }

    if not candidate_groups:
        return {
            "discovered_candidates": [],
            "blockers": [{"reason": "no_candidate_groups_available"}],
        }

    summaries: list[dict[str, Any]] = []

    for group in candidate_groups:
        candidate_key = str(group.get("candidate_key") or "")
        if not candidate_key:
            continue

        clips = list(group.get("associated_clips", []))
        clip_count = len(clips)
        event_type_mix = sorted({str(item.get("event_type") or "") for item in clips})
        confidence_context = group.get("retrieval_confidence_context") or {}

        has_dribble = "dribble_sequence_candidate" in event_type_mix
        has_build_up = "build_up_candidate" in event_type_mix

        linked_actor_group_ids = sorted({
            str(item.get("linked_actor_group_id") or "")
            for item in clips
            if item.get("linked_actor_group_id")
        })

        summary_item: dict[str, Any] = {
            "candidate_key": candidate_key,
            "key_mode": str(group.get("key_mode") or "unknown"),
            "clip_count": clip_count,
            "event_type_mix": event_type_mix,
            "has_dribble_clips": has_dribble,
            "has_build_up_clips": has_build_up,
            "confidence_context": confidence_context,
            "linked_actor_group_ids": linked_actor_group_ids,
            "supporting_side": group.get("supporting_side"),
            "supporting_jersey_cue": group.get("supporting_jersey_cue"),
            "supporting_roster_candidate": group.get("supporting_roster_candidate"),
            "rationale": _build_discovery_rationale(
                candidate_key=candidate_key,
                key_mode=str(group.get("key_mode") or "unknown"),
                clip_count=clip_count,
                event_type_mix=event_type_mix,
                confidence_context=confidence_context,
                config=config,
            ),
        }
        summaries.append(summary_item)

    # Sort deterministically per the configured sort mode.
    sort_mode = str(config.candidate_discovery_sort_mode or "clip_count_desc_then_key")
    summaries = _sort_candidate_summaries(summaries, sort_mode)

    # Trim to max if configured.
    max_limit = int(config.max_discovered_candidates or 0)
    if max_limit > 0 and len(summaries) > max_limit:
        summaries = summaries[:max_limit]

    return {
        "discovered_candidates": summaries,
        "blockers": [],
    }


def _build_discovery_rationale(
    *,
    candidate_key: str,
    key_mode: str,
    clip_count: int,
    event_type_mix: list[str],
    confidence_context: dict[str, Any],
    config: PipelineConfig,
) -> str:
    """Build a human-readable rationale for a discovered candidate."""
    parts: list[str] = []

    side = confidence_context.get("side_confidence")
    jersey = confidence_context.get("jersey_cue_confidence")

    if key_mode == "roster_candidate":
        parts.append(f"Discovered candidate {candidate_key} via roster candidate match")
    elif key_mode == "side_plus_cue":
        parts.append(f"Discovered candidate {candidate_key} via side + jersey cue fallback")
    else:
        parts.append(f"Discovered candidate {candidate_key} via {key_mode} retrieval")

    parts.append(f"with {clip_count} clip{'s' if clip_count != 1 else ''}")

    if event_type_mix:
        parts.append(f"covering {', '.join(event_type_mix)}")

    if config.include_confidence_context_in_candidate_discovery and confidence_context:
        confidence_parts = []
        if side is not None:
            confidence_parts.append(f"side_confidence={float(side):.3f}")
        if jersey is not None:
            confidence_parts.append(f"jersey_cue_confidence={float(jersey):.3f}")
        if confidence_parts:
            parts.append(f"({', '.join(confidence_parts)})")

    return " ".join(parts) + "."


def _sort_candidate_summaries(
    summaries: list[dict[str, Any]],
    sort_mode: str,
) -> list[dict[str, Any]]:
    """Sort candidate summaries deterministically."""
    if sort_mode == "clip_count_desc_then_key":
        return sorted(
            summaries,
            key=lambda item: (
                -int(item.get("clip_count", 0) or 0),
                str(item.get("candidate_key") or ""),
            ),
        )
    if sort_mode == "key_asc":
        return sorted(
            summaries,
            key=lambda item: str(item.get("candidate_key") or ""),
        )
    # Default: clip_count_desc_then_key
    return sorted(
        summaries,
        key=lambda item: (
            -int(item.get("clip_count", 0) or 0),
            str(item.get("candidate_key") or ""),
        ),
    )
