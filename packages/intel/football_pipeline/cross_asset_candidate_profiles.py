from __future__ import annotations

from pathlib import Path
from typing import Any

from .candidate_profile_index import (
    build_per_asset_candidate_profile_index,
    get_profile_for_asset_candidate,
)
from .config import PipelineConfig


def build_cross_asset_candidate_profiles(
    consolidation_summary: dict[str, Any],
    per_asset_profiles: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Build cross-asset entity profiles for each consolidated candidate bucket.

    Takes consolidated candidate buckets and per-asset profile summaries and
    produces one entity-style profile per bucket that summarizes:
    * representative key and label
    * source assets
    * total clip count
    * per-asset contribution counts
    * event-type mix
    * strongest cross-asset examples (top clips per event type)
    * merge confidence
    * human-readable rationale

    This does NOT add any new identity information. It only reorganizes
    existing consolidation/query context into a profile-style view.
    """
    if not config.cross_asset_candidate_profiles_enabled:
        return {
            "cross_asset_profiles": [],
            "blockers": [{"reason": "cross_asset_candidate_profiles_disabled"}],
        }

    consolidated = consolidation_summary.get("consolidated_candidates", [])
    if not consolidated:
        return {
            "cross_asset_profiles": [],
            "blockers": [{"reason": "no_consolidated_candidates_available"}],
        }

    profiles: list[dict[str, Any]] = []
    profile_index = build_per_asset_candidate_profile_index(per_asset_profiles)

    for bucket in consolidated:
        rep_key = str(bucket.get("representative_candidate_key") or "")
        rep_label = str(bucket.get("representative_candidate_label") or rep_key)
        source_assets = sorted(bucket.get("source_assets", []))
        merge_confidence = float(bucket.get("merge_confidence", 0.0) or 0.0)
        event_type_mix = sorted(bucket.get("event_type_mix", []))

        # Build per-asset contribution counts.
        per_asset_clip_counts: dict[str, int] = {}
        if config.include_per_asset_clip_counts:
            for src in bucket.get("source_profiles", []):
                asset = str(src.get("asset") or "")
                asset_candidate_key = str(src.get("candidate_key") or "")
                clip_count = _count_clips_for_asset_candidate(
                    profile_index, asset, asset_candidate_key,
                )
                per_asset_clip_counts[asset] = clip_count

        # Select strongest cross-asset examples.
        strongest_examples = _select_cross_asset_strongest_examples(
            profile_index,
            bucket,
            config=config,
        )

        total_clip_count = sum(per_asset_clip_counts.values()) if per_asset_clip_counts else bucket.get("total_clip_count", 0)

        profile: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "source_assets": source_assets,
            "total_clip_count": total_clip_count,
            "per_asset_clip_counts": per_asset_clip_counts if config.include_per_asset_clip_counts else {},
            "event_type_mix": event_type_mix,
            "strongest_examples": strongest_examples,
            "merge_confidence": merge_confidence if config.include_merge_confidence_in_profiles else None,
            "rationale": _build_cross_asset_profile_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                source_assets=source_assets,
                total_clip_count=total_clip_count,
                event_type_mix=event_type_mix,
                merge_confidence=merge_confidence,
                per_asset_clip_counts=per_asset_clip_counts,
            ),
        }
        profiles.append(profile)

    # Sort deterministically.
    sort_mode = str(config.cross_asset_candidate_profile_sort_mode or "merge_confidence_desc_then_key")
    profiles = _sort_cross_asset_profiles(profiles, sort_mode)

    return {
        "cross_asset_profiles": profiles,
        "blockers": [],
    }


def _count_clips_for_asset_candidate(
    profile_index: dict[str, dict[str, dict[str, Any]]],
    asset: str,
    candidate_key: str,
) -> int:
    """Count clips for a specific asset/candidate combination from per-asset profiles."""
    profile = get_profile_for_asset_candidate(profile_index, asset, candidate_key)
    if profile is not None:
        return int(profile.get("clip_count", 0) or 0)
    return 0


def _select_cross_asset_strongest_examples(
    profile_index: dict[str, dict[str, dict[str, Any]]],
    bucket: dict[str, Any],
    *,
    config: PipelineConfig,
) -> dict[str, list[dict[str, Any]]]:
    """Select the strongest example clips per event type across all assets."""
    max_per_type = int(config.max_cross_asset_examples_per_event_type or 1)
    all_clips: list[dict[str, Any]] = []

    for src in bucket.get("source_profiles", []):
        asset = str(src.get("asset") or "")
        asset_candidate_key = str(src.get("candidate_key") or "")
        profile = get_profile_for_asset_candidate(profile_index, asset, asset_candidate_key)
        if profile is None:
            continue

        strongest = profile.get("strongest_examples", {})
        for event_type, examples in strongest.items():
            for example in examples:
                all_clips.append({
                    "asset": example.get("asset", asset),
                    "event_type": event_type,
                    "event_index": example.get("event_index"),
                    "output_path": example.get("output_path"),
                    "linked_actor_group_id": example.get("linked_actor_group_id"),
                    "clip_confidence_context": example.get("clip_confidence_context", {}),
                })

    # Group by event type and select strongest.
    by_event_type: dict[str, list[dict[str, Any]]] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for clip in all_clips:
        event_type = str(clip.get("event_type") or "unknown")
        grouped.setdefault(event_type, []).append(clip)

    for event_type, type_clips in grouped.items():
        # Sort by jersey cue confidence (desc), then side confidence (desc), then event_index (asc).
        type_clips.sort(
            key=lambda item: (
                -float((item.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                -float((item.get("clip_confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
                int(item.get("event_index", 0) or 0),
            ),
        )
        selected = type_clips[:max_per_type]
        by_event_type[event_type] = selected

    return by_event_type


def _build_cross_asset_profile_rationale(
    *,
    rep_key: str,
    rep_label: str,
    source_assets: list[str],
    total_clip_count: int,
    event_type_mix: list[str],
    merge_confidence: float,
    per_asset_clip_counts: dict[str, int],
) -> str:
    """Build a human-readable rationale for the cross-asset candidate profile."""
    parts: list[str] = []

    parts.append(
        f"Cross-asset profile for '{rep_label}' ({rep_key}) "
        f"across {len(source_assets)} asset(s)"
    )
    parts.append(f"with {total_clip_count} total clip{'s' if total_clip_count != 1 else ''}")

    if event_type_mix:
        parts.append(f"covering {', '.join(event_type_mix)}")

    if per_asset_clip_counts:
        asset_parts = [f"{Path(a).name}: {c}" for a, c in sorted(per_asset_clip_counts.items())]
        parts.append(f"({', '.join(asset_parts)})")

    parts.append(f"(merge_confidence={merge_confidence:.3f})")

    return " ".join(parts) + "."


def _sort_cross_asset_profiles(
    profiles: list[dict[str, Any]],
    sort_mode: str,
) -> list[dict[str, Any]]:
    """Sort cross-asset candidate profiles deterministically."""
    if sort_mode == "merge_confidence_desc_then_key":
        return sorted(
            profiles,
            key=lambda item: (
                -float(item.get("merge_confidence", 0.0) or 0.0),
                str(item.get("representative_candidate_key") or ""),
            ),
        )
    if sort_mode == "clip_count_desc_then_key":
        return sorted(
            profiles,
            key=lambda item: (
                -int(item.get("total_clip_count", 0) or 0),
                str(item.get("representative_candidate_key") or ""),
            ),
        )
    if sort_mode == "key_asc":
        return sorted(
            profiles,
            key=lambda item: str(item.get("representative_candidate_key") or ""),
        )
    # Default: merge_confidence_desc_then_key
    return sorted(
        profiles,
        key=lambda item: (
            -float(item.get("merge_confidence", 0.0) or 0.0),
            str(item.get("representative_candidate_key") or ""),
        ),
    )
