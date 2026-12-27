from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def _event_sort_key(item: dict[str, Any]) -> tuple[str, float, str, int]:
    event_window = item.get("event_window") or {}
    return (
        str(item.get("asset") or ""),
        float(event_window.get("start_time", 0.0) or 0.0),
        str(item.get("event_type") or ""),
        int(item.get("event_index", 0) or 0),
    )


def _time_gap_seconds(left: dict[str, Any], right: dict[str, Any]) -> float:
    left_window = left.get("event_window") or {}
    right_window = right.get("event_window") or {}
    left_end = float(left_window.get("end_time", 0.0) or 0.0)
    right_start = float(right_window.get("start_time", 0.0) or 0.0)
    return max(0.0, right_start - left_end)


def _position_continuity(left_track: dict[str, Any], right_track: dict[str, Any]) -> float:
    left_center = left_track.get("end_center") or left_track.get("average_center") or [0.0, 0.0]
    right_center = right_track.get("start_center") or right_track.get("average_center") or [0.0, 0.0]
    dx = abs(float(left_center[0]) - float(right_center[0]))
    dy = abs(float(left_center[1]) - float(right_center[1]))
    normalized = min(1.0, (dx + dy) / 220.0)
    return round(max(0.0, 1.0 - normalized), 4)


def _motion_similarity(left_track: dict[str, Any], right_track: dict[str, Any]) -> float:
    diff = abs(
        float(left_track.get("motion_contribution", 0.0) or 0.0)
        - float(right_track.get("motion_contribution", 0.0) or 0.0)
    )
    return round(max(0.0, 1.0 - diff), 4)


def _track_score_similarity(left_track: dict[str, Any], right_track: dict[str, Any]) -> float:
    diff = abs(
        float(left_track.get("selection_score", 0.0) or 0.0)
        - float(right_track.get("selection_score", 0.0) or 0.0)
    )
    return round(max(0.0, 1.0 - diff), 4)


def _link_confidence(
    left_track: dict[str, Any],
    right_track: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, float]:
    motion_similarity = _motion_similarity(left_track, right_track)
    position_continuity = _position_continuity(left_track, right_track)
    track_score_similarity = _track_score_similarity(left_track, right_track)
    weight_sum = (
        float(config.actor_link_motion_similarity_weight)
        + float(config.actor_link_position_continuity_weight)
        + float(config.actor_link_track_score_weight)
    )
    confidence = 0.0
    if weight_sum > 0:
        confidence = (
            (float(config.actor_link_motion_similarity_weight) * motion_similarity)
            + (float(config.actor_link_position_continuity_weight) * position_continuity)
            + (float(config.actor_link_track_score_weight) * track_score_similarity)
        ) / weight_sum
    return {
        "motion_similarity": round(motion_similarity, 4),
        "position_continuity": round(position_continuity, 4),
        "track_score_similarity": round(track_score_similarity, 4),
        "link_confidence": round(confidence, 4),
    }


def link_actor_tracks(
    actor_events: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    if not config.actor_linking_enabled:
        return {
            "linked_actor_groups": [],
            "compared_event_pairs": [],
            "unlinked_events": [
                {
                    "asset": item.get("asset"),
                    "event_index": item.get("event_index"),
                    "event_type": item.get("event_type"),
                    "reason": "actor_linking_disabled",
                }
                for item in actor_events
            ],
            "blockers": [{"reason": "actor_linking_disabled"}],
        }

    ordered_events = sorted(actor_events, key=_event_sort_key)
    compared_event_pairs: list[dict[str, Any]] = []
    linked_actor_groups: list[dict[str, Any]] = []
    event_to_group: dict[tuple[str, str, int], str] = {}
    group_counter = 0

    for idx, left in enumerate(ordered_events):
        left_track = left.get("selected_primary_actor_track")
        if not left_track:
            continue
        for right in ordered_events[idx + 1:]:
            if str(left.get("asset") or "") != str(right.get("asset") or ""):
                break
            right_track = right.get("selected_primary_actor_track")
            if not right_track:
                continue
            gap = _time_gap_seconds(left, right)
            if gap > float(config.actor_linking_max_time_gap):
                continue
            breakdown = _link_confidence(left_track, right_track, config=config)
            link_confidence = float(breakdown["link_confidence"])
            confident = link_confidence >= float(config.actor_linking_min_confidence)
            rationale = (
                f"Linked nearby actor tracks because motion similarity {breakdown['motion_similarity']:.3f}, "
                f"position continuity {breakdown['position_continuity']:.3f}, and track score similarity "
                f"{breakdown['track_score_similarity']:.3f} produced confidence {link_confidence:.3f}."
                if confident
                else f"Left tracks unlinked because confidence {link_confidence:.3f} stayed below the "
                f"{float(config.actor_linking_min_confidence):.3f} threshold."
            )
            pair_summary = {
                "asset": left.get("asset"),
                "related_event_windows_considered": [
                    {
                        "event_type": left.get("event_type"),
                        "event_index": left.get("event_index"),
                        "event_window": left.get("event_window"),
                    },
                    {
                        "event_type": right.get("event_type"),
                        "event_index": right.get("event_index"),
                        "event_window": right.get("event_window"),
                    },
                ],
                "local_actor_tracks_compared": [
                    {
                        "event_type": left.get("event_type"),
                        "event_index": left.get("event_index"),
                        "track_id": left_track.get("track_id"),
                        "selection_score": left_track.get("selection_score"),
                    },
                    {
                        "event_type": right.get("event_type"),
                        "event_index": right.get("event_index"),
                        "track_id": right_track.get("track_id"),
                        "selection_score": right_track.get("selection_score"),
                    },
                ],
                "time_gap_seconds": round(gap, 3),
                "score_breakdown": breakdown,
                "link_confidence": round(link_confidence, 4),
                "linked_actor_group_id": None,
                "rationale": rationale,
                "blocker": None if confident else "actor_link_confidence_below_threshold",
            }
            if confident:
                left_key = (str(left.get("asset") or ""), str(left.get("event_type") or ""), int(left.get("event_index", 0) or 0))
                right_key = (str(right.get("asset") or ""), str(right.get("event_type") or ""), int(right.get("event_index", 0) or 0))
                group_id = event_to_group.get(left_key) or event_to_group.get(right_key)
                if group_id is None:
                    group_id = f"linked_actor_group_{group_counter:03d}"
                    group_counter += 1
                event_to_group[left_key] = group_id
                event_to_group[right_key] = group_id
                pair_summary["linked_actor_group_id"] = group_id
            compared_event_pairs.append(pair_summary)

    grouped_pairs: dict[str, list[dict[str, Any]]] = {}
    for pair in compared_event_pairs:
        group_id = pair.get("linked_actor_group_id")
        if not group_id:
            continue
        grouped_pairs.setdefault(str(group_id), []).append(pair)

    for group_id, pairs in sorted(grouped_pairs.items()):
        member_events: list[dict[str, Any]] = []
        seen_members: set[tuple[str, int]] = set()
        for pair in pairs:
            for member in pair.get("related_event_windows_considered", []):
                key = (str(member.get("event_type") or ""), int(member.get("event_index", 0) or 0))
                if key in seen_members:
                    continue
                seen_members.add(key)
                member_events.append(member)
        linked_actor_groups.append(
            {
                "linked_actor_group_id": group_id,
                "asset": pairs[0].get("asset"),
                "member_events": member_events,
                "link_confidence": round(
                    max(float(pair.get("link_confidence", 0.0) or 0.0) for pair in pairs),
                    4,
                ),
                "rationale": pairs[0].get("rationale"),
                "blocker": None,
            }
        )

    unlinked_events: list[dict[str, Any]] = []
    for item in ordered_events:
        key = (str(item.get("asset") or ""), str(item.get("event_type") or ""), int(item.get("event_index", 0) or 0))
        if key in event_to_group:
            continue
        reason = "no_safe_cross_window_actor_link"
        if not item.get("selected_primary_actor_track"):
            reason = item.get("blocker") or "missing_primary_actor_track"
        unlinked_events.append(
            {
                "asset": item.get("asset"),
                "event_index": item.get("event_index"),
                "event_type": item.get("event_type"),
                "linked_actor_group_id": None,
                "reason": reason,
            }
        )

    return {
        "linked_actor_groups": linked_actor_groups,
        "compared_event_pairs": compared_event_pairs,
        "unlinked_events": unlinked_events,
        "blockers": [
            {
                "asset": item.get("asset"),
                "event_index": item.get("event_index"),
                "event_type": item.get("event_type"),
                "reason": item.get("reason"),
            }
            for item in unlinked_events
        ],
    }
