from __future__ import annotations

from typing import Any

from .config import PipelineConfig


def select_candidate_clips(
    ranked_candidates: list[dict[str, Any]],
    cross_asset_query_results: list[dict[str, Any]],
    *,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Select candidate-centric clip packages for each ranked candidate.

    Takes ranked cross-asset candidates and query results and produces
    a deterministic clip selection for each candidate:
    * top_overall_clips — best clips regardless of event type
    * top_dribble_clips — best dribble_sequence_candidate clips
    * top_build_up_clips — best build_up_candidate clips

    Selection is based on clip-level confidence context
    (jersey cue confidence, then side confidence, then event index).

    This does NOT add any new identity information. It only selects
    the strongest available clips per candidate.
    """
    if not config.candidate_clip_selection_enabled:
        return {
            "candidate_clip_selections": [],
            "blockers": [{"reason": "candidate_clip_selection_disabled"}],
        }

    if not ranked_candidates:
        return {
            "candidate_clip_selections": [],
            "blockers": [{"reason": "no_ranked_candidates_available"}],
        }

    # Build a lookup of query results by candidate key.
    query_lookup: dict[str, list[dict[str, Any]]] = {}
    for qr in cross_asset_query_results:
        key = str(qr.get("query_consolidated_candidate_key") or "")
        event_type = qr.get("query_filters_used", {}).get("event_type_filter")
        asset_filter = qr.get("query_filters_used", {}).get("asset_filter")
        clips = qr.get("matching_clips_events", [])

        if key and event_type is None and asset_filter is None:
            # This is the unfiltered query — use it as the base clip source.
            query_lookup.setdefault(key, []).extend(clips)

    # De-duplicate clips by (asset, event_type, event_index).
    for key in query_lookup:
        seen: set[tuple[str, str, int]] = set()
        unique: list[dict[str, Any]] = []
        for clip in query_lookup[key]:
            clip_key = (
                str(clip.get("asset") or ""),
                str(clip.get("event_type") or ""),
                int(clip.get("event_index", 0) or 0),
            )
            if clip_key not in seen:
                seen.add(clip_key)
                unique.append(clip)
        query_lookup[key] = unique

    selections: list[dict[str, Any]] = []
    min_confidence = float(config.candidate_clip_selection_min_confidence or 0.0)
    max_overall = int(config.max_top_overall_clips_per_candidate or 0)
    max_dribble = int(config.max_top_dribble_clips_per_candidate or 0)
    max_build_up = int(config.max_top_build_up_clips_per_candidate or 0)
    sort_mode = str(config.candidate_clip_selection_sort_mode or "confidence_desc_then_index")

    for candidate in ranked_candidates:
        rep_key = str(candidate.get("representative_candidate_key") or "")
        rep_label = str(candidate.get("representative_candidate_label") or rep_key)
        rank = candidate.get("rank")

        # Get all clips for this candidate.
        all_clips = list(query_lookup.get(rep_key, []))

        # Filter by minimum confidence.
        if min_confidence > 0:
            all_clips = [
                c for c in all_clips
                if float((c.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0) >= min_confidence
                or float((c.get("clip_confidence_context") or {}).get("side_confidence", 0.0) or 0.0) >= min_confidence
            ]

        # Sort deterministically.
        all_clips = _sort_clips(all_clips, sort_mode)

        # Select top overall clips.
        top_overall = all_clips[:max_overall] if max_overall > 0 else all_clips

        # Select top dribble clips.
        dribble_clips = [c for c in all_clips if str(c.get("event_type") or "") == "dribble_sequence_candidate"]
        top_dribble = dribble_clips[:max_dribble] if max_dribble > 0 else dribble_clips

        # Select top build-up clips.
        build_up_clips = [c for c in all_clips if str(c.get("event_type") or "") == "build_up_candidate"]
        top_build_up = build_up_clips[:max_build_up] if max_build_up > 0 else build_up_clips

        # Build selection entry.
        selection: dict[str, Any] = {
            "representative_candidate_key": rep_key,
            "representative_candidate_label": rep_label,
            "rank": rank,
            "top_overall_clips": _format_clips(top_overall),
            "top_dribble_clips": _format_clips(top_dribble),
            "top_build_up_clips": _format_clips(top_build_up),
            "empty_categories": _find_empty_categories(top_overall, top_dribble, top_build_up),
            "selection_rationale": _build_selection_rationale(
                rep_key=rep_key,
                rep_label=rep_label,
                rank=rank,
                top_overall_count=len(top_overall),
                top_dribble_count=len(top_dribble),
                top_build_up_count=len(top_build_up),
                empty_categories=_find_empty_categories(top_overall, top_dribble, top_build_up),
            ),
        }
        selections.append(selection)

    return {
        "candidate_clip_selections": selections,
        "blockers": [],
    }


def _sort_clips(clips: list[dict[str, Any]], sort_mode: str) -> list[dict[str, Any]]:
    """Sort clips deterministically."""
    if sort_mode == "confidence_desc_then_index":
        return sorted(
            clips,
            key=lambda item: (
                -float((item.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                -float((item.get("clip_confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
                int(item.get("event_index", 0) or 0),
            ),
        )
    if sort_mode == "side_confidence_desc_then_index":
        return sorted(
            clips,
            key=lambda item: (
                -float((item.get("clip_confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
                -float((item.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
                int(item.get("event_index", 0) or 0),
            ),
        )
    if sort_mode == "asset_then_event_type_then_index":
        return sorted(
            clips,
            key=lambda item: (
                str(item.get("asset") or ""),
                str(item.get("event_type") or ""),
                int(item.get("event_index", 0) or 0),
            ),
        )
    # Default: confidence_desc_then_index
    return sorted(
        clips,
        key=lambda item: (
            -float((item.get("clip_confidence_context") or {}).get("jersey_cue_confidence", 0.0) or 0.0),
            -float((item.get("clip_confidence_context") or {}).get("side_confidence", 0.0) or 0.0),
            int(item.get("event_index", 0) or 0),
        ),
    )


def _format_clips(clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Format clips for the selection summary."""
    return [
        {
            "asset": c.get("asset"),
            "event_type": c.get("event_type"),
            "event_index": c.get("event_index"),
            "output_path": c.get("output_path"),
            "linked_actor_group_id": c.get("linked_actor_group_id"),
            "clip_confidence_context": c.get("clip_confidence_context", {}),
        }
        for c in clips
    ]


def _find_empty_categories(
    top_overall: list[dict[str, Any]],
    top_dribble: list[dict[str, Any]],
    top_build_up: list[dict[str, Any]],
) -> list[str]:
    """Find which clip categories are empty for this candidate."""
    empty: list[str] = []
    if not top_overall:
        empty.append("top_overall_clips")
    if not top_dribble:
        empty.append("top_dribble_clips")
    if not top_build_up:
        empty.append("top_build_up_clips")
    return empty


def _build_selection_rationale(
    *,
    rep_key: str,
    rep_label: str,
    rank: int | None,
    top_overall_count: int,
    top_dribble_count: int,
    top_build_up_count: int,
    empty_categories: list[str],
) -> str:
    """Build a human-readable rationale for the clip selection."""
    rank_str = f"Rank {rank}" if rank is not None else "Unranked"
    parts: list[str] = []

    parts.append(
        f"Selected {top_overall_count} top clip(s), "
        f"{top_dribble_count} dribble clip(s), "
        f"and {top_build_up_count} build-up clip(s) "
        f"for '{rep_label}' ({rep_key}) at {rank_str}."
    )

    if empty_categories:
        parts.append(f"Empty categories: {', '.join(empty_categories)}.")

    return " ".join(parts)
