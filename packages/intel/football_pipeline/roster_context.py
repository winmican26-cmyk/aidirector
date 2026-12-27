from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def _infer_team_side(
    group: dict[str, Any],
    *,
    actor_events_by_key: dict[tuple[str, str, int], dict[str, Any]],
    config: PipelineConfig,
) -> tuple[str | None, float, str]:
    if not config.actor_side_inference_enabled:
        return None, 0.0, "actor_side_inference_disabled"

    deltas: list[float] = []
    for member in group.get("member_events", []):
        key = (
            str(group.get("asset") or ""),
            str(member.get("event_type") or ""),
            int(member.get("event_index", 0) or 0),
        )
        actor_event = actor_events_by_key.get(key) or {}
        track = actor_event.get("selected_primary_actor_track") or {}
        start_center = track.get("start_center") or track.get("average_center")
        end_center = track.get("end_center") or track.get("average_center")
        if not start_center or not end_center:
            continue
        deltas.append(float(end_center[0]) - float(start_center[0]))
    if not deltas:
        return None, 0.0, "insufficient_track_motion_for_side_inference"

    avg_delta = sum(deltas) / len(deltas)
    confidence = min(1.0, abs(avg_delta) / 90.0)
    if config.actor_side_inference_mode == "horizontal_progression":
        side = "side_a" if avg_delta >= 0 else "side_b"
    else:
        side = None
    if side is None or confidence <= 0:
        return None, 0.0, "side_inference_inconclusive"
    return side, round(confidence, 4), (
        f"Inferred {side} from average horizontal actor progression delta {avg_delta:.3f} "
        f"with confidence {confidence:.3f}."
    )


def build_roster_context(
    *,
    actor_link_summary: dict[str, Any],
    actor_track_summary: dict[str, Any],
    jersey_cue_summary: dict[str, Any],
    config: PipelineConfig,
) -> dict[str, Any]:
    if not config.roster_context_enabled:
        return {
            "linked_actor_contexts": [],
            "blockers": [{"reason": "roster_context_disabled"}],
        }

    actor_events_by_key = {
        (
            str(item.get("asset") or ""),
            str(item.get("event_type") or ""),
            int(item.get("event_index", 0) or 0),
        ): item
        for item in actor_track_summary.get("actor_tracked_events", [])
    }
    group_cues = {
        str(item.get("linked_actor_group_id") or ""): item
        for item in jersey_cue_summary.get("linked_group_jersey_cues", [])
    }
    roster_inputs = config.roster_candidate_inputs or {}

    contexts: list[dict[str, Any]] = []
    blockers: list[dict[str, Any]] = []
    for group in actor_link_summary.get("linked_actor_groups", []):
        group_id = str(group.get("linked_actor_group_id") or "")
        cue = group_cues.get(group_id) or {}
        likely_team_side, side_confidence, side_rationale = _infer_team_side(
            group,
            actor_events_by_key=actor_events_by_key,
            config=config,
        )
        roster_candidates: list[dict[str, Any]] = []
        blocker = None
        rationale_parts = [side_rationale]

        if likely_team_side is None or side_confidence < float(config.min_roster_context_confidence):
            blocker = "insufficient_team_side_context"
        elif not cue.get("cue_text"):
            blocker = "missing_jersey_cue_for_roster_narrowing"
            rationale_parts.append("No readable jersey cue was available for roster narrowing.")
        else:
            side_candidates = roster_inputs.get(likely_team_side, [])
            cue_text = str(cue.get("cue_text"))
            roster_candidates = [
                candidate
                for candidate in side_candidates
                if str(candidate.get("jersey_cue") or "") == cue_text
            ][: int(config.max_roster_candidates_per_actor)]
            if roster_candidates:
                rationale_parts.append(
                    f"Narrowed roster candidates on {likely_team_side} using weak jersey cue {cue_text}."
                )
            else:
                blocker = "no_roster_candidates_matched_side_and_cue"
                rationale_parts.append(
                    f"No configured roster candidates matched side {likely_team_side} and cue {cue_text}."
                )

        context = {
            "asset": group.get("asset"),
            "linked_actor_group_id": group_id,
            "likely_team_side": likely_team_side,
            "side_confidence": round(side_confidence, 4),
            "jersey_cue": cue.get("cue_text"),
            "jersey_cue_confidence": cue.get("cue_confidence"),
            "roster_candidates": roster_candidates,
            "rationale": " ".join(part for part in rationale_parts if part),
            "blocker": blocker,
        }
        contexts.append(context)
        if blocker:
            blockers.append(
                {
                    "asset": group.get("asset"),
                    "linked_actor_group_id": group_id,
                    "reason": blocker,
                }
            )

    contexts.sort(
        key=lambda item: (
            str(item.get("asset") or ""),
            str(item.get("linked_actor_group_id") or ""),
        )
    )
    return {
        "linked_actor_contexts": contexts,
        "blockers": blockers,
    }
