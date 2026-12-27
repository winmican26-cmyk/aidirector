from __future__ import annotations

from typing import Any

from .candidate_profile_index import (
    build_per_asset_candidate_profile_index,
    get_profile_for_asset_candidate,
)
from .config import PipelineConfig


def query_cross_asset_candidates(
    consolidation_summary: dict[str, Any],
    per_asset_profiles: list[dict[str, Any]],
    *,
    config: PipelineConfig,
    representative_key: str | None = None,
    representative_label: str | None = None,
    event_type_filter: str | None = None,
    asset_filter: str | None = None,
) -> dict[str, Any]:
    """Query consolidated candidate buckets and retrieve clips across assets.

    Takes the output of candidate_consolidation.py and per-asset profile
    summaries and retrieves all associated clips/events for a specific
    consolidated candidate.

    Supports filtering by:
    * representative candidate key (e.g., "side_a_7")
    * representative label (e.g., "Side A #7")
    * event type (e.g., "dribble_sequence_candidate")
    * source asset (e.g., "asset_a/source.mp4")

    This does NOT claim named-player identity. It only retrieves clips
    from the consolidated weak-identity bucket.
    """
    if not config.cross_asset_candidate_query_enabled:
        return {
            "query_consolidated_candidate_key": representative_key,
            "query_consolidated_candidate_label": representative_label,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "asset_filter": asset_filter,
                "min_confidence": float(config.cross_asset_candidate_query_min_confidence),
            },
            "contributing_assets": [],
            "matching_clips_events": [],
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": None,
            "rationale": "Cross-asset candidate querying is disabled.",
            "blocker": "cross_asset_candidate_query_disabled",
        }

    if not representative_key and not representative_label:
        return {
            "query_consolidated_candidate_key": representative_key,
            "query_consolidated_candidate_label": representative_label,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "asset_filter": asset_filter,
                "min_confidence": float(config.cross_asset_candidate_query_min_confidence),
            },
            "contributing_assets": [],
            "matching_clips_events": [],
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": None,
            "rationale": "No representative key or label provided for query.",
            "blocker": "missing_query_input",
        }

    # Find the consolidated bucket.
    consolidated_bucket = _find_consolidated_bucket(
        consolidation_summary,
        representative_key=representative_key,
        representative_label=representative_label,
    )

    if consolidated_bucket is None:
        return {
            "query_consolidated_candidate_key": representative_key,
            "query_consolidated_candidate_label": representative_label,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "asset_filter": asset_filter,
                "min_confidence": float(config.cross_asset_candidate_query_min_confidence),
            },
            "contributing_assets": [],
            "matching_clips_events": [],
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": None,
            "rationale": (
                f"No consolidated candidate bucket matched "
                f"key={representative_key!r} label={representative_label!r}."
            ),
            "blocker": "consolidated_candidate_not_found",
        }

    # Check merge confidence threshold.
    merge_confidence = float(consolidated_bucket.get("merge_confidence", 0.0) or 0.0)
    min_confidence = float(config.cross_asset_candidate_query_min_confidence)
    if merge_confidence < min_confidence:
        return {
            "query_consolidated_candidate_key": representative_key,
            "query_consolidated_candidate_label": representative_label,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "asset_filter": asset_filter,
                "min_confidence": min_confidence,
            },
            "contributing_assets": [],
            "matching_clips_events": [],
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": {
                "merge_confidence": merge_confidence,
            },
            "rationale": (
                f"Consolidated candidate '{representative_label or representative_key}' "
                f"has merge confidence {merge_confidence:.3f}, below threshold {min_confidence:.3f}."
            ),
            "blocker": "cross_asset_query_confidence_below_threshold",
        }

    # Collect all clips from all source profiles.
    all_clips: list[dict[str, Any]] = []
    contributing_assets: list[str] = []
    profile_index = build_per_asset_candidate_profile_index(per_asset_profiles)

    source_profiles = consolidated_bucket.get("source_profiles", [])
    for src in source_profiles:
        asset = str(src.get("asset") or "")

        # Apply asset filter.
        if asset_filter and config.cross_asset_candidate_query_allow_asset_filter:
            if asset != asset_filter:
                continue

        if asset and asset not in contributing_assets:
            contributing_assets.append(asset)

        # Find clips for this asset from the per-asset profile summaries.
        asset_clips = _extract_clips_for_profile(
            profile_index=profile_index,
            asset=asset,
            candidate_key=str(src.get("candidate_key") or ""),
            event_type_filter=event_type_filter,
            config=config,
        )
        all_clips.extend(asset_clips)

    # Sort deterministically: asset, event_type, event_index.
    all_clips.sort(
        key=lambda item: (
            str(item.get("asset") or ""),
            str(item.get("event_type") or ""),
            int(item.get("event_index", 0) or 0),
        ),
    )

    # Trim to max.
    max_results = int(config.max_cross_asset_query_results or 0)
    if max_results > 0 and len(all_clips) > max_results:
        all_clips = all_clips[:max_results]

    if not all_clips:
        filter_desc = []
        if event_type_filter:
            filter_desc.append(f"event_type={event_type_filter}")
        if asset_filter:
            filter_desc.append(f"asset={asset_filter}")
        filter_str = f" with filters {', '.join(filter_desc)}" if filter_desc else ""

        return {
            "query_consolidated_candidate_key": representative_key,
            "query_consolidated_candidate_label": representative_label,
            "query_filters_used": {
                "event_type_filter": event_type_filter,
                "asset_filter": asset_filter,
                "min_confidence": min_confidence,
            },
            "contributing_assets": sorted(contributing_assets),
            "matching_clips_events": [],
            "event_types_returned": [],
            "total_clip_count": 0,
            "confidence_context": {
                "merge_confidence": merge_confidence,
            },
            "rationale": (
                f"No clips found for consolidated candidate "
                f"'{representative_label or representative_key}'{filter_str}."
            ),
            "blocker": "cross_asset_query_no_matching_clips",
        }

    event_types_returned = sorted({
        str(item.get("event_type") or "") for item in all_clips
    })

    filter_desc = []
    if event_type_filter:
        filter_desc.append(f"event_type={event_type_filter}")
    if asset_filter:
        filter_desc.append(f"asset={asset_filter}")
    filter_str = f" with filters {', '.join(filter_desc)}" if filter_desc else ""

    return {
        "query_consolidated_candidate_key": representative_key,
        "query_consolidated_candidate_label": representative_label,
        "query_filters_used": {
            "event_type_filter": event_type_filter,
            "asset_filter": asset_filter,
            "min_confidence": min_confidence,
        },
        "contributing_assets": sorted(contributing_assets),
        "matching_clips_events": all_clips,
        "event_types_returned": event_types_returned,
        "total_clip_count": len(all_clips),
        "confidence_context": {
            "merge_confidence": merge_confidence,
        },
        "rationale": (
            f"Retrieved {len(all_clips)} clips for consolidated candidate "
            f"'{representative_label or representative_key}' "
            f"across {len(contributing_assets)} asset(s){filter_str}."
        ),
        "blocker": None,
    }


def run_all_cross_asset_queries(
    consolidation_summary: dict[str, Any],
    per_asset_profiles: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Run cross-asset queries for all consolidated candidate buckets.

    For each consolidated bucket, this function:
    1. Runs one unfiltered query (all clips).
    2. If event-type filtering is enabled, runs one query per unique event type.
    3. If asset filtering is enabled, runs one query per unique source asset.

    Returns all query results and aggregated blockers.
    """
    if not config.cross_asset_candidate_query_enabled:
        return {
            "cross_asset_query_results": [],
            "blockers": [{"reason": "cross_asset_candidate_query_disabled"}],
        }

    consolidated = consolidation_summary.get("consolidated_candidates", [])
    if not consolidated:
        return {
            "cross_asset_query_results": [],
            "blockers": [{"reason": "no_consolidated_candidates_available"}],
        }

    results: list[dict[str, Any]] = []

    for bucket in consolidated:
        rep_key = str(bucket.get("representative_candidate_key") or "")
        rep_label = str(bucket.get("representative_candidate_label") or rep_key)

        if not rep_key:
            continue

        # Unfiltered query.
        result = query_cross_asset_candidates(
            consolidation_summary,
            per_asset_profiles,
            config=config,
            representative_key=rep_key,
            representative_label=rep_label,
        )
        results.append(result)

        # Event-type filtered queries.
        if config.cross_asset_candidate_query_allow_event_type_filter:
            event_types = sorted(bucket.get("event_type_mix", []))
            for event_type in event_types:
                et_result = query_cross_asset_candidates(
                    consolidation_summary,
                    per_asset_profiles,
                    config=config,
                    representative_key=rep_key,
                    representative_label=rep_label,
                    event_type_filter=event_type,
                )
                results.append(et_result)

        # Asset filtered queries.
        if config.cross_asset_candidate_query_allow_asset_filter:
            source_assets = sorted(bucket.get("source_assets", []))
            for asset in source_assets:
                asset_result = query_cross_asset_candidates(
                    consolidation_summary,
                    per_asset_profiles,
                    config=config,
                    representative_key=rep_key,
                    representative_label=rep_label,
                    asset_filter=asset,
                )
                results.append(asset_result)

    return {
        "cross_asset_query_results": results,
        "blockers": [
            {
                "query_consolidated_candidate_key": item.get("query_consolidated_candidate_key"),
                "query_consolidated_candidate_label": item.get("query_consolidated_candidate_label"),
                "reason": item.get("blocker"),
            }
            for item in results
            if item.get("blocker")
        ],
    }


def _find_consolidated_bucket(
    consolidation_summary: dict[str, Any],
    *,
    representative_key: str | None,
    representative_label: str | None,
) -> dict[str, Any] | None:
    """Find a consolidated bucket by key or label."""
    consolidated = consolidation_summary.get("consolidated_candidates", [])
    for bucket in consolidated:
        key = str(bucket.get("representative_candidate_key") or "")
        label = str(bucket.get("representative_candidate_label") or "")

        if representative_key and key == representative_key:
            return bucket

        if representative_label and label == representative_label:
            return bucket

    return None


def _extract_clips_for_profile(
    profile_index: dict[str, dict[str, dict[str, Any]]],
    asset: str,
    candidate_key: str,
    event_type_filter: str | None,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    """Extract clips for a specific candidate from per-asset profile summaries."""
    clips: list[dict[str, Any]] = []
    profile = get_profile_for_asset_candidate(profile_index, asset, candidate_key)
    if profile is None:
        return clips

    # Extract clips from strongest_examples.
    strongest = profile.get("strongest_examples", {})
    for event_type, examples in strongest.items():
        if event_type_filter and config.cross_asset_candidate_query_allow_event_type_filter:
            if event_type != event_type_filter:
                continue

        for example in examples:
            clips.append({
                "asset": example.get("asset", asset),
                "event_type": example.get("event_type", event_type),
                "event_index": example.get("event_index"),
                "output_path": example.get("output_path"),
                "linked_actor_group_id": example.get("linked_actor_group_id"),
                "clip_confidence_context": example.get("clip_confidence_context", {}),
            })

    # Also add clips from the profile's total context.
    if not strongest and profile.get("event_type_mix"):
        # If no strongest examples, create placeholder entries.
        for event_type in profile.get("event_type_mix", []):
            if event_type_filter and config.cross_asset_candidate_query_allow_event_type_filter:
                if event_type != event_type_filter:
                    continue

            for i in range(profile.get("clip_count", 0)):
                clips.append({
                    "asset": asset,
                    "event_type": event_type,
                    "event_index": i,
                    "output_path": None,
                    "linked_actor_group_id": profile.get("linked_actor_group_ids", [None])[0] if profile.get("linked_actor_group_ids") else None,
                    "clip_confidence_context": profile.get("confidence_context", {}),
                })

    return clips
