from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def build_candidate_profile_summaries(
    candidate_groups: list[dict[str, Any]],
    candidate_labels: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build profile-style summaries for each candidate identity.

    Takes candidate retrieval groups and label information and produces
    a profile for each candidate that aggregates:
    * candidate key and label
    * key mode and confidence context
    * clip count and event-type mix
    * strongest example clips per event type
    * linked actor group references
    * human-readable rationale

    This does NOT add any new identity information. It only reorganizes
    existing retrieval/label context into a profile-style view.
    """
    if not config.candidate_profiles_enabled:
        return {
            "candidate_profiles": [],
            "blockers": [{"reason": "candidate_profiles_disabled"}],
        }

    if not candidate_groups:
        return {
            "candidate_profiles": [],
            "blockers": [{"reason": "no_candidate_groups_available"}],
        }

    # Build label lookup.
    label_lookup: dict[str, dict[str, Any]] = {}
    for entry in candidate_labels:
        key = str(entry.get("candidate_key") or "")
        if key:
            label_lookup[key] = entry

    profiles: list[dict[str, Any]] = []

    for group in candidate_groups:
        candidate_key = str(group.get("candidate_key") or "")
        if not candidate_key:
            continue

        clips = list(group.get("associated_clips", []))
        clip_count = len(clips)
        event_type_mix = sorted({str(item.get("event_type") or "") for item in clips})
        confidence_context = group.get("retrieval_confidence_context") or {}
        key_mode = str(group.get("key_mode") or "unknown")
        linked_actor_group_ids = sorted({
            str(item.get("linked_actor_group_id") or "")
            for item in clips
            if item.get("linked_actor_group_id")
        })

        # Select strongest example clips per event type.
        strongest_examples = _select_strongest_examples(clips, config)

        # Get label info.
        label_info = label_lookup.get(candidate_key, {})
        candidate_label = label_info.get("candidate_label")
        label_confidence_mode = label_info.get("label_confidence_mode")
        label_rationale = label_info.get("label_rationale")

        profile: dict[str, Any] = {
            "candidate_key": candidate_key,
            "candidate_label": candidate_label,
            "key_mode": key_mode,
            "clip_count": clip_count,
            "event_type_mix": event_type_mix,
            "strongest_examples": strongest_examples,
            "confidence_context": confidence_context if config.include_confidence_context_in_candidate_profiles else {},
            "linked_actor_group_ids": linked_actor_group_ids if config.include_linked_actor_groups_in_candidate_profiles else [],
            "label_confidence_mode": label_confidence_mode,
            "label_rationale": label_rationale,
            "rationale": _build_profile_rationale(
                candidate_key=candidate_key,
                candidate_label=candidate_label,
                clip_count=clip_count,
                event_type_mix=event_type_mix,
                confidence_context=confidence_context,
                key_mode=key_mode,
            ),
        }
        profiles.append(profile)

    # Sort deterministically.
    sort_mode = str(config.candidate_profile_sort_mode or "clip_count_desc_then_key")
    profiles = _sort_profiles(profiles, sort_mode)

    return {
        "candidate_profiles": profiles,
        "blockers": [],
    }


def _select_strongest_examples(
    clips: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, list[dict[str, Any]]]:
    """Select the strongest example clips per event type.

    'Strongest' here is defined by jersey cue confidence (higher is better),
    then side confidence, then event_index for determinism.
    """
    max_per_type = int(config.max_examples_per_event_type or 1)
    by_event_type: dict[str, list[dict[str, Any]]] = {}

    # Group clips by event type.
    grouped: dict[str, list[dict[str, Any]]] = {}
    for clip in clips:
        event_type = str(clip.get("event_type") or "unknown")
        grouped.setdefault(event_type, []).append(clip)

    for event_type, type_clips in grouped.items():
        # Sort by confidence (descending) for strongest-first.
        type_clips.sort(
            key=lambda item: (
                -float((item.get("roster_context_metadata") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                -float((item.get("roster_context_metadata") or {}).get("side_confidence", 0.0) or 0.0),
                int(item.get("event_index", 0) or 0),
            ),
        )
        selected = type_clips[:max_per_type]
        by_event_type[event_type] = [
            {
                "asset": item.get("asset"),
                "event_type": item.get("event_type"),
                "event_index": item.get("event_index"),
                "output_path": item.get("output_path"),
                "linked_actor_group_id": item.get("linked_actor_group_id"),
                "clip_confidence_context": {
                    "side_confidence": (item.get("roster_context_metadata") or {}).get("side_confidence"),
                    "jersey_cue_confidence": (item.get("roster_context_metadata") or {}).get("jersey_cue_confidence"),
                },
            }
            for item in selected
        ]

    return by_event_type


def _build_profile_rationale(
    *,
    candidate_key: str,
    candidate_label: str | None,
    clip_count: int,
    event_type_mix: list[str],
    confidence_context: dict[str, Any],
    key_mode: str,
) -> str:
    """Build a human-readable rationale for the candidate profile."""
    label_str = f"'{candidate_label}' ({candidate_key})" if candidate_label else candidate_key
    parts: list[str] = []

    if key_mode == "roster_candidate":
        parts.append(f"Profile for {label_str} via roster candidate match")
    elif key_mode == "side_plus_cue":
        parts.append(f"Profile for {label_str} via side + jersey cue fallback")
    else:
        parts.append(f"Profile for {label_str} via {key_mode} retrieval")

    parts.append(f"with {clip_count} clip{'s' if clip_count != 1 else ''}")

    if event_type_mix:
        parts.append(f"covering {', '.join(event_type_mix)}")

    side_conf = confidence_context.get("side_confidence")
    jersey_conf = confidence_context.get("jersey_cue_confidence")
    if side_conf is not None or jersey_conf is not None:
        conf_parts: list[str] = []
        if side_conf is not None:
            conf_parts.append(f"side_confidence={float(side_conf):.3f}")
        if jersey_conf is not None:
            conf_parts.append(f"jersey_cue_confidence={float(jersey_conf):.3f}")
        parts.append(f"({', '.join(conf_parts)})")

    return " ".join(parts) + "."


def _sort_profiles(
    profiles: list[dict[str, Any]],
    sort_mode: str,
) -> list[dict[str, Any]]:
    """Sort candidate profiles deterministically."""
    if sort_mode == "clip_count_desc_then_key":
        return sorted(
            profiles,
            key=lambda item: (
                -int(item.get("clip_count", 0) or 0),
                str(item.get("candidate_key") or ""),
            ),
        )
    if sort_mode == "key_asc":
        return sorted(
            profiles,
            key=lambda item: str(item.get("candidate_key") or ""),
        )
    if sort_mode == "confidence_desc_then_key":
        return sorted(
            profiles,
            key=lambda item: (
                -float((item.get("confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
                str(item.get("candidate_key") or ""),
            ),
        )
    # Default: clip_count_desc_then_key
    return sorted(
        profiles,
        key=lambda item: (
            -int(item.get("clip_count", 0) or 0),
            str(item.get("candidate_key") or ""),
        ),
    )
